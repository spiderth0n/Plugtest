#!/usr/bin/env python3
"""Plugtest host bridge: run next to a repo on a PC/server so an Android plugin can call it.

Speaks MCP-style JSON-RPC over HTTP: POST /mcp with {"jsonrpc":"2.0","id":1,"method":"tools/list"}.
GET /health returns {"ok": true}. Standard library only (Python 3.9+).

Modes (set in bridge.json):
  mcp      - spawn a stdio MCP server ("command") and forward requests to it 1:1
  http     - expose one "request" tool that calls an HTTP service at "base_url"
  cli      - expose one "run" tool that runs "command" + your args (no shell)
  pymodule - import "modules" and expose their public functions

Security: binds 127.0.0.1 by default (use "adb reverse tcp:8787 tcp:8787" over USB). Binding any
other address requires --token (clients send "Authorization: Bearer <token>").
"""

from __future__ import annotations

import argparse
import hmac
import importlib
import inspect
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROTOCOL = "2024-11-05"
MAX_BODY = 8 * 1024 * 1024


class BridgeError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _schema(props: dict, required: list | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


class McpProcess:
    """A long-lived stdio MCP server subprocess, restarted if it exits."""

    def __init__(self, command: list[str], cwd: str | None, env: dict | None = None, timeout: float = 60.0):
        self.command, self.cwd, self.timeout = command, cwd, timeout
        self.env = {**os.environ, **(env or {})}
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.next_id = 1
        self.init_result: dict | None = None

    def _ensure(self) -> None:
        if self.proc and self.proc.poll() is None:
            return
        self.proc = subprocess.Popen(
            self.command,
            cwd=self.cwd,
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            text=True,
            bufsize=1,
        )
        self.init_result = self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "plugtest-bridge", "version": "0.1.0"},
            },
        )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, msg: dict) -> None:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def _request(self, method: str, params: dict) -> dict:
        rid = self.next_id
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        assert self.proc and self.proc.stdout
        result: list = []

        def reader() -> None:
            while True:
                line = self.proc.stdout.readline()
                if not line:
                    result.append(BridgeError(-32000, "MCP server exited"))
                    return
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue  # log noise on stdout
                if msg.get("id") == rid:
                    result.append(msg)
                    return

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        t.join(self.timeout)
        if not result:
            self.close()
            raise BridgeError(-32001, f"MCP server did not answer {method} within {self.timeout}s")
        msg = result[0]
        if isinstance(msg, BridgeError):
            raise msg
        if "error" in msg:
            err = msg["error"] or {}
            raise BridgeError(int(err.get("code", -32000)), str(err.get("message", err)))
        return msg.get("result") or {}

    def call(self, method: str, params: dict) -> dict:
        with self.lock:
            self._ensure()
            if method == "initialize":
                return self.init_result or {}
            return self._request(method, params)

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


class Bridge:
    def __init__(self, config: dict):
        self.config = config
        self.mode = config.get("mode", "mcp")
        self.name = config.get("name", "plugtest-bridge")
        self.mcp: McpProcess | None = None
        self.functions: dict = {}
        if self.mode == "mcp":
            cmd = config.get("command") or []
            if not cmd:
                raise SystemExit("bridge.json: mode 'mcp' needs a 'command' list")
            self.mcp = McpProcess(cmd, config.get("cwd"), config.get("env"), float(config.get("timeout", 60)))
        elif self.mode == "pymodule":
            for p in reversed(config.get("path", [])):
                sys.path.insert(0, p)
            for modname in config.get("modules", []):
                mod = importlib.import_module(modname)
                for fname, fn in inspect.getmembers(mod, inspect.isfunction):
                    if fname.startswith("_") or fn.__module__ != mod.__name__:
                        continue
                    self.functions[f"{modname.split('.')[-1]}.{fname}"] = fn
        elif self.mode not in ("http", "cli"):
            raise SystemExit(f"unknown mode {self.mode!r}")

    # ---------------------------------------------------------------- JSON-RPC
    def handle(self, msg: dict) -> dict | None:
        rid = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}
        if rid is None:  # notification
            return None
        try:
            result = self.dispatch(method, params)
            return {"jsonrpc": "2.0", "id": rid, "result": result}
        except BridgeError as e:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": e.code, "message": str(e)}}
        except Exception as e:  # noqa: BLE001 - report every failure to the client
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": f"{type(e).__name__}: {e}"}}

    def dispatch(self, method: str, params: dict) -> dict:
        if self.mcp:
            return self.mcp.call(method, params)
        if method == "initialize":
            return {
                "protocolVersion": PROTOCOL,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": self.name, "version": "0.1.0"},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.tools()}
        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            try:
                value = self.call_tool(name, args)
            except BridgeError:
                raise
            except Exception as e:  # noqa: BLE001
                return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
            return {"content": [{"type": "text", "text": json.dumps(value, default=str)}], "isError": False}
        raise BridgeError(-32601, f"method not found: {method}")

    def tools(self) -> list[dict]:
        if self.mode == "http":
            return [
                {
                    "name": "request",
                    "description": f"HTTP request to {self.config.get('base_url')}",
                    "inputSchema": _schema(
                        {
                            "method": {"type": "string", "default": "GET"},
                            "path": {"type": "string"},
                            "body": {"type": "string"},
                            "headers": {"type": "object"},
                        },
                        ["path"],
                    ),
                }
            ]
        if self.mode == "cli":
            return [
                {
                    "name": "run",
                    "description": "Run " + " ".join(self.config.get("command", [])) + " with extra args",
                    "inputSchema": _schema({"args": {"type": "array", "items": {"type": "string"}}, "stdin": {"type": "string"}}),
                }
            ]
        out = []
        for name, fn in self.functions.items():
            props, required = {}, []
            for p in inspect.signature(fn).parameters.values():
                if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
                    continue
                props[p.name] = {"type": _json_type(p.annotation)}
                if p.default is p.empty:
                    required.append(p.name)
            out.append(
                {"name": name, "description": (inspect.getdoc(fn) or "").split("\n")[0], "inputSchema": _schema(props, required)}
            )
        return out

    def call_tool(self, name: str, args: dict):
        if self.mode == "http" and name == "request":
            base = self.config.get("base_url", "").rstrip("/")
            path = "/" + str(args.get("path", "")).lstrip("/")
            body = args.get("body")
            req = urllib.request.Request(
                base + path,
                method=str(args.get("method", "GET")).upper(),
                data=body.encode() if isinstance(body, str) else None,
                headers={str(k): str(v) for k, v in (args.get("headers") or {}).items()},
            )
            try:
                with urllib.request.urlopen(req, timeout=float(self.config.get("timeout", 60))) as resp:
                    return {"status": resp.status, "body": resp.read(MAX_BODY).decode("utf-8", "replace")}
            except urllib.error.HTTPError as e:
                return {"status": e.code, "body": e.read(MAX_BODY).decode("utf-8", "replace")}
        if self.mode == "cli" and name == "run":
            extra = [str(a) for a in args.get("args") or []]
            proc = subprocess.run(
                list(self.config.get("command", [])) + extra,
                cwd=self.config.get("cwd"),
                input=args.get("stdin"),
                capture_output=True,
                text=True,
                timeout=float(self.config.get("timeout", 120)),
            )
            return {"exit_code": proc.returncode, "stdout": proc.stdout[-MAX_BODY:], "stderr": proc.stderr[-65536:]}
        if self.mode == "pymodule" and name in self.functions:
            result = self.functions[name](**args)
            if inspect.iscoroutine(result):
                import asyncio

                result = asyncio.run(result)
            return result
        raise BridgeError(-32602, f"unknown tool {name!r}")

    def close(self) -> None:
        if self.mcp:
            self.mcp.close()


def _json_type(ann) -> str:
    return {int: "integer", float: "number", bool: "boolean", str: "string", list: "array", dict: "object"}.get(ann, "string")


def make_handler(bridge: Bridge, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PlugtestBridge/0.1"

        def log_message(self, fmt, *args):  # quieter logs
            sys.stderr.write("[bridge] " + (fmt % args) + "\n")

        def _json(self, code: int, payload) -> None:
            data = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self) -> bool:
            if not token:
                return True
            got = self.headers.get("Authorization", "")
            return hmac.compare_digest(got, "Bearer " + token)

        def do_GET(self):
            if self.path.rstrip("/") == "/health":
                self._json(200, {"ok": True, "mode": bridge.mode, "name": bridge.name})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            if self.path.rstrip("/") != "/mcp":
                self._json(404, {"error": "not found"})
                return
            if not self._authorized():
                self._json(401, {"error": "missing or wrong bearer token"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                self._json(400, {"error": "bad Content-Length"})
                return
            try:
                msg = json.loads(self.rfile.read(length))
            except json.JSONDecodeError:
                self._json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                return
            if isinstance(msg, list):
                out = [r for r in (bridge.handle(m) for m in msg) if r is not None]
            else:
                out = bridge.handle(msg)
            if out is None or out == []:
                self.send_response(202)
                self.end_headers()
            else:
                self._json(200, out)

    return Handler


def load_config(path: str | None) -> dict:
    if not path:
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge.json")
        path = here if os.path.exists(here) else None
    if not path:
        raise SystemExit("no bridge.json found; pass --config")
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    base = os.path.dirname(os.path.abspath(path))
    if cfg.get("cwd") and not os.path.isabs(cfg["cwd"]):
        cfg["cwd"] = os.path.normpath(os.path.join(base, cfg["cwd"]))
    cfg["path"] = [p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p)) for p in cfg.get("path", [])]
    return cfg


def serve(config: dict, host: str, port: int, token: str, ready=None) -> None:
    bridge = Bridge(config)
    httpd = ThreadingHTTPServer((host, port), make_handler(bridge, token))
    if ready:
        ready(httpd)
    print(f"plugtest bridge ({bridge.mode}) on http://{host}:{httpd.server_address[1]}/mcp", file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        bridge.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", help="bridge.json (default: next to this script)")
    ap.add_argument("--host", default=os.environ.get("PLUGTEST_BRIDGE_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PLUGTEST_BRIDGE_PORT", "8787")))
    ap.add_argument("--token", default=os.environ.get("PLUGTEST_BRIDGE_TOKEN", ""))
    ap.add_argument("--insecure", action="store_true", help="allow a non-loopback bind without a token")
    args = ap.parse_args(argv)
    if args.host not in ("127.0.0.1", "localhost", "::1") and not args.token and not args.insecure:
        print("refusing to listen on a non-loopback address without --token", file=sys.stderr)
        return 2
    serve(load_config(args.config), args.host, args.port, args.token)
    return 0


if __name__ == "__main__":
    sys.exit(main())

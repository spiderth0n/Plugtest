"""Plugtest as an MCP server (stdio, newline-delimited JSON-RPC) so Replin and MCP clients can drive it."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from . import __version__
from .analyze import analyze
from .calibrate import STRATEGIES, calibrate
from .doctor import doctor
from .generate import build
from .report import build_report, to_markdown
from .source import resolve
from .verify import verify

TOOLS = [
    {
        "name": "analyze",
        "description": "Decipher a repo (git URL or path) and score Android strategies. Returns the JSON report.",
        "inputSchema": {
            "type": "object",
            "properties": {"target": {"type": "string"}, "markdown": {"type": "boolean", "default": False}},
            "required": ["target"],
        },
    },
    {
        "name": "build",
        "description": "Generate an Android plugin project (AAR module + harness app) for a repo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string"},
                "out": {"type": "string"},
                "strategy": {"type": "string", "enum": ["auto", *STRATEGIES]},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["target", "out"],
        },
    },
    {
        "name": "verify",
        "description": "Static checks, optional Gradle assembleDebug and device smoke test for a generated project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "out": {"type": "string"},
                "gradle": {"type": "boolean", "default": False},
                "device": {"type": "boolean", "default": False},
            },
            "required": ["out"],
        },
    },
    {
        "name": "doctor",
        "description": "Report the local Android/JVM/Go/Rust/Node toolchain.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "strategies",
        "description": "List the Android integration strategies Plugtest knows.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def call(name: str, args: dict[str, Any]) -> Any:
    if name == "analyze":
        root, src = resolve(args["target"])
        a = analyze(root, source=src)
        rep = build_report(a, calibrate(a))
        return to_markdown(rep) if args.get("markdown") else rep
    if name == "build":
        root, src = resolve(args["target"])
        res = build(root, Path(args["out"]), args.get("strategy", "auto"), source=src, force=bool(args.get("force")))
        return {
            "out": str(res.out),
            "strategy": res.strategy,
            "on_device": res.on_device,
            "files": len(res.files),
            "warnings": res.warnings,
            "next_steps": res.next_steps,
        }
    if name == "verify":
        return verify(Path(args["out"]), gradle=bool(args.get("gradle")), device=bool(args.get("device"))).to_dict()
    if name == "doctor":
        return doctor()
    if name == "strategies":
        return STRATEGIES
    raise KeyError(f"unknown tool {name!r}")


def handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    rid = msg.get("id")
    method = msg.get("method")
    if rid is None:
        return None
    try:
        if method == "initialize":
            result: Any = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "plugtest", "version": __version__},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = msg.get("params") or {}
            try:
                value = call(params.get("name", ""), params.get("arguments") or {})
                text = value if isinstance(value, str) else json.dumps(value, indent=2, default=str)
                result = {"content": [{"type": "text", "text": text}], "isError": False}
            except Exception as e:  # noqa: BLE001 - tool errors go back to the client
                result = {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    except Exception as e:  # noqa: BLE001
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": str(e)}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve(stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n")
            stdout.flush()
            continue
        resp = handle(msg)
        if resp is not None:
            stdout.write(json.dumps(resp) + "\n")
            stdout.flush()

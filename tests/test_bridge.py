import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from plugtest.bridge import load_bridge_module

FIX = Path(__file__).parent / "fixtures"
mod = load_bridge_module()


@pytest.fixture
def serve():
    servers = []

    def start(cfg, token=""):
        ready = threading.Event()
        box = {}

        def on_ready(httpd):
            box["httpd"] = httpd
            ready.set()

        t = threading.Thread(target=mod.serve, args=(cfg, "127.0.0.1", 0, token, on_ready), daemon=True)
        t.start()
        assert ready.wait(10)
        servers.append(box["httpd"])
        return f"http://127.0.0.1:{box['httpd'].server_address[1]}"

    yield start
    for s in servers:
        s.shutdown()


def rpc(base, method, params=None, token=None, rid=1):
    body = json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}).encode()
    req = urllib.request.Request(base + "/mcp", data=body, headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def test_mcp_mode_forwards(serve):
    base = serve({"mode": "mcp", "command": [sys.executable, "server.py"], "cwd": str(FIX / "py_mcp")})
    with urllib.request.urlopen(base + "/health") as r:
        assert json.loads(r.read())["mode"] == "mcp"
    assert rpc(base, "initialize")["result"]["serverInfo"]["name"] == "echo"
    tools = rpc(base, "tools/list")["result"]["tools"]
    assert [t["name"] for t in tools] == ["echo", "add"]
    res = rpc(base, "tools/call", {"name": "add", "arguments": {"a": 2, "b": 3}})["result"]
    assert res["content"][0]["text"] == "5"
    err = rpc(base, "tools/call", {"name": "nope", "arguments": {}})
    assert "error" in err


def test_token_required(serve):
    base = serve({"mode": "pymodule", "modules": ["textkit"], "path": [str(FIX / "py_lib/src")]}, token="s3cret")
    with pytest.raises(urllib.error.HTTPError) as e:
        rpc(base, "tools/list")
    assert e.value.code == 401
    tools = rpc(base, "tools/list", token="s3cret")["result"]["tools"]
    assert {t["name"] for t in tools} == {"textkit.slugify", "textkit.word_count"}
    res = rpc(base, "tools/call", {"name": "textkit.word_count", "arguments": {"text": "a b c"}}, token="s3cret")
    assert json.loads(res["result"]["content"][0]["text"]) == 3


def test_cli_mode(serve):
    base = serve({"mode": "cli", "command": [sys.executable, "-c", "import sys; print('|'.join(sys.argv[1:]))"]})
    res = rpc(base, "tools/call", {"name": "run", "arguments": {"args": ["a", "b c"]}})
    out = json.loads(res["result"]["content"][0]["text"])
    assert out["exit_code"] == 0 and out["stdout"].strip() == "a|b c"


def test_http_mode_proxies(serve):
    target = serve({"mode": "cli", "command": ["true"]})
    base = serve({"mode": "http", "base_url": target})
    res = rpc(base, "tools/call", {"name": "request", "arguments": {"path": "/health"}})
    out = json.loads(res["result"]["content"][0]["text"])
    assert out["status"] == 200 and '"ok": true' in out["body"]


def test_refuses_lan_without_token():
    assert mod.main(["--host", "0.0.0.0", "--config", "/nonexistent.json"]) == 2


def test_unknown_method():
    br = mod.Bridge({"mode": "cli", "command": ["true"]})
    assert br.handle({"jsonrpc": "2.0", "id": 9, "method": "bogus"})["error"]["code"] == -32601
    assert br.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

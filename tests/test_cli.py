import io
import json
import subprocess
from pathlib import Path

from plugtest import mcp_server
from plugtest.cli import main
from plugtest.doctor import doctor, render
from plugtest.source import is_remote, repo_name, resolve
from plugtest.toolchain import parse_adb_devices

FIX = Path(__file__).parent / "fixtures"


def test_analyze_writes_reports(tmp_path, capsys):
    assert main(["analyze", str(FIX / "go_cli"), "--report-dir", str(tmp_path)]) == 0
    assert "Cannot run on-device" in capsys.readouterr().out
    data = json.loads((tmp_path / "go_cli.json").read_text())
    assert data["calibration"]["chosen"] == "remote-bridge"
    assert (tmp_path / "go_cli.md").is_file()


def test_build_then_verify(tmp_path, capsys):
    out = tmp_path / "o"
    assert main(["build", str(FIX / "kotlin_lib"), "--out", str(out)]) == 0
    assert "jvm-library (on-device)" in capsys.readouterr().out
    assert main(["verify", str(out), "--no-gradle", "--no-device", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] and data["strategy"] == "jvm-library"


def test_errors_exit_2(tmp_path, capsys):
    assert main(["analyze", str(tmp_path / "missing")]) == 2
    assert "error" in capsys.readouterr().err


def test_doctor_and_strategies(capsys):
    rows = doctor()
    assert {r["tool"] for r in rows} >= {"python", "jdk", "android sdk", "adb"}
    assert "python" in render(rows)
    assert main(["strategies"]) == 0
    assert "remote-bridge" in capsys.readouterr().out


def test_git_url_clone(tmp_path, monkeypatch):
    monkeypatch.setenv("PLUGTEST_CACHE", str(tmp_path / "cache"))
    repo = tmp_path / "src"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "tool.sh").write_text("#!/bin/sh\necho hi\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], check=True)
    path, src = resolve(f"file://{repo}")
    assert (path / "tool.sh").is_file() and src == f"file://{repo}"
    assert is_remote("gh:spiderth0n/Plugtest") and not is_remote(str(repo))
    assert repo_name("https://github.com/a/b.git") == "b"


def test_parse_adb_devices():
    text = "List of devices attached\nR58N device usb:1-1 product:x model:Pixel_7 device:y\nemulator-5554 offline\n"
    devs = parse_adb_devices(text)
    assert devs[0]["model"] == "Pixel_7" and devs[1]["state"] == "offline"


def test_mcp_server_stdio():
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "analyze", "arguments": {"target": str(FIX / "static_pwa")}},
        },
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "analyze", "arguments": {"target": "/nope"}}},
    ]
    out = io.StringIO()
    mcp_server.serve(io.StringIO("\n".join(json.dumps(m) for m in lines) + "\n"), out)
    resp = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r["id"] for r in resp] == [1, 2, 3, 4]
    assert resp[0]["result"]["serverInfo"]["name"] == "plugtest"
    assert {t["name"] for t in resp[1]["result"]["tools"]} == {"analyze", "build", "verify", "doctor", "strategies"}
    assert json.loads(resp[2]["result"]["content"][0]["text"])["calibration"]["chosen"] == "webview"
    assert resp[3]["result"]["isError"] is True

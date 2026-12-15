"""Verify a generated plugin project: static checks, Gradle build, and an on-device smoke test."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .generate import API_SURFACE, BACKEND
from .toolchain import adb_devices, adb_path, android_sdk, gradle_env, java_home, java_version, run

ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
DANGEROUS = {
    "android.permission.RECORD_AUDIO",
    "android.permission.CAMERA",
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.BLUETOOTH_CONNECT",
    "android.permission.POST_NOTIFICATIONS",
}


@dataclass
class Check:
    name: str
    status: str  # pass | fail | warn | skip
    detail: str = ""


@dataclass
class VerifyResult:
    project: str
    strategy: str = "unknown"
    checks: list[Check] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(c.status == "fail" for c in self.checks)

    def add(self, name: str, status: str, detail: str = "") -> None:
        self.checks.append(Check(name, status, detail))

    def to_dict(self) -> dict[str, Any]:
        return {
            "project": self.project,
            "strategy": self.strategy,
            "ok": self.ok,
            "checks": [asdict(c) for c in self.checks],
            "artifacts": self.artifacts,
        }


def static_checks(out: Path, r: VerifyResult) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    pj = out / "plugtest.json"
    try:
        meta = json.loads(pj.read_text(encoding="utf-8"))
        r.strategy = meta.get("strategy", "unknown")
        r.add("plugtest.json", "pass", f"strategy {r.strategy}")
    except (OSError, json.JSONDecodeError) as e:
        r.add("plugtest.json", "fail", f"missing or invalid: {e}")
        return meta
    asset = out / "plugin/src/main/assets/plugtest/plugtest.json"
    r.add("plugin asset config", "pass" if asset.is_file() else "fail", str(asset.relative_to(out)))

    # Manifest permissions vs analysis
    man = out / "plugin/src/main/AndroidManifest.xml"
    try:
        tree = ET.parse(man)
        perms = sorted(e.get(ANDROID_NS + "name", "") for e in tree.getroot().iter("uses-permission"))
        expected = sorted(meta.get("permissions", []))
        if perms == expected:
            r.add("manifest permissions", "pass", ", ".join(perms) or "none")
        else:
            r.add("manifest permissions", "fail", f"manifest {perms} != plugtest.json {expected}")
        if r.strategy == "remote-bridge" and "android.permission.INTERNET" not in perms:
            r.add("INTERNET for bridge", "fail", "remote bridge needs android.permission.INTERNET")
        risky = sorted(set(perms) & DANGEROUS)
        if risky:
            r.add("runtime permissions", "warn", "the host app must request at runtime: " + ", ".join(risky))
    except (OSError, ET.ParseError) as e:
        r.add("manifest permissions", "fail", f"cannot parse {man}: {e}")

    # API surface
    api = out / "plugin/src/main/java/dev/plugtest/PlugtestPlugin.kt"
    text = api.read_text(encoding="utf-8") if api.is_file() else ""
    missing = [sig for sig in API_SURFACE if sig not in text]
    r.add(
        "API surface",
        "fail" if missing else "pass",
        "missing: " + "; ".join(missing) if missing else "describe, listTools, invoke, start, stop",
    )
    backend = BACKEND.get(r.strategy)
    bfile = out / f"plugin/src/main/java/dev/plugtest/{backend}.kt"
    btext = (
        (out / "plugin/src/main/java/dev/plugtest/Backends.kt").read_text(encoding="utf-8")
        if (out / "plugin/src/main/java/dev/plugtest/Backends.kt").is_file()
        else ""
    )
    r.add(
        "backend wiring",
        "pass" if backend and bfile.is_file() and f"{backend}(" in btext else "fail",
        backend or "unknown strategy",
    )

    # Gradle project shape
    settings = (out / "settings.gradle.kts").read_text(encoding="utf-8") if (out / "settings.gradle.kts").is_file() else ""
    shape_ok = all(x in settings for x in ('":plugin"', '":harness"')) and (out / "gradle/wrapper/gradle-wrapper.jar").is_file()
    gw = out / "gradlew"
    shape_ok = shape_ok and gw.is_file() and os.access(gw, os.X_OK)
    r.add("gradle project", "pass" if shape_ok else "fail", "settings, wrapper jar, executable gradlew")
    hman = out / "harness/src/main/AndroidManifest.xml"
    r.add(
        "harness manifest",
        "pass" if hman.is_file() and "android.intent.action.MAIN" in hman.read_text(encoding="utf-8") else "fail",
    )

    # Strategy-specific
    if r.strategy == "remote-bridge":
        script = out / "bridge/plugtest_bridge.py"
        try:
            compile(script.read_text(encoding="utf-8"), str(script), "exec")
            cfg = json.loads((out / "bridge/bridge.json").read_text(encoding="utf-8"))
            r.add("host bridge", "pass", f"mode {cfg.get('mode')}")
        except (OSError, SyntaxError, json.JSONDecodeError) as e:
            r.add("host bridge", "fail", str(e))
    elif r.strategy == "js-quickjs":
        bundle = out / "plugin/src/main/assets/plugtest/js/bundle.js"
        if not bundle.is_file():
            r.add("JS bundle", "fail", "bundle.js missing")
        elif shutil.which("node"):
            code, outp = run(
                [
                    "node",
                    "-e",
                    "const vm=require('vm');const fs=require('fs');const c={};vm.createContext(c);"
                    "vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);"
                    "console.log(JSON.stringify(c.__plugtest.list().map(t=>t.name)))",
                    str(bundle),
                ],
                timeout=30,
            )
            r.add("JS bundle", "pass" if code == 0 else "fail", ("tools " + outp.strip()) if code == 0 else outp[-400:])
        else:
            r.add("JS bundle", "skip", "node not installed; bundle not executed")
    elif r.strategy == "webview":
        entry = (meta.get("embedded") or {}).get("entry", "index.html")
        f = out / "plugin/src/main/assets/plugtest/web" / entry
        r.add("web assets", "pass" if f.is_file() else "fail", str(f.relative_to(out)))
    elif r.strategy == "python-chaquopy":
        e = out / "plugin/src/main/python/plugtest_entry.py"
        try:
            compile(e.read_text(encoding="utf-8"), str(e), "exec")
            r.add("python entry", "pass", ", ".join((meta.get("embedded") or {}).get("modules", [])))
        except (OSError, SyntaxError) as ex:
            r.add("python entry", "fail", str(ex))
    elif r.strategy == "go-gomobile":
        aars = list((out / "native/go").glob("*.aar"))
        r.add(
            "gomobile AAR", "pass" if aars else "warn", aars[0].name if aars else "run native/build-go.sh to produce gobind.aar"
        )
    elif r.strategy == "native-ndk":
        libs = list((out / "plugin/src/main/jniLibs").rglob("*.so")) if (out / "plugin/src/main/jniLibs").is_dir() else []
        cm = (out / "plugin/src/main/cpp/CMakeLists.txt").is_file()
        r.add(
            "native library",
            "pass" if libs or cm else "warn",
            "CMake build" if cm else (f"{len(libs)} .so file(s)" if libs else "run native/build-rust.sh"),
        )
    return meta


def gradle_build(out: Path, r: VerifyResult, timeout: float = 1800) -> bool:
    sdk, jh = android_sdk(), java_home()
    jv = java_version(jh)
    if not sdk:
        r.add("gradle assembleDebug", "skip", "Android SDK not found (set ANDROID_HOME)")
        return False
    if not jv or jv < 17:
        r.add("gradle assembleDebug", "skip", f"JDK 17+ needed (found {jv})")
        return False
    env = gradle_env()
    env["ANDROID_HOME"] = str(sdk)
    start = time.time()
    try:
        p = subprocess.run(
            ["./gradlew", "--no-daemon", "--console=plain", "-q", "assembleDebug"],
            cwd=out,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        r.add("gradle assembleDebug", "fail", f"timed out after {timeout:.0f}s")
        return False
    except OSError as e:
        r.add("gradle assembleDebug", "fail", str(e))
        return False
    if p.returncode != 0:
        tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-25:])
        r.add("gradle assembleDebug", "fail", tail)
        return False
    for pat in ("plugin/build/outputs/aar/*.aar", "harness/build/outputs/apk/debug/*.apk"):
        r.artifacts += [str(x.relative_to(out)) for x in sorted(out.glob(pat))]
    r.add("gradle assembleDebug", "pass", f"{time.time() - start:.0f}s; " + ", ".join(r.artifacts))
    return True


def device_smoke(out: Path, r: VerifyResult, meta: dict[str, Any], tool: str | None, args: str, timeout: float = 45) -> None:
    adb = adb_path()
    devices = [d for d in adb_devices(adb) if d.get("state") == "device"]
    if not adb or not devices:
        r.add("device smoke test", "skip", "no adb device connected")
        return
    apk = next(iter(sorted(out.glob("harness/build/outputs/apk/debug/*.apk"))), None)
    if not apk:
        r.add("device smoke test", "skip", "no harness APK (gradle build did not run)")
        return
    serial = devices[0]["serial"]
    a = [adb, "-s", serial]
    code, o = run(a + ["install", "-r", str(apk)], timeout=180)
    if code != 0:
        r.add("device install", "fail", o[-400:])
        return
    r.add("device install", "pass", f"{serial} {devices[0].get('model', '')}".strip())
    bridge_proc = None
    if r.strategy == "remote-bridge":
        run(a + ["reverse", "tcp:8787", "tcp:8787"])
        bridge_proc = subprocess.Popen(
            ["python3", str(out / "bridge/plugtest_bridge.py"), "--port", "8787"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(1.5)
    try:
        run(a + ["logcat", "-c"])
        cmd = a + [
            "shell",
            "am",
            "start",
            "-W",
            "-S",
            "-n",
            f"{meta.get('app_id')}/dev.plugtest.harness.MainActivity",
            "--ez",
            "plugtest_smoke",
            "true",
        ]
        if tool:
            cmd += ["--es", "smoke_tool", tool, "--es", "smoke_args", "'" + args.replace("'", "") + "'"]
        run(cmd, timeout=60)
        deadline = time.time() + timeout
        log = ""
        while time.time() < deadline:
            _, log = run(a + ["logcat", "-d", "-s", "Plugtest:*"], timeout=20)
            if "PLUGTEST_SMOKE_OK" in log or "PLUGTEST_SMOKE_FAIL" in log:
                break
            time.sleep(1.5)
        lines = [ln for ln in log.splitlines() if "PLUGTEST_SMOKE" in ln]
        if any("PLUGTEST_SMOKE_OK" in ln for ln in lines):
            r.add("device smoke test", "pass", " | ".join(ln.split("PLUGTEST_SMOKE", 1)[1][:160] for ln in lines))
        else:
            r.add("device smoke test", "fail", " | ".join(lines)[-600:] or "no smoke output within timeout")
    finally:
        if bridge_proc:
            bridge_proc.terminate()


def bridge_smoke(out: Path, r: VerifyResult) -> None:
    """For remote-bridge projects: start the host bridge in-process and call tools/list."""
    from .generate import probe_tools

    try:
        cfg = json.loads((out / "bridge/bridge.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if cfg.get("mode") not in ("mcp", "pymodule"):
        r.add("host bridge smoke", "skip", f"mode {cfg.get('mode')} needs the service running")
        return
    tools = probe_tools(cfg)
    if tools is None:
        r.add("host bridge smoke", "warn", "could not start the repo on this machine")
    else:
        r.add("host bridge smoke", "pass", f"{len(tools)} tool(s): " + ", ".join(t.get("name", "?") for t in tools[:8]))


def verify(
    out: Path,
    *,
    gradle: bool = True,
    device: bool = True,
    smoke_tool: str | None = None,
    smoke_args: str = "{}",
    gradle_timeout: float = 1800,
) -> VerifyResult:
    out = out.resolve()
    r = VerifyResult(project=str(out))
    meta = static_checks(out, r)
    if r.strategy == "remote-bridge":
        bridge_smoke(out, r)
    if not r.ok:
        return r
    built = gradle_build(out, r, gradle_timeout) if gradle else False
    if not gradle:
        r.add("gradle assembleDebug", "skip", "--no-gradle")
    if device and built:
        device_smoke(out, r, meta, smoke_tool, smoke_args)
    elif device:
        r.add("device smoke test", "skip", "needs a successful gradle build")
    return r

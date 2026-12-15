"""Find local Android/JVM toolchains. Every probe is guarded and never raises."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path


def run(argv: list[str], timeout: float = 10.0, cwd: str | None = None, env: dict | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout, cwd=cwd, env=env)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return -1, str(e)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


SDK_CANDIDATES = (
    Path.home() / "Android" / "Sdk",
    Path.home() / "Library" / "Android" / "sdk",
    Path("/workspace/.android-sdk"),
    Path("/opt/android-sdk"),
)
JDK_CANDIDATES = (Path("/workspace/.android-toolchain/jdk17"),)


def android_sdk() -> Path | None:
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        v = os.environ.get(var)
        if v and Path(v).is_dir():
            return Path(v)
    for cand in SDK_CANDIDATES:
        if (cand / "platforms").is_dir():
            return cand
    return None


def java_home() -> Path | None:
    v = os.environ.get("JAVA_HOME")
    if v and (Path(v) / "bin" / "java").exists():
        return Path(v)
    java = shutil.which("java")
    if java:
        return Path(java).resolve().parent.parent
    for cand in JDK_CANDIDATES:
        if (cand / "bin" / "java").exists():
            return cand
    return None


def java_version(home: Path | None) -> int | None:
    if not home:
        return None
    code, out = run([str(home / "bin" / "java"), "-version"])
    m = re.search(r'version "(\d+)(?:\.(\d+))?', out)
    if code != 0 or not m:
        return None
    major = int(m.group(1))
    return int(m.group(2)) if major == 1 and m.group(2) else major


def adb_path() -> str | None:
    found = shutil.which("adb")
    if found:
        return found
    sdk = android_sdk()
    if sdk and (sdk / "platform-tools" / "adb").exists():
        return str(sdk / "platform-tools" / "adb")
    return None


def parse_adb_devices(text: str) -> list[dict[str, str]]:
    devices = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("List of devices", "*")) or "daemon" in line:
            continue
        parts = line.split()
        if len(parts) >= 2:
            d = {"serial": parts[0], "state": parts[1]}
            for tok in parts[2:]:
                if ":" in tok:
                    k, _, v = tok.partition(":")
                    d[k] = v
            devices.append(d)
    return devices


def adb_devices(adb: str | None = None) -> list[dict[str, str]]:
    adb = adb or adb_path()
    if not adb:
        return []
    code, out = run([adb, "devices", "-l"], timeout=8)
    return parse_adb_devices(out) if code == 0 else []


def gradle_env() -> dict[str, str]:
    env = dict(os.environ)
    sdk = android_sdk()
    jh = java_home()
    if sdk:
        env.setdefault("ANDROID_HOME", str(sdk))
    if jh:
        env["JAVA_HOME"] = str(jh)
        env["PATH"] = str(jh / "bin") + os.pathsep + env.get("PATH", "")
    return env

"""plugtest doctor: report which toolchains are available on this machine."""

from __future__ import annotations

import shutil
import sys
from typing import Any

from .toolchain import adb_devices, adb_path, android_sdk, java_home, java_version, run


def _ver(cmd: list[str]) -> str:
    code, out = run(cmd, timeout=10)
    return out.strip().splitlines()[0][:80] if code == 0 and out.strip() else ""


def doctor() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, needed_for: str) -> None:
        rows.append({"tool": name, "ok": ok, "detail": detail, "needed_for": needed_for})

    add("python", sys.version_info >= (3, 11), sys.version.split()[0], "plugtest itself")
    git = shutil.which("git")
    add("git", bool(git), _ver(["git", "--version"]) if git else "not found", "analyzing git URLs")
    jh = java_home()
    jv = java_version(jh)
    add("jdk", bool(jv and jv >= 17), f"{jh} (Java {jv})" if jh else "not found (need JDK 17+)", "gradle builds")
    sdk = android_sdk()
    if sdk:
        plats = sorted(p.name for p in (sdk / "platforms").glob("android-*")) if (sdk / "platforms").is_dir() else []
        bts = sorted(p.name for p in (sdk / "build-tools").glob("*")) if (sdk / "build-tools").is_dir() else []
        add(
            "android sdk",
            "android-34" in plats,
            f"{sdk}; platforms {plats or 'none'}; build-tools {bts or 'none'}",
            "gradle builds",
        )
        ndks = sorted(p.name for p in (sdk / "ndk").glob("*")) if (sdk / "ndk").is_dir() else []
        add(
            "android ndk",
            bool(ndks),
            ", ".join(ndks) or "not installed (sdkmanager 'ndk;26.3.11579264')",
            "go-gomobile, native-ndk",
        )
    else:
        add("android sdk", False, "not found (set ANDROID_HOME)", "gradle builds")
        add("android ndk", False, "no SDK", "go-gomobile, native-ndk")
    adb = adb_path()
    devs = adb_devices(adb) if adb else []
    ready = [d for d in devs if d.get("state") == "device"]
    add("adb", bool(adb), (f"{adb}; {len(ready)} device(s) ready" if adb else "not found"), "verify on a device")
    for name, cmd, purpose in (
        ("node", ["node", "--version"], "checking JS bundles"),
        ("esbuild", ["esbuild", "--version"], "TypeScript / npm deps in js-quickjs"),
        ("go", ["go", "version"], "go-gomobile"),
        ("gomobile", ["gomobile", "version"], "go-gomobile"),
        ("cargo", ["cargo", "--version"], "native-ndk (Rust)"),
        ("cargo-ndk", ["cargo", "ndk", "--version"], "native-ndk (Rust)"),
        ("docker", ["docker", "--version"], "running Docker-only repos behind the bridge"),
    ):
        found = shutil.which(cmd[0])
        v = _ver(cmd) if found else ""
        add(name, bool(v), v or "not found", purpose)
    return rows


def render(rows: list[dict[str, Any]]) -> str:
    width = max(len(r["tool"]) for r in rows)
    out = []
    for r in rows:
        mark = "ok " if r["ok"] else "-- "
        out.append(f"{mark}{r['tool'].ljust(width)}  {r['detail']}  [{r['needed_for']}]")
    return "\n".join(out)

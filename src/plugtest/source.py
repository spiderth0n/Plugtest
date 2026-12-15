"""Resolve a target (local path or git URL) to a directory on disk."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

URL_RE = re.compile(r"^(https?://|git@|ssh://|git://|file://)")
SHORTHAND_RE = re.compile(r"^(gh:|github:)([\w.-]+/[\w.-]+)$")


def cache_dir() -> Path:
    base = os.environ.get("PLUGTEST_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "plugtest"
    )
    return Path(base) / "repos"


def is_remote(target: str) -> bool:
    return bool(URL_RE.match(target) or SHORTHAND_RE.match(target))


def repo_name(target: str) -> str:
    t = target.rstrip("/")
    if t.endswith(".git"):
        t = t[:-4]
    return re.split(r"[/:]", t)[-1] or "repo"


def resolve(target: str, refresh: bool = False, ref: str | None = None) -> tuple[Path, str]:
    """Return (local directory, source description). Clones remote URLs with --depth 1."""
    m = SHORTHAND_RE.match(target)
    if m:
        target = f"https://github.com/{m.group(2)}"
    if not is_remote(target):
        p = Path(target).expanduser()
        if not p.is_dir():
            raise FileNotFoundError(f"no such directory: {target}")
        return p.resolve(), str(p.resolve())
    if shutil.which("git") is None:
        raise RuntimeError("git is not installed; cannot clone " + target)
    digest = hashlib.sha256((target + (ref or "")).encode()).hexdigest()[:10]
    dest = cache_dir() / f"{repo_name(target)}-{digest}"
    if dest.exists() and refresh:
        shutil.rmtree(dest)
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["git", "clone", "--depth", "1", "--quiet"]
        if ref:
            cmd += ["--branch", ref]
        cmd += [target, str(dest)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            shutil.rmtree(dest, ignore_errors=True)
            raise RuntimeError(f"git clone failed: {proc.stderr.strip()[:500]}")
    return dest, target

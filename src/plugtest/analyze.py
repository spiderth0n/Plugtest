"""Decipher a repository: languages, build systems, entry points, native deps, ports,
permissions, size and licence.

Everything here is static analysis of files on disk. Nothing in the target repo is executed.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "target",
    "build",
    ".gradle",
    ".idea",
    ".next",
    ".nuxt",
    "vendor",
    ".dart_tool",
    "Pods",
}
# Directories that may hold a built web frontend; scanned for web entry points but not languages.
WEB_DIRS = ("", "public", "web", "www", "static", "docs", "dist", "site", "app", "frontend")

EXT_LANG = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
}

BUILD_FILES = {
    "pyproject.toml": "python:pyproject",
    "setup.py": "python:setuptools",
    "setup.cfg": "python:setuptools",
    "requirements.txt": "python:requirements",
    "Pipfile": "python:pipenv",
    "poetry.lock": "python:poetry",
    "package.json": "node:npm",
    "yarn.lock": "node:yarn",
    "pnpm-lock.yaml": "node:pnpm",
    "tsconfig.json": "typescript:tsc",
    "vite.config.js": "node:vite",
    "vite.config.ts": "node:vite",
    "webpack.config.js": "node:webpack",
    "go.mod": "go:modules",
    "Cargo.toml": "rust:cargo",
    "pom.xml": "java:maven",
    "build.gradle": "jvm:gradle",
    "build.gradle.kts": "jvm:gradle",
    "settings.gradle": "jvm:gradle",
    "settings.gradle.kts": "jvm:gradle",
    "CMakeLists.txt": "c/cpp:cmake",
    "meson.build": "c/cpp:meson",
    "configure.ac": "c/cpp:autotools",
    "Makefile": "make",
    "makefile": "make",
    "GNUmakefile": "make",
    "Dockerfile": "docker",
    "docker-compose.yml": "docker:compose",
    "docker-compose.yaml": "docker:compose",
    "compose.yml": "docker:compose",
    "compose.yaml": "docker:compose",
}

# Python distributions that need native code. Value: (chaquopy_has_wheel, note)
PY_NATIVE = {
    "numpy": (True, "C extension; Chaquopy ships wheels"),
    "scipy": (True, "C/Fortran; Chaquopy ships wheels"),
    "pandas": (True, "C extension; Chaquopy ships wheels"),
    "pillow": (True, "C extension; Chaquopy ships wheels"),
    "opencv-python": (True, "Chaquopy ships opencv-python"),
    "opencv-python-headless": (True, "Chaquopy ships opencv"),
    "lxml": (True, "C extension; Chaquopy ships wheels"),
    "cryptography": (True, "Rust/C extension; Chaquopy ships wheels"),
    "pydantic-core": (True, "Rust extension; Chaquopy ships wheels"),
    "pydantic": (True, "depends on pydantic-core (Rust); Chaquopy ships wheels"),
    "scikit-learn": (True, "C/Cython; Chaquopy ships wheels"),
    "psutil": (True, "C extension"),
    "torch": (False, "PyTorch: no Chaquopy wheel for current versions; large/GPU"),
    "torchaudio": (False, "PyTorch audio: no Chaquopy wheel"),
    "torchvision": (False, "PyTorch vision: no Chaquopy wheel"),
    "tensorflow": (True, "TensorFlow: old Chaquopy wheels only (very large)"),
    "jax": (False, "JAX: no Android wheel"),
    "onnxruntime": (False, "onnxruntime: no Chaquopy wheel (use ONNX Runtime Android AAR instead)"),
    "pyaudio": (False, "PortAudio binding: no Android audio backend"),
    "sounddevice": (False, "PortAudio binding: no Android audio backend"),
    "psycopg2": (False, "libpq binding: no Chaquopy wheel"),
    "psycopg2-binary": (False, "libpq binding: no Chaquopy wheel"),
    "mysqlclient": (False, "libmysql binding: no Chaquopy wheel"),
    "pyqt5": (False, "desktop GUI toolkit"),
    "pyqt6": (False, "desktop GUI toolkit"),
    "pyside6": (False, "desktop GUI toolkit"),
    "wxpython": (False, "desktop GUI toolkit"),
    "pygame": (False, "SDL desktop binding"),
    "faiss-cpu": (False, "no Chaquopy wheel"),
    "llama-cpp-python": (False, "no Chaquopy wheel"),
    "uvloop": (False, "no Chaquopy wheel"),
}
PY_GPU = {
    "torch",
    "tensorflow",
    "tensorflow-gpu",
    "jax",
    "cupy",
    "onnxruntime-gpu",
    "xformers",
    "bitsandbytes",
    "vllm",
    "triton",
    "nvidia-cudnn-cu12",
    "accelerate",
}
NODE_NATIVE = {
    "sharp",
    "sqlite3",
    "better-sqlite3",
    "bcrypt",
    "canvas",
    "node-pty",
    "serialport",
    "robotjs",
    "puppeteer",
    "playwright",
    "electron",
    "@tensorflow/tfjs-node",
    "keytar",
    "usb",
    "ffi-napi",
    "zeromq",
    "re2",
    "cpu-features",
}
NODE_BUILTINS = {
    "fs",
    "path",
    "os",
    "child_process",
    "net",
    "http",
    "https",
    "tls",
    "dgram",
    "cluster",
    "worker_threads",
    "crypto",
    "stream",
    "zlib",
    "readline",
    "process",
    "dns",
    "vm",
    "module",
    "url",
    "util",
    "events",
    "buffer",
    "assert",
    "perf_hooks",
}
NODE_BUILTINS_PORTABLE = {"path", "util", "events", "url", "assert", "buffer"}

MCP_MARKERS = {
    "python": ("mcp", "fastmcp", "mcp-server", "modelcontextprotocol"),
    "node": ("@modelcontextprotocol/sdk", "fastmcp", "mcp-framework"),
    "go": ("github.com/mark3labs/mcp-go", "github.com/modelcontextprotocol/go-sdk"),
    "rust": ("rmcp", "mcp-server", "mcp-sdk"),
}
HTTP_MARKERS = {
    "python": (
        "flask",
        "fastapi",
        "django",
        "starlette",
        "aiohttp",
        "tornado",
        "bottle",
        "sanic",
        "uvicorn",
        "quart",
        "litestar",
        "gradio",
        "streamlit",
    ),
    "node": ("express", "koa", "fastify", "@hapi/hapi", "hapi", "next", "@nestjs/core", "hono"),
    "go": (
        "github.com/gin-gonic/gin",
        "github.com/labstack/echo",
        "github.com/gofiber/fiber",
        "github.com/go-chi/chi",
        "github.com/gorilla/mux",
    ),
    "rust": ("actix-web", "axum", "rocket", "warp", "hyper", "tide", "poem"),
    "java": ("spring-boot", "spring-boot-starter-web", "javalin", "jetty", "undertow", "micronaut", "ktor"),
}
WEB_UI_DEPS = (
    "react",
    "vue",
    "svelte",
    "@sveltejs/kit",
    "preact",
    "solid-js",
    "lit",
    "@angular/core",
    "vite",
    "next",
    "nuxt",
    "astro",
)

# Source patterns -> Android permission + why.
PERMISSION_PATTERNS: list[tuple[str, str, str]] = [
    (
        r"\b(requests|httpx|urllib\.request|aiohttp|fetch\(|axios|http\.Get|reqwest|HttpURLConnection|OkHttp|socket\.|net\.Dial|websocket)",
        "android.permission.INTERNET",
        "makes network requests or opens sockets",
    ),
    (
        r"\b(pyaudio|sounddevice|speech_recognition|AudioRecord|getUserMedia\(\s*\{\s*audio|MediaRecorder|cpal|portaudio|whisper)",
        "android.permission.RECORD_AUDIO",
        "records audio",
    ),
    (
        r"\b(cv2\.VideoCapture|getUserMedia\(\s*\{\s*video|Camera2|CameraX|picamera|nokhwa)",
        "android.permission.CAMERA",
        "uses a camera",
    ),
    (
        r"\b(navigator\.geolocation|geocoder\.ip|LocationManager|FusedLocation|gpsd)",
        "android.permission.ACCESS_FINE_LOCATION",
        "reads location",
    ),
    (
        r"\b(bleak|pybluez|BluetoothAdapter|noble|btleplug|web-bluetooth|navigator\.bluetooth)",
        "android.permission.BLUETOOTH_CONNECT",
        "uses Bluetooth",
    ),
    (
        r"\b(Notification\(|plyer\.notification|notify-send|new Notification\()",
        "android.permission.POST_NOTIFICATIONS",
        "posts notifications",
    ),
]
PORT_PATTERNS = [
    r"EXPOSE\s+(\d{2,5})",
    r"\.listen\(\s*(\d{2,5})",
    r"\bport\s*[=:]\s*(\d{2,5})\b",
    r"--port[ =](\d{2,5})",
    r"ListenAndServe\(\s*\"[^\"]*:(\d{2,5})\"",
    r"bind\(\s*\"[^\"]*:(\d{2,5})\"",
    r"localhost:(\d{2,5})",
    r"0\.0\.0\.0:(\d{2,5})",
    r"127\.0\.0\.1:(\d{2,5})",
    r"\"(\d{2,5}):\d{2,5}\"",
]
LICENSE_FILES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "LICENCE.md", "COPYING", "COPYING.md")
LICENSE_SIGNATURES = [
    ("AGPL-3.0", r"GNU AFFERO GENERAL PUBLIC LICENSE"),
    ("LGPL-3.0", r"GNU LESSER GENERAL PUBLIC LICENSE\s+Version 3"),
    ("LGPL-2.1", r"GNU LESSER GENERAL PUBLIC LICENSE\s+Version 2\.1"),
    ("GPL-3.0", r"GNU GENERAL PUBLIC LICENSE\s+Version 3"),
    ("GPL-2.0", r"GNU GENERAL PUBLIC LICENSE\s+Version 2"),
    ("Apache-2.0", r"Apache License,?\s+Version 2\.0"),
    ("MPL-2.0", r"Mozilla Public License,?\s+(Version|v\.?)\s*2\.0"),
    ("MIT", r"Permission is hereby granted, free of charge"),
    ("BSD-3-Clause", r"Neither the name of"),
    ("BSD-2-Clause", r"Redistribution and use in source and binary forms"),
    ("ISC", r"Permission to use, copy, modify, and/or distribute this software"),
    ("Unlicense", r"This is free and unencumbered software released into the public domain"),
]
COPYLEFT = {"GPL-2.0", "GPL-3.0", "AGPL-3.0", "LGPL-2.1", "LGPL-3.0", "MPL-2.0"}
MAX_READ = 256_000  # bytes read per file for pattern scanning
MAX_FILES = 20_000


@dataclass
class EntryPoint:
    kind: str  # mcp | cli | http | library | web
    language: str
    path: str
    detail: str = ""
    command: list[str] = field(default_factory=list)


@dataclass
class Analysis:
    name: str
    root: str
    source: str
    languages: dict[str, int] = field(default_factory=dict)  # language -> bytes
    primary_language: str = "unknown"
    build_systems: list[str] = field(default_factory=list)
    entry_points: list[EntryPoint] = field(default_factory=list)
    dependencies: dict[str, list[str]] = field(default_factory=dict)  # ecosystem -> names
    native_deps: list[dict[str, Any]] = field(default_factory=list)
    gpu: list[str] = field(default_factory=list)
    docker_only: bool = False
    ports: list[int] = field(default_factory=list)
    permissions: list[dict[str, str]] = field(default_factory=list)
    node_builtins: list[str] = field(default_factory=list)
    desktop_only: list[str] = field(default_factory=list)
    size_bytes: int = 0
    file_count: int = 0
    license: str = "unknown"
    license_file: str = ""
    notes: list[str] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)

    def has_entry(self, kind: str) -> bool:
        return any(e.kind == kind for e in self.entry_points)

    def entries(self, kind: str) -> list[EntryPoint]:
        return [e for e in self.entry_points if e.kind == kind]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read(path: Path, limit: int = MAX_READ) -> str:
    try:
        with path.open("rb") as fh:
            return fh.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower().strip()


def _req_name(spec: str) -> str:
    spec = spec.split(";")[0].strip()
    m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
    return _norm(m.group(1)) if m else ""


def walk(root: Path) -> list[Path]:
    """All regular files under root, skipping vendored/build dirs. Bounded by MAX_FILES."""
    out: list[Path] = []
    stack = [root]
    while stack and len(out) < MAX_FILES:
        d = stack.pop()
        try:
            children = sorted(d.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for child in children:
            if child.is_symlink():
                continue
            if child.is_dir():
                if child.name in SKIP_DIRS or child.name.startswith(".") and child.name not in (".github",):
                    continue
                stack.append(child)
            elif child.is_file():
                out.append(child)
    return out


# ---------------------------------------------------------------- dependency parsing


def python_deps(root: Path) -> tuple[list[str], dict[str, str], dict[str, Any]]:
    """Return (dependency names, console scripts, pyproject data)."""
    deps: list[str] = []
    scripts: dict[str, str] = {}
    data: dict[str, Any] = {}
    pp = root / "pyproject.toml"
    if pp.is_file():
        try:
            data = tomllib.loads(_read(pp))
        except tomllib.TOMLDecodeError:
            data = {}
        project = data.get("project", {})
        deps += [_req_name(d) for d in project.get("dependencies", []) if isinstance(d, str)]
        scripts.update({k: str(v) for k, v in project.get("scripts", {}).items()})
        poetry = data.get("tool", {}).get("poetry", {})
        deps += [_norm(k) for k in poetry.get("dependencies", {}) if k.lower() != "python"]
        scripts.update({k: str(v) for k, v in poetry.get("scripts", {}).items()})
    for req in sorted(root.glob("requirements*.txt")):
        for line in _read(req).splitlines():
            line = line.strip()
            if line and not line.startswith(("#", "-")):
                deps.append(_req_name(line))
    setup = root / "setup.py"
    if setup.is_file():
        text = _read(setup)
        m = re.search(r"install_requires\s*=\s*\[(.*?)\]", text, re.S)
        if m:
            deps += [_req_name(s) for s in re.findall(r"['\"]([^'\"]+)['\"]", m.group(1))]
        for name, target in re.findall(r"['\"]([\w.-]+)\s*=\s*([\w.]+:[\w.]+)['\"]", text):
            scripts[name] = target
    return sorted({d for d in deps if d}), scripts, data


def node_pkg(root: Path) -> dict[str, Any]:
    pj = root / "package.json"
    if not pj.is_file():
        return {}
    try:
        data = json.loads(_read(pj))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def go_deps(root: Path) -> tuple[str, list[str]]:
    gm = root / "go.mod"
    if not gm.is_file():
        return "", []
    text = _read(gm)
    module = (re.search(r"^module\s+(\S+)", text, re.M) or [None, ""])[1]
    reqs = re.findall(r"^\s*(?:require\s+)?([\w.-]+\.[\w.-]+/[\w./-]+)\s+v[\w.+-]+", text, re.M)
    return module, sorted(set(reqs))


def cargo_data(root: Path) -> dict[str, Any]:
    ct = root / "Cargo.toml"
    if not ct.is_file():
        return {}
    try:
        return tomllib.loads(_read(ct))
    except tomllib.TOMLDecodeError:
        return {}


def jvm_deps(root: Path) -> list[str]:
    deps: list[str] = []
    for name in ("build.gradle", "build.gradle.kts"):
        for f in [root / name, *root.glob(f"*/{name}")]:
            if f.is_file():
                deps += re.findall(r"(?:implementation|api|compile)\s*\(?\s*['\"]([\w.-]+:[\w.-]+)", _read(f))
    pom = root / "pom.xml"
    if pom.is_file():
        text = _read(pom)
        for g, a in re.findall(r"<groupId>([^<]+)</groupId>\s*<artifactId>([^<]+)</artifactId>", text):
            deps.append(f"{g}:{a}")
    return sorted(set(deps))


# ---------------------------------------------------------------- licence


def detect_license(root: Path, extra: list[str]) -> tuple[str, str]:
    for name in LICENSE_FILES:
        f = root / name
        if f.is_file():
            text = _read(f, 20_000)
            for spdx, sig in LICENSE_SIGNATURES:
                if re.search(sig, text, re.I):
                    return spdx, name
            return "custom/unrecognised", name
    for value in extra:
        if value:
            return value, ""
    return "none found", ""


# ---------------------------------------------------------------- main entry


def analyze(root: Path, source: str | None = None, name: str | None = None) -> Analysis:
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"not a directory: {root}")
    a = Analysis(name=name or root.name, root=str(root), source=source or str(root))
    files = walk(root)
    a.file_count = len(files)
    if len(files) >= MAX_FILES:
        a.notes.append(f"Stopped scanning after {MAX_FILES} files; results may be partial.")
    rel = {f: f.relative_to(root).as_posix() for f in files}

    # Languages and size
    for f in files:
        try:
            size = f.stat().st_size
        except OSError:
            continue
        a.size_bytes += size
        lang = EXT_LANG.get(f.suffix.lower())
        if lang is None and f.suffix == "" and _read(f, 64).startswith("#!") and "sh" in _read(f, 64).split("\n")[0]:
            lang = "shell"
        if lang:
            a.languages[lang] = a.languages.get(lang, 0) + size
        if f.name == "Dockerfile" or f.name.endswith(".Dockerfile"):
            a.languages["docker"] = a.languages.get("docker", 0) + size
    code_langs = {k: v for k, v in a.languages.items() if k not in ("html", "css", "docker", "shell")}
    pool = code_langs or a.languages
    a.primary_language = max(pool, key=pool.get) if pool else "unknown"

    # Build systems (top level, plus one level down for monorepos)
    seen: set[str] = set()
    for f in files:
        depth = rel[f].count("/")
        if depth <= 1 and f.name in BUILD_FILES:
            tag = BUILD_FILES[f.name]
            if tag not in seen:
                seen.add(tag)
                a.build_systems.append(tag)

    # Dependencies
    py_deps, py_scripts, pyproject = python_deps(root)
    pkg = node_pkg(root)
    node_deps = sorted(pkg.get("dependencies", {}) or {})
    node_dev = sorted(pkg.get("devDependencies", {}) or {})
    go_module, go_reqs = go_deps(root)
    cargo = cargo_data(root)
    rust_deps = sorted((cargo.get("dependencies") or {}).keys())
    jvm = jvm_deps(root)
    for eco, names in (("python", py_deps), ("node", node_deps), ("go", go_reqs), ("rust", rust_deps), ("jvm", jvm)):
        if names:
            a.dependencies[eco] = names
    if node_dev:
        a.facts["node_dev_dependencies"] = node_dev

    # Read source text once for pattern scans
    texts: dict[str, str] = {}
    for f in files:
        if EXT_LANG.get(f.suffix.lower()) or f.name in (
            "Dockerfile",
            "docker-compose.yml",
            "compose.yml",
            "Procfile",
            "package.json",
        ):
            texts[rel[f]] = _read(f)

    _entry_points(a, root, files, rel, texts, py_scripts, pyproject, pkg, go_module, cargo)
    _native_and_gpu(a, root, files, rel, texts, py_deps, node_deps, rust_deps)
    _ports_and_permissions(a, texts)

    lic_extra = [
        str((pyproject.get("project", {}) or {}).get("license", {}) or "")
        if isinstance((pyproject.get("project", {}) or {}).get("license"), str)
        else "",
        str(pkg.get("license", "") or ""),
        str((cargo.get("package") or {}).get("license", "") or ""),
    ]
    a.license, a.license_file = detect_license(root, lic_extra)
    if a.license in COPYLEFT:
        a.notes.append(f"{a.license} is copyleft: shipping this code inside an APK carries source-distribution obligations.")
    if a.license == "none found":
        a.notes.append("No licence found: you may not have the right to redistribute this code inside an app.")

    has_code = any(k in a.languages for k in ("python", "javascript", "typescript", "go", "rust", "java", "kotlin", "c", "cpp"))
    a.docker_only = "docker" in a.languages and not has_code and not a.entry_points
    if a.docker_only:
        a.notes.append("Only Docker files were found: the repo ships as a container image, which Android cannot run.")
    return a


def _add(a: Analysis, ep: EntryPoint) -> None:
    key = (ep.kind, ep.path)
    if all((e.kind, e.path) != key for e in a.entry_points):
        a.entry_points.append(ep)


def _python_module_for(path: str) -> str:
    p = path[:-3] if path.endswith(".py") else path
    if p.startswith("src/"):
        p = p[4:]
    if p.endswith("/__init__"):
        p = p[: -len("/__init__")]
    if p.endswith("/__main__"):
        p = p[: -len("/__main__")]
    return p.replace("/", ".")


def _entry_points(a, root, files, rel, texts, py_scripts, pyproject, pkg, go_module, cargo) -> None:
    py_files = [p for p in texts if p.endswith(".py") and not _is_test(p)]
    deps = {eco: set(_norm(d) for d in names) for eco, names in a.dependencies.items()}

    # ---------------- MCP servers
    # Strong markers only: an SDK server object, a stdio transport, or a hand-rolled "tools/list" handler.
    mcp_text = re.compile(
        r"(FastMCP\(|@mcp\.tool|@server\.list_tools|McpServer\(|stdio_server\(|StdioServerTransport|"
        r"NewMCPServer\(|ServeStdio\(|[\"']tools/list[\"']\s*[:)=]|==\s*[\"']tools/list[\"'])"
    )
    runnable = re.compile(r"(__name__\s*==\s*[\"']__main__|\bmain\(\)|\.run\(|ServeStdio\(|\.connect\()")
    found: list[tuple[int, EntryPoint]] = []
    for path, text in texts.items():
        if _is_test(path) or path.endswith(".json"):
            continue
        if mcp_text.search(text):
            lang = EXT_LANG.get(Path(path).suffix.lower(), "unknown")
            cmd: list[str] = []
            if lang == "python":
                cmd = ["python3", path]
            elif lang == "javascript":
                cmd = ["node", path]
            elif lang == "typescript":
                cmd = ["npx", "tsx", path]
            elif lang == "go":
                cmd = ["go", "run", "./" + Path(path).parent.as_posix()]
            rank = (0 if runnable.search(text) else 2) + (0 if re.search(r"(mcp|server)", path, re.I) else 1)
            found.append((rank, EntryPoint("mcp", lang, path, "speaks the Model Context Protocol (tools/list, tools/call)", cmd)))
    for _, ep in sorted(found, key=lambda x: (x[0], x[1].path))[:5]:
        _add(a, ep)
    for eco, markers in MCP_MARKERS.items():
        if deps.get(eco, set()) & {_norm(m) for m in markers}:
            if not a.has_entry("mcp"):
                _add(a, EntryPoint("mcp", eco, "(dependency)", f"depends on an MCP SDK ({eco})"))

    # ---------------- CLIs
    for name, target in py_scripts.items():
        _add(a, EntryPoint("cli", "python", target, f"console script '{name}'", [name]))
    cli_re = re.compile(r"\b(argparse|click|typer|fire|docopt)\b")
    for path in py_files:
        text = texts[path]
        if "__name__" in text and "__main__" in text:
            if cli_re.search(text) or path.endswith("__main__.py"):
                _add(a, EntryPoint("cli", "python", path, "script with a __main__ block and argument parser", ["python3", path]))
    bins = pkg.get("bin")
    if isinstance(bins, str):
        bins = {pkg.get("name", "cli"): bins}
    if isinstance(bins, dict):
        for name, target in bins.items():
            _add(a, EntryPoint("cli", "node", str(target), f"npm bin '{name}'", ["node", str(target)]))
    for path, text in texts.items():
        if path.endswith(".go") and re.search(r"^package main\b", text, re.M) and "func main()" in text:
            _add(
                a,
                EntryPoint(
                    "cli",
                    "go",
                    str(Path(path).parent.as_posix()),
                    "Go main package",
                    ["go", "run", "./" + Path(path).parent.as_posix()],
                ),
            )
    if (root / "src" / "main.rs").is_file() or cargo.get("bin"):
        _add(a, EntryPoint("cli", "rust", "src/main.rs", "Rust binary crate", ["cargo", "run", "--"]))
    for path, text in texts.items():
        if path.endswith((".java", ".kt")) and re.search(r"(public\s+static\s+void\s+main\s*\(|^fun\s+main\s*\()", text, re.M):
            _add(a, EntryPoint("cli", EXT_LANG[Path(path).suffix], path, "JVM main()"))
        if path.endswith((".c", ".cc", ".cpp")) and re.search(r"\bint\s+main\s*\(", text):
            _add(a, EntryPoint("cli", "c" if path.endswith(".c") else "cpp", path, "C/C++ main()"))
    for path in texts:
        if path.endswith(".sh") and not _is_test(path):
            _add(a, EntryPoint("cli", "shell", path, "shell script", ["bash", path]))

    # ---------------- HTTP services
    for eco, markers in HTTP_MARKERS.items():
        hit = deps.get(eco if eco != "java" else "jvm", set())
        found = [m for m in markers if _norm(m) in hit or any(_norm(m) in d for d in hit if eco == "java")]
        if found:
            _add(a, EntryPoint("http", eco, "(dependency)", "HTTP framework: " + ", ".join(found)))
    http_re = re.compile(
        r"(http\.createServer|HTTPServer\(|http\.ListenAndServe|app\.run\(|uvicorn\.run|serve_forever\(|TcpListener::bind)"
    )
    for path, text in texts.items():
        if not _is_test(path) and http_re.search(text):
            _add(a, EntryPoint("http", EXT_LANG.get(Path(path).suffix.lower(), "unknown"), path, "starts an HTTP/TCP server"))

    # ---------------- Libraries
    pkg_inits = sorted(p for p in texts if p.endswith("__init__.py") and not _is_test(p) and p.count("/") <= 2)
    if pkg_inits:
        top = pkg_inits[0]
        mod = _python_module_for(top)
        _add(a, EntryPoint("library", "python", top, f"importable package '{mod}'", [mod]))
    elif "python" in a.languages and pyproject.get("project"):
        name = str(pyproject["project"].get("name", "")).replace("-", "_")
        if name:
            _add(a, EntryPoint("library", "python", f"{name}", f"importable module '{name}'", [name]))
    elif "python" in a.languages:
        singles = [p for p in py_files if "/" not in p and p not in ("setup.py", "conftest.py")]
        if len(singles) == 1:
            _add(a, EntryPoint("library", "python", singles[0], f"single module '{singles[0][:-3]}'", [singles[0][:-3]]))
    main = pkg.get("main") or pkg.get("module") or (pkg.get("exports") if isinstance(pkg.get("exports"), str) else None)
    if pkg and not main and (root / "index.js").is_file():
        main = "index.js"
    if main:
        lang = "typescript" if str(main).endswith(".ts") else "javascript"
        _add(a, EntryPoint("library", lang, str(main).lstrip("./"), f"npm package '{pkg.get('name', '')}' main"))
    for path, text in texts.items():
        if path.endswith(".go") and not path.endswith("_test.go"):
            m = re.search(r"^package (\w+)", text, re.M)
            if m and m.group(1) != "main" and re.search(r"^func [A-Z]\w*\(", text, re.M):
                d = Path(path).parent.as_posix()
                _add(
                    a,
                    EntryPoint(
                        "library",
                        "go",
                        d if d != "." else ".",
                        f"Go package '{m.group(1)}' with exported funcs",
                        [go_module + ("/" + d if d not in (".", "") else ""), m.group(1)],
                    ),
                )
    if (root / "src" / "lib.rs").is_file() or cargo.get("lib"):
        crate_types = (cargo.get("lib") or {}).get("crate-type", [])
        _add(
            a,
            EntryPoint(
                "library",
                "rust",
                "src/lib.rs",
                "Rust library crate" + (f" (crate-type {crate_types})" if crate_types else ""),
                [str((cargo.get("package") or {}).get("name", ""))],
            ),
        )
    jvm_classes = []
    for path, text in texts.items():
        if path.endswith((".java", ".kt")) and not _is_test(path):
            pkgm = re.search(r"^package\s+([\w.]+)", text, re.M)
            cls = re.search(r"^public\s+(?:final\s+)?class\s+(\w+)", text, re.M) or re.search(
                r"^(?:object|class)\s+(\w+)", text, re.M
            )
            if cls and (re.search(r"public\s+static\s+\w", text) or re.search(r"^object\s+", text, re.M)):
                fq = (pkgm.group(1) + "." if pkgm else "") + cls.group(1)
                jvm_classes.append(fq)
                _add(a, EntryPoint("library", EXT_LANG[Path(path).suffix], path, f"class {fq} with static/object members", [fq]))
    if jvm_classes:
        a.facts["jvm_classes"] = sorted(jvm_classes)
    c_headers = [p for p in texts if p.endswith((".h", ".hpp")) and not _is_test(p)]
    if c_headers and not any(e.kind == "library" and e.language in ("c", "cpp") for e in a.entry_points):
        _add(a, EntryPoint("library", "c", c_headers[0], f"{len(c_headers)} C/C++ header(s)"))

    # ---------------- Web frontends
    deps_node = deps.get("node", set()) | {_norm(d) for d in a.facts.get("node_dev_dependencies", [])}
    for d in WEB_DIRS:
        idx = root / d / "index.html" if d else root / "index.html"
        if idx.is_file():
            pwa = any((root / d / m).is_file() for m in ("manifest.webmanifest", "manifest.json", "sw.js", "service-worker.js"))
            _add(
                a,
                EntryPoint(
                    "web",
                    "html",
                    (d + "/" if d else "") + "index.html",
                    "static web frontend" + (" (PWA)" if pwa else ""),
                    [d or "."],
                ),
            )
    ui = sorted(x for x in WEB_UI_DEPS if _norm(x) in deps_node)
    if ui:
        scripts = pkg.get("scripts", {}) or {}
        _add(
            a,
            EntryPoint(
                "web",
                "javascript",
                "package.json",
                "web framework: " + ", ".join(ui) + ("; has npm build script" if "build" in scripts else ""),
                ["npm", "run", "build"] if "build" in scripts else [],
            ),
        )
    a.facts["tests_detected"] = any(_is_test(p) for p in texts)


def _is_test(path: str) -> bool:
    parts = path.lower().split("/")
    name = parts[-1]
    return (
        any(p in ("test", "tests", "__tests__", "spec", "testdata", "examples") for p in parts[:-1])
        or name.startswith("test_")
        or name.endswith(("_test.py", "_test.go", ".test.js", ".test.ts", ".spec.js", ".spec.ts"))
    )


def _native_and_gpu(a, root, files, rel, texts, py_deps, node_deps, rust_deps) -> None:
    for d in py_deps:
        if d in PY_NATIVE:
            ok, note = PY_NATIVE[d]
            a.native_deps.append(
                {"ecosystem": "python", "name": d, "android": "chaquopy-wheel" if ok else "unavailable", "note": note}
            )
        if d in PY_GPU:
            a.gpu.append(d)
        if d in ("pyqt5", "pyqt6", "pyside6", "wxpython", "tkinter", "pygame", "pystray", "pyautogui", "pynput"):
            a.desktop_only.append(d)
    for d in node_deps:
        if d in NODE_NATIVE:
            a.native_deps.append(
                {"ecosystem": "node", "name": d, "android": "unavailable", "note": "native Node addon or desktop-only package"}
            )
        if d in ("electron", "puppeteer", "playwright", "robotjs"):
            a.desktop_only.append(d)
    if (root / "binding.gyp").is_file():
        a.native_deps.append(
            {"ecosystem": "node", "name": "binding.gyp", "android": "needs-ndk", "note": "node-gyp native addon"}
        )
    for d in rust_deps:
        if d.endswith("-sys"):
            a.native_deps.append(
                {
                    "ecosystem": "rust",
                    "name": d,
                    "android": "needs-ndk",
                    "note": "links a system C library; must be cross-compiled for Android",
                }
            )
    for path, text in texts.items():
        if path.endswith(".go") and re.search(r'^import\s+"C"', text, re.M):
            a.native_deps.append({"ecosystem": "go", "name": "cgo", "android": "needs-ndk", "note": f"cgo in {path}"})
            break
    for path, text in texts.items():
        if path.endswith(".py") and re.search(r"\b(subprocess|os\.system|os\.popen)\b", text) and not _is_test(path):
            a.facts.setdefault("spawns_processes", []).append(path)
        if path.endswith(".py") and re.search(
            r"^\s*(import|from)\s+(tkinter|PyQt5|PyQt6|PySide6|pyautogui|pynput|win32api|AppKit)\b", text, re.M
        ):
            mod = re.search(
                r"^\s*(?:import|from)\s+(tkinter|PyQt5|PyQt6|PySide6|pyautogui|pynput|win32api|AppKit)\b", text, re.M
            ).group(1)
            if mod.lower() not in a.desktop_only:
                a.desktop_only.append(mod.lower())
        if path.endswith((".java", ".kt")) and re.search(r"^import\s+(javax\.swing|java\.awt|javafx)\b", text, re.M):
            if "java.awt/swing" not in a.desktop_only:
                a.desktop_only.append("java.awt/swing")
        if path.endswith((".js", ".mjs", ".cjs", ".ts")) and not _is_test(path):
            for mod in re.findall(r"(?:require\(\s*['\"]|from\s+['\"]|import\s+['\"])(?:node:)?([\w/]+)['\"]", text):
                base = mod.split("/")[0]
                if base in NODE_BUILTINS and base not in a.node_builtins:
                    a.node_builtins.append(base)
        if re.search(r"\b(cuda|CUDA_VISIBLE_DEVICES|torch\.cuda|nvidia-smi)\b", text) and "cuda" not in a.gpu:
            a.gpu.append("cuda")
    a.node_builtins.sort()
    for path, text in texts.items():
        if Path(path).name == "Dockerfile":
            pkgs = re.findall(r"apt-get install[^\n]*?((?:\s+[a-z0-9][\w.+-]*)+)", text)
            if pkgs:
                a.native_deps.append(
                    {
                        "ecosystem": "system",
                        "name": " ".join(pkgs[0].split()[:8]),
                        "android": "unavailable",
                        "note": f"system packages installed in {path}",
                    }
                )
            if re.search(r"FROM\s+nvidia/", text) and "cuda" not in a.gpu:
                a.gpu.append("cuda")


def _ports_and_permissions(a: Analysis, texts: dict[str, str]) -> None:
    ports: set[int] = set()
    for path, text in texts.items():
        if _is_test(path):
            continue
        for pat in PORT_PATTERNS:
            for m in re.findall(pat, text):
                try:
                    p = int(m)
                except ValueError:
                    continue
                if 80 <= p <= 65535 and p not in (1000, 2000, 2024, 2025, 2026):
                    ports.add(p)
    a.ports = sorted(ports)[:20]
    seen: set[str] = set()
    for pat, perm, why in PERMISSION_PATTERNS:
        rx = re.compile(pat)
        for path, text in texts.items():
            if _is_test(path):
                continue
            if rx.search(text) and perm not in seen:
                seen.add(perm)
                a.permissions.append({"permission": perm, "why": why, "evidence": path})
                break
    if (a.ports or a.has_entry("http")) and "android.permission.INTERNET" not in seen:
        a.permissions.append(
            {
                "permission": "android.permission.INTERNET",
                "why": "serves or bridges over the network",
                "evidence": "entry points/ports",
            }
        )

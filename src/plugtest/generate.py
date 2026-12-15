"""Generate an Android library module (AAR) + harness app for a repo, per the chosen strategy."""

from __future__ import annotations

import json
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from . import __version__
from .analyze import SKIP_DIRS, Analysis, _is_test, analyze
from .calibrate import STRATEGIES, Calibration, calibrate
from .report import build_report, to_json, to_markdown
from .toolchain import android_sdk

AGP = "8.5.2"
KOTLIN = "1.9.24"
QUICKJS = "app.cash.quickjs:quickjs-android:0.9.2"
WEBKIT = "androidx.webkit:webkit:1.11.0"
CHAQUOPY = "16.0.0"
NDK = "26.3.11579264"
WEB_EXTS = {
    ".html",
    ".htm",
    ".css",
    ".js",
    ".mjs",
    ".json",
    ".webmanifest",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".ico",
    ".webp",
    ".woff",
    ".woff2",
    ".ttf",
    ".wasm",
    ".txt",
    ".mp3",
    ".ogg",
    ".wav",
    ".map",
    ".xml",
}
BACKEND = {
    "remote-bridge": "RemoteBridgeBackend",
    "jvm-library": "ReflectionBackend",
    "go-gomobile": "ReflectionBackend",
    "js-quickjs": "QuickJsBackend",
    "webview": "WebViewBackend",
    "python-chaquopy": "ChaquopyBackend",
    "native-ndk": "NativeBackend",
}
API_SURFACE = [
    "fun describe(): String",
    "fun listTools(): String",
    "fun invoke(name: String, jsonArgs: String): String",
    "fun start()",
    "fun stop()",
]
ABIS = '        ndk {\n            abiFilters += listOf("arm64-v8a", "x86_64")\n        }\n'


class BuildError(Exception):
    pass


@dataclass
class BuildResult:
    out: Path
    strategy: str
    on_device: bool
    files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)


def _tpl(rel: str) -> str:
    return resources.files("plugtest").joinpath("templates", *rel.split("/")).read_text(encoding="utf-8")


def _fill(text: str, values: dict[str, str]) -> str:
    for k, v in values.items():
        text = text.replace("@@" + k + "@@", v)
    left = re.findall(r"@@[A-Z_]+@@", text)
    if left:
        raise BuildError(f"unfilled template placeholders: {sorted(set(left))}")
    return text


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "repo"
    return s if s[0].isalpha() else "r" + s


class Writer:
    def __init__(self, out: Path):
        self.out = out
        self.files: list[str] = []

    def write(self, rel: str, text: str, executable: bool = False) -> None:
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        if executable:
            p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.files.append(rel)

    def copy(self, src: Path, rel: str) -> None:
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, p)
        self.files.append(rel)


def build(
    repo: Path,
    out: Path,
    strategy: str = "auto",
    *,
    source: str | None = None,
    name: str | None = None,
    js_entry: str | None = None,
    probe: bool = True,
    force: bool = False,
) -> BuildResult:
    a = analyze(repo, source=source, name=name)
    c = calibrate(a, None if strategy == "auto" else strategy)
    return generate(a, c, out, js_entry=js_entry, probe=probe, force=force)


def generate(
    a: Analysis, c: Calibration, out: Path, *, js_entry: str | None = None, probe: bool = True, force: bool = False
) -> BuildResult:
    out = out.resolve()
    root = Path(a.root)
    if out == root or root in out.parents:
        raise BuildError("--out must not be inside the analysed repo")
    if out.exists() and any(out.iterdir()):
        if not force:
            raise BuildError(f"{out} is not empty (use --force to replace it)")
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    sid = c.chosen
    slug = slugify(a.name)
    w = Writer(out)
    res = BuildResult(out=out, strategy=sid, on_device=c.on_device)
    chosen = c.get(sid)
    if not chosen.feasible:
        res.warnings.append(
            f"{sid} is not a workable strategy for this repo (score {chosen.score}): "
            + "; ".join(chosen.blockers or ["low score"])
        )

    parts: dict[str, str] = {
        k: ""
        for k in (
            "ROOT_PLUGINS",
            "PLUGIN_PLUGINS",
            "PLUGIN_DEFAULT_CONFIG",
            "PLUGIN_ANDROID",
            "PLUGIN_DEPS",
            "PLUGIN_TAIL",
            "HARNESS_DEFAULT_CONFIG",
            "HARNESS_DEPS",
            "HARNESS_APP_ATTRS",
            "KEEP_RULES",
        )
    }
    config: dict[str, Any] = {
        "plugtest": __version__,
        "name": a.name,
        "slug": slug,
        "strategy": sid,
        "family": STRATEGIES[sid]["family"],
        "source": a.source,
        "license": a.license,
        "verdict": c.verdict,
        "settings": {},
        "embedded": {},
    }
    if sid == "remote-bridge":
        permissions = ["android.permission.INTERNET"]
    else:
        permissions = sorted({p["permission"] for p in a.permissions})

    {
        "remote-bridge": lambda: _remote(a, w, config, parts, res, probe),
        "jvm-library": lambda: _jvm(a, w, config, parts, res),
        "js-quickjs": lambda: _js(a, w, config, parts, res, js_entry),
        "webview": lambda: _webview(a, w, config, parts, res),
        "python-chaquopy": lambda: _python(a, w, config, parts, res),
        "go-gomobile": lambda: _go(a, w, config, parts, res),
        "native-ndk": lambda: _native(a, w, config, parts, res),
    }[sid]()
    config["permissions"] = permissions
    res.config = config

    values = {
        "SLUG": slug,
        "VERSION": __version__,
        "STRATEGY": sid,
        "AGP": AGP,
        "KOTLIN": KOTLIN,
        "APP_ID": f"dev.plugtest.harness.{slug}",
        "LABEL": _xml(a.name),
        "BACKEND_CLASS": BACKEND[sid],
        **parts,
    }
    wrap = resources.files("plugtest").joinpath("templates", "android", "wrapper")
    for rel in ("gradlew", "gradlew.bat"):
        w.write(rel, wrap.joinpath(rel).read_text(encoding="utf-8"), executable=rel == "gradlew")
    jar = out / "gradle" / "wrapper" / "gradle-wrapper.jar"
    jar.parent.mkdir(parents=True, exist_ok=True)
    jar.write_bytes(wrap.joinpath("gradle", "wrapper", "gradle-wrapper.jar").read_bytes())
    w.files.append("gradle/wrapper/gradle-wrapper.jar")
    w.write(
        "gradle/wrapper/gradle-wrapper.properties",
        "distributionBase=GRADLE_USER_HOME\ndistributionPath=wrapper/dists\n"
        "distributionUrl=https\\://services.gradle.org/distributions/gradle-8.7-bin.zip\n"
        "networkTimeout=10000\nvalidateDistributionUrl=true\nzipStoreBase=GRADLE_USER_HOME\nzipStorePath=wrapper/dists\n",
    )
    w.write("settings.gradle.kts", _fill(_tpl("android/settings.gradle.kts"), values))
    w.write("build.gradle.kts", _fill(_tpl("android/build.gradle.kts"), values))
    w.write("gradle.properties", _tpl("android/gradle.properties"))
    w.write(".gitignore", _tpl("android/gitignore"))
    sdk = android_sdk()
    if sdk:
        w.write("local.properties", f"sdk.dir={sdk}\n")
    w.write("plugin/build.gradle.kts", _fill(_tpl("android/plugin.build.gradle.kts"), values))
    w.write("plugin/consumer-rules.pro", _fill(_tpl("android/consumer-rules.pro"), values))
    perm_xml = "".join(f'    <uses-permission android:name="{p}" />\n' for p in permissions)
    w.write("plugin/src/main/AndroidManifest.xml", _fill(_tpl("android/plugin.AndroidManifest.xml"), {"PERMISSIONS": perm_xml}))
    kdir = "plugin/src/main/java/dev/plugtest/"
    for f in ("PlugtestPlugin.kt", "PluginBackend.kt", "PlugtestConfig.kt", BACKEND[sid] + ".kt"):
        w.write(kdir + f, _tpl("android/kotlin/" + f))
    w.write(kdir + "Backends.kt", _fill(_tpl("android/kotlin/Backends.kt"), values))
    w.write("plugin/src/main/assets/plugtest/plugtest.json", json.dumps(config, indent=2) + "\n")
    w.write("harness/build.gradle.kts", _fill(_tpl("android/harness.build.gradle.kts"), values))
    w.write("harness/src/main/AndroidManifest.xml", _fill(_tpl("android/harness.AndroidManifest.xml"), values))
    w.write("harness/src/main/java/dev/plugtest/harness/MainActivity.kt", _tpl("android/harness/MainActivity.kt"))
    report = build_report(a, c)
    w.write("plugtest-report.json", to_json(report))
    w.write("plugtest-report.md", to_markdown(report))
    manifest = {
        **config,
        "app_id": values["APP_ID"],
        "api_surface": API_SURFACE,
        "warnings": res.warnings,
        "next_steps": res.next_steps,
    }
    w.write("plugtest.json", json.dumps(manifest, indent=2) + "\n")
    w.write("README.md", _readme(a, c, values["APP_ID"], res))
    res.files = w.files
    return res


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---------------------------------------------------------------- remote bridge


def bridge_config(a: Analysis) -> dict[str, Any]:
    root = a.root
    mcp = [e for e in a.entries("mcp") if e.command]
    if mcp:
        return {"mode": "mcp", "name": a.name, "command": mcp[0].command, "cwd": root, "timeout": 60}
    http = a.entries("http")
    if http:
        port = a.ports[0] if a.ports else 8000
        return {
            "mode": "http",
            "name": a.name,
            "base_url": f"http://127.0.0.1:{port}",
            "timeout": 60,
            "note": "start the service first (see its README), then this bridge",
        }
    cli = [e for e in a.entries("cli") if e.command]
    if cli:
        return {"mode": "cli", "name": a.name, "command": cli[0].command, "cwd": root, "timeout": 120}
    py = [e for e in a.entries("library") if e.language == "python" and e.command]
    if py:
        path = [root + "/src"] if (Path(root) / "src").is_dir() else [root]
        return {"mode": "pymodule", "name": a.name, "modules": [py[0].command[0]], "path": path}
    if a.docker_only:
        port = a.ports[0] if a.ports else 8080
        return {
            "mode": "http",
            "name": a.name,
            "base_url": f"http://127.0.0.1:{port}",
            "note": "run the container first (docker compose up / docker run -p ...)",
        }
    return {
        "mode": "cli",
        "name": a.name,
        "command": ["echo", "configure me"],
        "cwd": root,
        "note": "no entry point was detected; edit command",
    }


def probe_tools(cfg: dict[str, Any], timeout: float = 15.0) -> list[dict[str, Any]] | None:
    """Run the bridge logic in-process and ask for tools/list. Returns None if it fails."""
    from .bridge import load_bridge_module

    mod = load_bridge_module()
    try:
        br = mod.Bridge(dict(cfg, timeout=timeout))
    except (SystemExit, Exception):  # noqa: BLE001
        return None
    try:
        resp = br.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        return (resp or {}).get("result", {}).get("tools")
    except Exception:  # noqa: BLE001
        return None
    finally:
        br.close()


def _remote(a, w, config, parts, res, probe) -> None:
    cfg = bridge_config(a)
    config["settings"] = {"bridge_url": "http://127.0.0.1:8787", "bridge_token": "", "timeout_ms": 60000}
    config["bridge"] = {"mode": cfg["mode"]}
    parts["HARNESS_APP_ATTRS"] = '\n        android:usesCleartextTraffic="true"'
    w.write("bridge/plugtest_bridge.py", _tpl("bridge/plugtest_bridge.py"), executable=True)
    w.write("bridge/bridge.json", json.dumps(cfg, indent=2) + "\n")
    if probe and cfg["mode"] in ("mcp", "pymodule"):
        tools = probe_tools(cfg)
        if tools is not None:
            config["tools_snapshot"] = [t.get("name") for t in tools]
        else:
            res.warnings.append("could not start the repo locally to snapshot its tools (fine if it needs setup first)")
    if a.source != a.root:
        res.next_steps.append(f"clone {a.source} on the host and set 'cwd' in bridge/bridge.json to it")
    res.next_steps += [
        "on the PC: python3 bridge/plugtest_bridge.py (listens on 127.0.0.1:8787)",
        "USB phone: adb reverse tcp:8787 tcp:8787; LAN: add --host 0.0.0.0 --token <secret> and pass bridge_url/bridge_token",
        "./gradlew assembleDebug",
    ]


# ---------------------------------------------------------------- JVM


def _jvm_sources(root: Path) -> list[tuple[Path, str]]:
    found = []
    for f in sorted(root.rglob("*")):
        if not f.is_file() or f.suffix not in (".java", ".kt") or f.name.endswith(".gradle.kts"):
            continue
        rel = f.relative_to(root).as_posix()
        if any(part in SKIP_DIRS for part in f.relative_to(root).parts) or _is_test(rel) or "/test/" in "/" + rel:
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^package\s+([\w.]+)", text, re.M)
        pkg_path = m.group(1).replace(".", "/") + "/" if m else ""
        found.append((f, pkg_path + f.name))
    return found


def _jvm_coordinates(root: Path) -> list[str]:
    coords: list[str] = []
    for name in ("build.gradle", "build.gradle.kts"):
        for f in [root / name, *root.glob(f"*/{name}")]:
            if f.is_file():
                coords += re.findall(
                    r"^\s*(?:implementation|api)\s*\(?\s*['\"]([\w.-]+:[\w.-]+:[\w.+-]+)['\"]",
                    f.read_text(encoding="utf-8", errors="replace"),
                    re.M,
                )
    pom = root / "pom.xml"
    if pom.is_file():
        for block in re.findall(r"<dependency>(.*?)</dependency>", pom.read_text(encoding="utf-8", errors="replace"), re.S):
            if re.search(r"<scope>\s*(test|provided)\s*</scope>", block):
                continue
            g = re.search(r"<groupId>([^<]+)</groupId>", block)
            art = re.search(r"<artifactId>([^<]+)</artifactId>", block)
            v = re.search(r"<version>([^<$]+)</version>", block)
            if g and art and v:
                coords.append(f"{g.group(1).strip()}:{art.group(1).strip()}:{v.group(1).strip()}")
    skip = ("org.jetbrains.kotlin:kotlin-stdlib", "junit:", "org.junit")
    return sorted({c for c in coords if not c.startswith(skip)})


def _jvm(a, w, config, parts, res) -> None:
    root = Path(a.root)
    srcs = _jvm_sources(root)
    if not srcs:
        raise BuildError("no Java/Kotlin sources to embed")
    for f, rel in srcs:
        w.copy(f, "plugin/src/main/java/" + rel)
    classes = a.facts.get("jvm_classes", [])
    config["embedded"] = {"classes": classes, "sources": len(srcs)}
    deps = _jvm_coordinates(root)
    parts["PLUGIN_DEPS"] = "".join(f'    implementation("{d}")\n' for d in deps)
    if deps:
        res.warnings.append("copied JVM dependencies must be Android-compatible: " + ", ".join(deps))
    if not classes:
        res.warnings.append("no public static/object API found; listTools() will be empty")
    res.next_steps.append("./gradlew assembleDebug")


# ---------------------------------------------------------------- JS

_ESM_HINT = re.compile(r"^\s*(import\s[^(]|import\s*['\"{*]|export\s)", re.M)


def esm_to_cjs(src: str) -> str:
    """Best-effort ESM -> CommonJS for simple modules (no dynamic import, no top-level await)."""
    exported: list[str] = []
    counter = [0]

    def imp(m: re.Match) -> str:
        clause, mod = m.group(1).strip(), m.group(2)
        ns = re.match(r"\*\s+as\s+([\w$]+)", clause)
        if ns:
            return f"var {ns.group(1)} = require({json.dumps(mod)});"
        counter[0] += 1
        tmp = f"__pt_m{counter[0]}"
        lines = [f"var {tmp} = require({json.dumps(mod)});"]
        default = re.match(r"([\w$]+)\s*(,|$)", clause)
        if default:
            lines.append(f"var {default.group(1)} = __plugtest_default({tmp});")
        named = re.search(r"\{([^}]*)\}", clause)
        if named:
            for spec in named.group(1).split(","):
                spec = spec.strip()
                if spec:
                    src_name, _, alias = spec.partition(" as ")
                    lines.append(f"var {(alias or src_name).strip()} = {tmp}.{src_name.strip()};")
        return " ".join(lines)

    src = re.sub(r"^\s*import\s+([^'\";]+?)\s+from\s+['\"]([^'\"]+)['\"];?", imp, src, flags=re.M)
    src = re.sub(r"^\s*import\s+['\"]([^'\"]+)['\"];?", lambda m: f"require({json.dumps(m.group(1))});", src, flags=re.M)

    def reexp(m: re.Match) -> str:
        names, mod = m.group(1), m.group(2)
        base = f"require({json.dumps(mod)})" if mod else None
        out = []
        for spec in names.split(","):
            spec = spec.strip()
            if spec:
                local, _, alias = spec.partition(" as ")
                local, alias = local.strip(), (alias or local).strip()
                out.append(f"exports.{alias} = {base + '.' + local if base else local};")
        return " ".join(out)

    src = re.sub(r"^\s*export\s*\{([^}]*)\}\s*(?:from\s*['\"]([^'\"]+)['\"])?;?", reexp, src, flags=re.M)

    def default_decl(m: re.Match) -> str:
        exported.append("default=" + m.group(3))
        return m.group(1) + m.group(2) + m.group(3)

    src = re.sub(r"^(\s*)export\s+default\s+((?:async\s+)?function\s*\*?\s*|class\s+)([\w$]+)", default_decl, src, flags=re.M)

    def decl(m: re.Match) -> str:
        exported.append(m.group(3))
        return m.group(1) + m.group(2) + m.group(3)

    src = re.sub(
        r"^(\s*)export\s+((?:async\s+)?function\s*\*?\s*|const\s+|let\s+|var\s+|class\s+)([\w$]+)", decl, src, flags=re.M
    )
    src = re.sub(r"^(\s*)export\s+default\s+", r"\1exports.default = ", src, flags=re.M)
    tail = [f"exports.default = {n[8:]};" if n.startswith("default=") else f"exports.{n} = {n};" for n in exported]
    return src + ("\n" + "\n".join(tail) + "\n" if tail else "")


def bundle_js(root: Path, entry: str) -> str:
    """Bundle local JS files into one script with a CommonJS loader. No npm dependencies."""
    defs: dict[str, str] = {}
    for f in sorted(root.rglob("*")):
        if not f.is_file() or f.suffix not in (".js", ".cjs", ".mjs", ".json"):
            continue
        rel = f.relative_to(root).as_posix()
        if any(p in SKIP_DIRS or p in ("dist", "coverage") or p.startswith(".") for p in f.relative_to(root).parts[:-1]):
            continue
        if f.name in ("package.json", "package-lock.json", "tsconfig.json") or (_is_test(rel) and rel != entry):
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        if f.suffix == ".json":
            body = "module.exports = " + text.strip() + ";"
        else:
            body = esm_to_cjs(text) if (f.suffix == ".mjs" or _ESM_HINT.search(text)) else text
        defs[rel] = f"__plugtest_defs[{json.dumps(rel)}] = function (module, exports, require) {{\n{body}\n}};\n"
    if entry not in defs:
        raise BuildError(f"JS entry {entry} not found among bundled files")
    head = "/* Plugtest bundle: local JS files wrapped as CommonJS modules for QuickJS. */\nvar __plugtest_defs = {};\n"
    return head + "".join(defs.values()) + _tpl("js/prelude.js") + f"__plugtest_init({json.dumps(entry)});\n"


def _js_entry(a: Analysis, override: str | None) -> str:
    if override:
        return override.removeprefix("./")
    libs = [e for e in a.entries("library") if e.language in ("javascript", "typescript")]
    entry = libs[0].path if libs else "index.js"
    root = Path(a.root)
    for cand in (entry, entry + ".js", entry.rstrip("/") + "/index.js"):
        if (root / cand).is_file():
            return cand
    return entry


def _js(a, w, config, parts, res, js_entry) -> None:
    root = Path(a.root)
    entry = _js_entry(a, js_entry)
    esbuild = shutil.which("esbuild")
    if entry.endswith((".ts", ".tsx", ".mts")) or (esbuild and a.dependencies.get("node")):
        if not esbuild:
            raise BuildError(
                "a TypeScript entry needs esbuild on PATH (npm i -g esbuild), or pass --js-entry to a built .js file"
            )
        tmp = w.out / "build-js" / "entry.cjs"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        p = subprocess.run(
            [
                esbuild,
                str(root / entry),
                "--bundle",
                "--format=cjs",
                "--platform=neutral",
                "--main-fields=main,module",
                f"--outfile={tmp}",
            ],
            capture_output=True,
            text=True,
            cwd=root,
        )
        if p.returncode != 0:
            raise BuildError("esbuild failed: " + p.stderr[-800:])
        body = tmp.read_text(encoding="utf-8")
        shutil.rmtree(tmp.parent)
        text = (
            'var __plugtest_defs = {};\n__plugtest_defs["entry.cjs"] = function (module, exports, require) {\n'
            + body
            + "\n};\n"
            + _tpl("js/prelude.js")
            + '__plugtest_init("entry.cjs");\n'
        )
        config["embedded"] = {"entry": "entry.cjs", "bundler": "esbuild"}
    else:
        text = bundle_js(root, entry)
        config["embedded"] = {"entry": entry, "bundler": "plugtest-cjs"}
    w.write("plugin/src/main/assets/plugtest/js/bundle.js", text)
    parts["PLUGIN_DEPS"] = f'    implementation("{QUICKJS}")\n'
    parts["KEEP_RULES"] = "-keep class app.cash.quickjs.** { *; }\n"
    res.warnings.append("QuickJS runs plain ECMAScript: no Node APIs (fs, net, http, process...), synchronous exports only")
    res.next_steps.append("./gradlew assembleDebug")


# ---------------------------------------------------------------- WebView


def _webview(a, w, config, parts, res) -> None:
    root = Path(a.root)
    static = [e for e in a.entries("web") if e.language == "html"]
    if static:
        web_root = root / static[0].command[0] if static[0].command and static[0].command[0] != "." else root
        count = 0
        for f in sorted(web_root.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in WEB_EXTS:
                continue
            rel = f.relative_to(web_root)
            if any(p in SKIP_DIRS or p.startswith(".") for p in rel.parts[:-1]) or _is_test(rel.as_posix()):
                continue
            if f.name in ("package.json", "package-lock.json", "tsconfig.json"):
                continue
            w.copy(f, "plugin/src/main/assets/plugtest/web/" + rel.as_posix())
            count += 1
        config["embedded"] = {"entry": "index.html", "web_root": web_root.relative_to(root).as_posix(), "files": count}
    else:
        w.write(
            "plugin/src/main/assets/plugtest/web/index.html",
            "<!doctype html><meta charset=utf-8><title>Build the frontend first</title>"
            "<p>Run the repo's web build (e.g. npm run build) and rerun plugtest build.</p>\n",
        )
        config["embedded"] = {"entry": "index.html", "web_root": None, "files": 0}
        res.warnings.append("no built frontend found: run the repo's build (npm run build) and rerun plugtest build")
    parts["PLUGIN_DEPS"] = f'    implementation("{WEBKIT}")\n'
    res.warnings.append("pages that call a backend API will not work offline; only client-side code runs")
    res.next_steps.append("./gradlew assembleDebug")


# ---------------------------------------------------------------- Python


def _python(a, w, config, parts, res) -> None:
    root = Path(a.root)
    libs = [e for e in a.entries("library") if e.language == "python" and e.command]
    modules: list[str] = []
    if libs:
        mod = libs[0].command[0]
        modules.append(mod)
        top = mod.split(".")[0]
        base = root / "src" if (root / "src" / top).exists() or (root / "src" / (top + ".py")).exists() else root
        if (base / top).is_dir():
            for f in sorted((base / top).rglob("*.py")):
                if "__pycache__" not in f.parts:
                    w.copy(f, f"plugin/src/main/python/{top}/" + f.relative_to(base / top).as_posix())
        elif (base / (top + ".py")).is_file():
            w.copy(base / (top + ".py"), f"plugin/src/main/python/{top}.py")
    else:
        for e in a.entries("cli") + a.entries("mcp"):
            if e.language == "python" and e.path.endswith(".py") and "/" not in e.path:
                w.copy(root / e.path, "plugin/src/main/python/" + e.path)
                modules.append(e.path[:-3])
    if not modules:
        raise BuildError("no importable Python module found")
    w.write(
        "plugin/src/main/python/plugtest_entry.py", _fill(_tpl("python/plugtest_entry.py.tmpl"), {"MODULES": json.dumps(modules)})
    )
    bad = {d["name"] for d in a.native_deps if d["android"] == "unavailable"}
    pip = [d for d in a.dependencies.get("python", []) if d not in bad and d not in ("mcp", "fastmcp")]
    pyver = f"3.{min(max(sys.version_info.minor, 8), 13)}"
    parts["ROOT_PLUGINS"] = f'    id("com.chaquo.python") version "{CHAQUOPY}" apply false\n'
    parts["PLUGIN_PLUGINS"] = '    id("com.chaquo.python")\n'
    parts["PLUGIN_DEFAULT_CONFIG"] = ABIS
    parts["HARNESS_DEFAULT_CONFIG"] = ABIS
    pip_lines = "".join(f'                install("{d}")\n' for d in pip)
    parts["PLUGIN_TAIL"] = (
        "\nchaquopy {\n    defaultConfig {\n"
        f'        version = "{pyver}"\n'
        "        pip {\n" + pip_lines + "        }\n    }\n}\n"
    )
    config["embedded"] = {"modules": modules, "pip": pip, "python": pyver}
    if bad:
        res.warnings.append("skipped Python deps with no Android build: " + ", ".join(sorted(bad)))
    res.warnings.append(
        f"Chaquopy needs python{pyver} on the build machine and downloads its runtime from Maven; "
        "check Chaquopy's licence terms for your use"
    )
    res.next_steps.append("./gradlew assembleDebug")


# ---------------------------------------------------------------- Go / native


def _go(a, w, config, parts, res) -> None:
    libs = [e for e in a.entries("library") if e.language == "go" and len(e.command) == 2]
    if not libs:
        raise BuildError("gomobile bind needs a non-main Go package with exported functions")
    import_path, pkg = libs[0].command
    cls = f"{pkg}.{pkg[:1].upper()}{pkg[1:]}"
    config["embedded"] = {"classes": [cls], "skip": ["touch"], "go_package": import_path, "aar": "native/go/gobind.aar"}
    parts["PLUGIN_DEPS"] = '    compileOnly(fileTree("../native/go") { include("*.aar") })\n'
    parts["HARNESS_DEPS"] = '    implementation(fileTree("../native/go") { include("*.aar") })\n'
    script = (
        "#!/usr/bin/env bash\n"
        "# Requires Go, gomobile + gobind and the Android NDK (ANDROID_HOME and ANDROID_NDK_HOME set).\n"
        "#   go install golang.org/x/mobile/cmd/gomobile@latest golang.org/x/mobile/cmd/gobind@latest && gomobile init\n"
        "# Works on a copy of the repo so its go.mod is never modified.\n"
        "set -euo pipefail\n"
        'HERE="$(cd "$(dirname "$0")" && pwd)"\n'
        'WORK="$HERE/go/work"\n'
        'rm -rf "$WORK" && mkdir -p "$WORK"\n'
        f'cp -R "{a.root}/." "$WORK/"\n'
        'rm -rf "$WORK/.git"\n'
        'cd "$WORK"\n'
        "go get golang.org/x/mobile/bind\n"
        f'gomobile bind -target=android/arm64,android/amd64 -androidapi 26 -o "$HERE/go/gobind.aar" "{import_path}"\n'
        'echo "wrote $HERE/go/gobind.aar"\n'
    )
    w.write("native/build-go.sh", script, executable=True)
    w.write("native/go/.keep", "")
    res.warnings.append("scaffold: the Go code is only callable after native/build-go.sh produces gobind.aar")
    res.next_steps += ["native/build-go.sh", "./gradlew assembleDebug"]


def _native(a, w, config, parts, res) -> None:
    root = Path(a.root)
    is_rust = "rust" in a.languages and (root / "Cargo.toml").is_file()
    config["embedded"] = {"library": "plugtest_native", "toolchain": "cargo-ndk" if is_rust else "cmake"}
    parts["PLUGIN_DEFAULT_CONFIG"] = ABIS
    if is_rust:
        m = re.search(r'^name\s*=\s*"([^"]+)"', (root / "Cargo.toml").read_text(encoding="utf-8"), re.M)
        vals = {"NAME": a.name, "CRATE": m.group(1) if m else "repo", "REPO_PATH": a.root}
        w.write("native/rust-shim/Cargo.toml", _fill(_tpl("native/rust-shim/Cargo.toml"), vals))
        w.write("native/rust-shim/src/lib.rs", _fill(_tpl("native/rust-shim/src/lib.rs"), vals))
        w.write(
            "native/build-rust.sh",
            "#!/usr/bin/env bash\n# Requires rustup targets aarch64-linux-android x86_64-linux-android,\n"
            "# cargo install cargo-ndk, and ANDROID_NDK_HOME.\nset -euo pipefail\n"
            'cd "$(dirname "$0")/rust-shim"\n'
            "cargo ndk -t arm64-v8a -t x86_64 -o ../../plugin/src/main/jniLibs build --release\n",
            executable=True,
        )
        res.next_steps += [
            "edit native/rust-shim/src/lib.rs to call the crate",
            "native/build-rust.sh",
            "./gradlew assembleDebug",
        ]
    else:
        vals = {"NAME": a.name, "REPO_PATH": a.root}
        w.write("plugin/src/main/cpp/CMakeLists.txt", _fill(_tpl("native/CMakeLists.txt"), vals))
        w.write("plugin/src/main/cpp/jni_bridge.c", _tpl("native/jni_bridge.c"))
        w.write("plugin/src/main/cpp/plugtest_shim.c", _fill(_tpl("native/plugtest_shim.c"), vals))
        parts["PLUGIN_ANDROID"] = (
            "    externalNativeBuild {\n        cmake {\n"
            '            path = file("src/main/cpp/CMakeLists.txt")\n        }\n    }\n'
            f'    ndkVersion = "{NDK}"\n'
        )
        res.next_steps += [
            "edit plugin/src/main/cpp/plugtest_shim.c and CMakeLists.txt to wire in the repo",
            "./gradlew assembleDebug (needs the Android NDK and CMake from sdkmanager)",
        ]
    res.warnings.append("scaffold: the native shim only exposes a 'version' tool until you wire in the repo's functions")


# ---------------------------------------------------------------- README


def _readme(a: Analysis, c: Calibration, app_id: str, res: BuildResult) -> str:
    sid = c.chosen
    t = chr(96)
    lines = [
        f"# {a.name}: Android plugin generated by Plugtest",
        "",
        f"Strategy: **{sid}** ({STRATEGIES[sid]['title']}).",
        "",
        c.verdict,
        "",
    ]
    if not c.on_device:
        lines += [
            "> This plugin does **not** run the repo on the phone. The repo runs on a PC/server next to",
            f"> {t}bridge/plugtest_bridge.py{t}, and the plugin calls it over HTTP.",
            "",
        ]
    lines += [
        "## Layout",
        "",
        f"- {t}plugin/{t}: Android library (AAR) with {t}dev.plugtest.PlugtestPlugin{t}",
        f"- {t}harness/{t}: tiny app to list and invoke tools",
        f"- {t}plugtest-report.md{t} and {t}.json{t}: the analysis and strategy scores",
    ]
    if sid == "remote-bridge":
        lines += [f"- {t}bridge/{t}: host-side bridge ({t}plugtest_bridge.py{t} + {t}bridge.json{t})"]
    lines += [
        "",
        "## API",
        "",
        t * 3 + "kotlin",
        'val plugin = PlugtestPlugin(context)  // or PlugtestPlugin(context, mapOf("bridge_url" to url))',
        "plugin.start()",
        "plugin.describe()                    // JSON object",
        "plugin.listTools()                   // JSON array of {name, description, inputSchema}",
        'plugin.invoke("tool", "{\\"x\\": 1}")    // JSON result',
        "plugin.stop()",
        t * 3,
        "",
        "Calls block: run them off the main thread.",
        "",
        "## Build and run",
        "",
    ]
    lines += [f"{i}. {s}" for i, s in enumerate(res.next_steps, 1)]
    lines += [
        "",
        f"Install the harness: {t}adb install -r harness/build/outputs/apk/debug/harness-debug.apk{t} (app id {t}{app_id}{t}).",
        "",
        f"Or check everything with {t}plugtest verify .{t}",
        "",
    ]
    if res.warnings:
        lines += ["## Caveats", ""] + [f"- {x}" for x in res.warnings] + [""]
    lines += [
        "## Licence",
        "",
        f"The wrapped repo is licensed {a.license}. Its licence, not Plugtest's, governs the code copied into this plugin.",
        "",
    ]
    return "\n".join(lines)

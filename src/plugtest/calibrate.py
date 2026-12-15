"""Calibrate: score every Android integration strategy for an analysed repo and pick one.

Scores are heuristics (0-100). A strategy below FEASIBLE is treated as not workable. The report
always says plainly when nothing can run on-device and the repo must use the remote bridge.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .analyze import NODE_BUILTINS_PORTABLE, Analysis

FEASIBLE = 50

STRATEGIES: dict[str, dict[str, str]] = {
    "jvm-library": {"family": "embedded", "title": "Kotlin/Java as a direct library", "generator": "full"},
    "python-chaquopy": {"family": "embedded", "title": "Python on-device via Chaquopy", "generator": "full"},
    "js-quickjs": {"family": "embedded", "title": "JS/TS on-device via bundled QuickJS", "generator": "full"},
    "go-gomobile": {"family": "embedded", "title": "Go via gomobile bind", "generator": "scaffold"},
    "native-ndk": {"family": "embedded", "title": "Rust/C/C++ via the NDK + JNI (cargo-ndk/CMake)", "generator": "scaffold"},
    "webview": {"family": "webview", "title": "WebView for a web frontend/PWA", "generator": "full"},
    "remote-bridge": {
        "family": "remote",
        "title": "Remote bridge: repo runs on a PC/server, plugin talks HTTP JSON-RPC",
        "generator": "full",
    },
}


@dataclass
class StrategyScore:
    id: str
    title: str
    family: str
    generator: str
    score: int = 0
    reasons: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    applicable: bool = True

    @property
    def feasible(self) -> bool:
        return self.applicable and self.score >= FEASIBLE and not self.blockers

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["feasible"] = self.feasible
        return d


@dataclass
class Calibration:
    scores: list[StrategyScore]
    chosen: str
    on_device: bool
    verdict: str
    why: list[str]

    def get(self, sid: str) -> StrategyScore:
        return next(s for s in self.scores if s.id == sid)

    def to_dict(self) -> dict[str, Any]:
        return {
            "chosen": self.chosen,
            "on_device": self.on_device,
            "verdict": self.verdict,
            "why": self.why,
            "feasible_threshold": FEASIBLE,
            "strategies": [s.to_dict() for s in sorted(self.scores, key=lambda s: -s.score)],
        }


def _new(sid: str) -> StrategyScore:
    meta = STRATEGIES[sid]
    return StrategyScore(sid, meta["title"], meta["family"], meta["generator"])


def _clamp(n: int) -> int:
    return max(0, min(100, n))


def _common_penalties(a: Analysis, s: StrategyScore) -> None:
    if a.gpu:
        s.score -= 60
        s.blockers.append("needs a GPU/CUDA stack (" + ", ".join(sorted(set(a.gpu))) + ") that Android apps cannot use")
    if a.desktop_only:
        s.score -= 50
        s.blockers.append("uses desktop-only APIs (" + ", ".join(sorted(set(a.desktop_only))) + ")")
    if a.docker_only:
        s.score -= 80
        s.blockers.append("ships only as a Docker image")
    if a.size_bytes > 200_000_000:
        s.score -= 20
        s.reasons.append(f"repo is large ({a.size_bytes // 1_000_000} MB); APK size will suffer")


def score_jvm(a: Analysis) -> StrategyScore:
    s = _new("jvm-library")
    if not ({"java", "kotlin"} & set(a.languages)):
        s.applicable, s.score = False, 0
        s.reasons.append("no Java/Kotlin sources")
        return s
    libs = [e for e in a.entries("library") if e.language in ("java", "kotlin")]
    if libs:
        s.score = 88
        s.reasons.append(f"{len(libs)} public class(es) with static/object members can be called directly via reflection")
    else:
        s.score = 45
        s.reasons.append("JVM code found but no public static/object API to call")
    if a.dependencies.get("jvm"):
        s.score -= 8
        s.reasons.append("its Gradle/Maven dependencies are copied as-is and must be Android-compatible")
    _common_penalties(a, s)
    s.score = _clamp(s.score)
    return s


def score_python(a: Analysis) -> StrategyScore:
    s = _new("python-chaquopy")
    if "python" not in a.languages:
        s.applicable, s.score = False, 0
        s.reasons.append("no Python sources")
        return s
    if a.has_entry("library"):
        s.score = 78
        s.reasons.append("importable Python module; its public functions become tools")
    elif a.has_entry("cli") or a.has_entry("mcp"):
        s.score = 55
        s.reasons.append("Python scripts only; their module-level public functions are exposed")
    else:
        s.score = 40
    if a.has_entry("mcp"):
        s.score -= 20
        s.reasons.append("it is an MCP server; on-device Plugtest would call its Python functions in-process, not its tools")
        mcp_paths = {e.path for e in a.entries("mcp")}
        if any(e.path in mcp_paths for e in a.entries("library")):
            s.score -= 15
            s.reasons.append("its only importable module is the server itself, whose public functions are protocol plumbing")
    bad = [d for d in a.native_deps if d["ecosystem"] == "python" and d["android"] == "unavailable"]
    okn = [d for d in a.native_deps if d["ecosystem"] == "python" and d["android"] == "chaquopy-wheel"]
    if bad:
        s.score -= 45
        s.blockers.append("Python deps with no Android build: " + ", ".join(d["name"] for d in bad))
    if okn:
        s.score -= min(20, 5 * len(okn))
        s.reasons.append("native deps that Chaquopy ships prebuilt: " + ", ".join(d["name"] for d in okn))
    if a.facts.get("spawns_processes"):
        s.score -= 15
        s.reasons.append("spawns subprocesses, which mostly fail inside an Android app sandbox")
    if a.has_entry("http"):
        s.score -= 10
        s.reasons.append("it is a web service; running servers inside an app is possible but awkward")
    _common_penalties(a, s)
    s.score = _clamp(s.score)
    return s


def score_js(a: Analysis) -> StrategyScore:
    s = _new("js-quickjs")
    if not ({"javascript", "typescript"} & set(a.languages)):
        s.applicable, s.score = False, 0
        s.reasons.append("no JS/TS sources")
        return s
    libs = [e for e in a.entries("library") if e.language in ("javascript", "typescript")]
    s.score = 75 if libs else 40
    s.reasons.append("exported functions run in an embedded QuickJS engine" if libs else "no npm main/exported module found")
    if a.languages.get("typescript", 0) > a.languages.get("javascript", 0):
        s.score -= 15
        s.reasons.append("TypeScript must be transpiled first (Plugtest uses esbuild if it is on PATH)")
    deps = a.dependencies.get("node", [])
    if deps:
        s.score -= 35
        s.blockers.append(
            "has npm runtime dependencies (" + ", ".join(deps[:6]) + "); pre-bundle to one file with esbuild and pass --js-entry"
        )
    nonport = [b for b in a.node_builtins if b not in NODE_BUILTINS_PORTABLE]
    if nonport:
        s.score -= 50
        s.blockers.append(
            "uses Node built-ins QuickJS lacks ("
            + ", ".join(nonport)
            + "); nodejs-mobile could host it but Plugtest does not generate that"
        )
    if any(d["ecosystem"] == "node" for d in a.native_deps):
        s.score -= 30
        s.blockers.append("native Node addons cannot load in QuickJS")
    if a.has_entry("web") and not libs:
        s.score -= 20
    _common_penalties(a, s)
    s.score = _clamp(s.score)
    return s


def score_go(a: Analysis) -> StrategyScore:
    s = _new("go-gomobile")
    if "go" not in a.languages:
        s.applicable, s.score = False, 0
        s.reasons.append("no Go sources")
        return s
    libs = [e for e in a.entries("library") if e.language == "go"]
    if libs:
        s.score = 68
        s.reasons.append("non-main package with exported funcs; gomobile bind turns it into Java classes")
    else:
        s.score = 30
        s.blockers.append("only package main found; gomobile bind needs a library package with exported functions")
    if any(d["name"] == "cgo" for d in a.native_deps):
        s.score -= 20
        s.reasons.append("uses cgo; C parts must cross-compile with the NDK")
    s.reasons.append("only exported funcs with gomobile-supported types (string, numbers, bool, []byte) are callable")
    _common_penalties(a, s)
    s.score = _clamp(s.score)
    return s


def score_native(a: Analysis) -> StrategyScore:
    s = _new("native-ndk")
    langs = {"rust", "c", "cpp"} & set(a.languages)
    if not langs:
        s.applicable, s.score = False, 0
        s.reasons.append("no Rust/C/C++ sources")
        return s
    s.score = 55
    if "rust" in langs and a.has_entry("library"):
        s.score += 5
        s.reasons.append("Rust library crate; build with cargo-ndk")
    if {"c", "cpp"} & langs:
        s.reasons.append("C/C++ code; build with the NDK's CMake toolchain")
    s.reasons.append("you must implement a 3-function C ABI shim (tools JSON, invoke, free); Plugtest generates the skeleton")
    sysdeps = [d for d in a.native_deps if d["ecosystem"] == "rust"]
    if sysdeps:
        s.score -= 10
        s.reasons.append(
            "-sys crates link C libraries that must also be cross-compiled: " + ", ".join(d["name"] for d in sysdeps)
        )
    if a.has_entry("cli") and not a.has_entry("library"):
        s.score -= 10
        s.reasons.append("only a binary entry point; you need to carve out a library API")
    _common_penalties(a, s)
    s.score = _clamp(s.score)
    return s


def score_webview(a: Analysis) -> StrategyScore:
    s = _new("webview")
    webs = a.entries("web")
    if not webs:
        s.applicable, s.score = False, 0
        s.reasons.append("no web frontend found")
        return s
    static = [e for e in webs if e.language == "html"]
    if static:
        s.score = 82
        s.reasons.append("static frontend at " + static[0].path + " is bundled into the plugin's assets")
        if any("PWA" in e.detail for e in static):
            s.score += 5
            s.reasons.append("it is already a PWA")
    else:
        s.score = 58
        s.reasons.append("framework frontend: run its build first; Plugtest bundles the built folder (dist/ or build/)")
    if a.has_entry("http") and not static:
        s.score -= 15
        s.reasons.append("the UI appears to be served by a backend, which will not exist on-device")
    s.reasons.append("tools are limited to opening the UI; the page's own JS does the work")
    if a.gpu or a.docker_only:
        _common_penalties(a, s)
    s.score = _clamp(s.score)
    return s


def score_remote(a: Analysis) -> StrategyScore:
    s = _new("remote-bridge")
    if a.has_entry("mcp"):
        s.score = 75
        s.reasons.append("MCP server: the host bridge forwards tools/list and tools/call 1:1")
    elif a.has_entry("http"):
        s.score = 66
        s.reasons.append("HTTP service: the bridge exposes a generic 'request' tool against it")
    elif a.has_entry("cli"):
        s.score = 58
        s.reasons.append("CLI: the bridge exposes a 'run' tool that runs the configured command with your arguments")
    elif any(e.kind == "library" and e.language == "python" for e in a.entry_points):
        s.score = 55
        s.reasons.append("Python library: the bridge imports it and exposes its public functions")
    elif a.docker_only:
        s.score = 55
        s.reasons.append("start the container on the host and point the bridge's http mode at it")
    else:
        s.score = 35
        s.reasons.append("no runnable entry point found for the bridge to drive")
    s.reasons.append("always needs a PC/server running the repo, reachable from the phone (adb reverse, LAN or a tunnel)")
    s.score = _clamp(s.score)
    return s


def calibrate(a: Analysis, force: str | None = None) -> Calibration:
    scores = [score_jvm(a), score_python(a), score_js(a), score_go(a), score_native(a), score_webview(a), score_remote(a)]
    by_id = {s.id: s for s in scores}
    embedded = sorted((s for s in scores if s.family != "remote" and s.feasible), key=lambda s: -s.score)
    remote = by_id["remote-bridge"]
    why: list[str] = []
    if force and force != "auto":
        if force not in by_id:
            raise ValueError(f"unknown strategy {force!r}; choose from {', '.join(STRATEGIES)}")
        chosen = by_id[force]
        why.append(f"strategy forced with --strategy {force}")
        if not chosen.feasible:
            why.append(f"warning: {force} scored {chosen.score} with blockers: " + "; ".join(chosen.blockers or ["low score"]))
    elif embedded and embedded[0].score >= remote.score - 10:
        chosen = embedded[0]
        why.append(f"{chosen.title} scored {chosen.score}, the best on-device option")
        why += chosen.reasons[:3]
    elif (
        remote.score < FEASIBLE
        and not embedded
        and any(s.applicable and s.family != "remote" and s.score > remote.score for s in scores)
    ):
        chosen = max((s for s in scores if s.family != "remote" and s.applicable), key=lambda s: s.score)
        why.append(
            f"nothing is clearly workable; {chosen.id} ({chosen.score}) is the best guess and the bridge has no entry point to run"
        )
        why += chosen.blockers + chosen.reasons[:2]
    else:
        chosen = remote
        if embedded:
            why.append(
                f"on-device option {embedded[0].id} ({embedded[0].score}) trails the remote bridge ({remote.score}) by more than 10 points"
            )
        else:
            why.append("no on-device strategy is workable for this repo")
            for s in scores:
                if s.applicable and s.family != "remote":
                    why.append(f"{s.id}: " + "; ".join(s.blockers or [f"score {s.score} below {FEASIBLE}"]))
        why += remote.reasons[:2]
    on_device = chosen.family != "remote"
    if on_device and not chosen.feasible:
        verdict = (
            f"No strategy is clearly workable. Best guess: {chosen.title} (score {chosen.score}); expect manual work. "
            "If it cannot be made to build for Android, run it on a PC behind the remote bridge."
        )
    elif on_device:
        verdict = f"Can run on-device using {chosen.title} (score {chosen.score})."
        if chosen.generator == "scaffold":
            verdict += " Plugtest generates a scaffold; you must run the native build script and finish the shim."
    elif embedded:
        verdict = (
            f"Best served by the remote bridge: the repo runs on a PC/server and the plugin calls it over HTTP. "
            f"On-device {embedded[0].id} is possible but scores lower ({embedded[0].score} vs {remote.score})."
        )
    else:
        verdict = (
            "Cannot run on-device as-is. Falls back to the remote bridge: the repo runs on a PC/server and "
            "the Android plugin calls it over HTTP."
        )
    return Calibration(scores, chosen.id, on_device, verdict, why)

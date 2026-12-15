# Plugtest

Plugtest deciphers a repository and calibrates it into an **Android plugin**: an Android library (AAR) with one uniform Kotlin API, a tiny harness app to try it, and, when the code can't run on a phone, a host-side bridge so the phone can still call it.

It does not pretend every repo runs on Android. It scores every integration strategy, picks the best one, and **says plainly when a repo can't run on-device** (GPU stacks, Docker-only images, desktop GUIs, native deps with no Android build, Node servers...). Those fall back to a remote bridge.

```bash
plugtest build https://github.com/owner/repo --out ./repo-android && plugtest verify ./repo-android
```

## What it does

| Step | Command | Output |
|---|---|---|
| Decipher | `plugtest analyze <git-url or path>` | languages and build systems (Python, Node/TS, Go, Rust, Java/Kotlin, C/C++, shell, Docker), entry points (MCP server, CLI, HTTP service, library API, web frontend), native deps, GPU use, ports, Android permissions, size and licence, as JSON + Markdown |
| Calibrate | part of `analyze` and `build` | a 0-100 score, reasons and blockers for each strategy, the chosen one, and a plain verdict |
| Generate | `plugtest build <repo> --out <dir> [--strategy auto or an id]` | `plugin/` (AAR), `harness/` (APK), Gradle wrapper and settings, reports, and `bridge/` for the remote strategy |
| Verify | `plugtest verify <dir>` | static checks (manifest permissions vs analysis, API surface, wiring), `./gradlew assembleDebug` if the Android SDK is present, and with adb + a device: install the harness and run a smoke invoke |
| Doctor | `plugtest doctor` | which toolchains (JDK, SDK, NDK, adb, node, esbuild, Go/gomobile, cargo-ndk, docker) are available |

## Strategies and their honest limits

| id | Family | Generator | Works when | Limits |
|---|---|---|---|---|
| `jvm-library` | on-device | full | Java/Kotlin code with public static methods or Kotlin `object`s | Called by reflection; parameters must be String/Int/Long/Double/Float/Boolean. JVM deps are copied as-is and must be Android-compatible (no AWT/Swing/JavaFX). |
| `python-chaquopy` | on-device | full | an importable Python module, pure Python or deps Chaquopy ships prebuilt (numpy, pandas, pillow...) | Public module functions become tools. No PyTorch/JAX/onnxruntime/PortAudio/psycopg2 wheels. Subprocesses mostly fail in the app sandbox. Needs a matching host Python at build time; Chaquopy has its own licence terms. |
| `js-quickjs` | on-device | full | plain JS (CommonJS or simple ESM) with no npm runtime deps and no Node built-ins | QuickJS is not Node: no `fs`, `net`, `http`, `process`; synchronous exports only. TypeScript or npm deps need `esbuild` on PATH to pre-bundle. nodejs-mobile is not generated. |
| `go-gomobile` | on-device | scaffold | a non-main Go package with exported funcs | Run `native/build-go.sh` (Go + gomobile + NDK) to make `gobind.aar`. Only gomobile-supported types. |
| `native-ndk` | on-device | scaffold | Rust crates (cargo-ndk) or C/C++ (CMake) | You implement a 3-function C ABI shim (tools JSON, invoke, free). Plugtest generates the skeleton, the JNI glue and the build wiring; the shim only exposes `version` until you wire in real functions. |
| `webview` | on-device | full | a static or already-built web frontend / PWA | Bundled into assets and served from `https://appassets.androidplatform.net/`. Calls to a backend API won't work offline. Framework apps must be built first (`npm run build`). |
| `remote-bridge` | remote | full | anything with an MCP server, HTTP service, CLI or Python library | The repo runs on a PC/server next to `bridge/plugtest_bridge.py`; the phone needs to reach it (adb reverse, LAN with a token, or a tunnel). Nothing runs on the phone. |

Auto mode picks the best workable on-device strategy unless the remote bridge scores more than 10 points higher. If no on-device strategy is workable, it falls back to `remote-bridge` and the report says **"Cannot run on-device as-is"**. Scores come from static analysis and are heuristics; read the blockers.

## Uniform Kotlin API

Every generated plugin exposes the same class, whatever backs it:

```kotlin
val plugin = dev.plugtest.PlugtestPlugin(context)   // or PlugtestPlugin(context, mapOf("bridge_url" to "http://192.168.1.5:8787", "bridge_token" to "..."))
plugin.start()
plugin.describe()                      // JSON: name, strategy, source, licence, permissions, settings
plugin.listTools()                     // JSON array of {name, description, inputSchema} (MCP style)
plugin.invoke("echo", "{\"text\":\"hi\"}")   // JSON result
plugin.stop()
```

Calls block (network, script engines), so call them off the main thread. `createView(context)` returns the WebView for the `webview` strategy and `null` otherwise.

## Quick start

```bash
git clone https://github.com/spiderth0n/Plugtest && cd Plugtest
make install                       # .venv + plugtest (no runtime deps beyond Python 3.11+)
.venv/bin/plugtest doctor
.venv/bin/plugtest analyze gh:owner/repo            # writes plugtest-reports/<name>.json and .md
.venv/bin/plugtest build examples/echo-mcp --out /tmp/echo-android
.venv/bin/plugtest verify /tmp/echo-android         # static checks + gradle if the SDK exists
```

### Remote bridge in practice

```bash
python3 /tmp/echo-android/bridge/plugtest_bridge.py          # on the PC, listens on 127.0.0.1:8787
adb reverse tcp:8787 tcp:8787                                 # phone over USB reaches it as 127.0.0.1:8787
adb install -r /tmp/echo-android/harness/build/outputs/apk/debug/harness-debug.apk
```

On a LAN, start the bridge with `--host 0.0.0.0 --token <secret>` (it refuses a non-loopback address without a token) and pass `bridge_url`/`bridge_token` to `PlugtestPlugin` or as harness intent extras. The bridge speaks MCP-style JSON-RPC on `POST /mcp` and has four modes in `bridge.json`: `mcp` (spawn a stdio MCP server and forward 1:1), `http` (one `request` tool against a running service), `cli` (one `run` tool, no shell), `pymodule` (public functions of a Python module). It is plain HTTP: use a token and a trusted network, or put it behind a TLS tunnel.

### Building the Android side

You need JDK 17 and the Android SDK (platform 34, build-tools 34). Plugtest finds `ANDROID_HOME`/`ANDROID_SDK_ROOT` or common install paths, writes `local.properties`, and `plugtest verify` runs `./gradlew assembleDebug` for you. Outputs: `plugin/build/outputs/aar/plugin-debug.aar` and `harness/build/outputs/apk/debug/harness-debug.apk`. With a device attached, `plugtest verify` installs the harness, starts it with a smoke flag and waits for `PLUGTEST_SMOKE_OK` in logcat (`--smoke-tool name --smoke-args '{...}'` also invokes a tool).

## Desktop and mobile

- **Desktop:** Plugtest is a CLI and a stdio MCP server (`plugtest mcp`) with tools `analyze`, `build`, `verify`, `doctor`, `strategies`, so Claude Desktop or any MCP client can drive it. The remote bridge also runs on the desktop next to the repo.
- **Mobile:** the output is an Android library you drop into any app (`implementation(project(":plugin"))` or the AAR) plus a harness app that works at phone width: pick a tool, edit JSON arguments, invoke, read the result.

## Architecture

```
src/plugtest/
  analyze.py     static analysis: languages, build systems, entry points, deps, ports, permissions, licence
  calibrate.py   strategy scoring, choice and verdict
  report.py      JSON + Markdown reports
  generate.py    Android project generator (one function per strategy) + JS bundler + bridge config
  verify.py      static checks, gradle, adb smoke test
  doctor.py      toolchain report
  source.py      local paths and git URLs (shallow clone into ~/.cache/plugtest)
  mcp_server.py  Plugtest's own stdio MCP server
  templates/
    android/     Gradle files, wrapper, manifests, Kotlin API + one backend per strategy, harness app
    bridge/      plugtest_bridge.py (standalone, stdlib only)
    js/          CommonJS loader for QuickJS
    python/      Chaquopy entry module
    native/      JNI glue, C shim, CMake, Rust JNI shim
```

Plugtest never executes the analysed repo during `analyze`. `build` starts it once to snapshot MCP tools for the remote bridge (`--no-probe` to skip).

## Verified on real builds

On the development machine (JDK 17, Android SDK platform 34, build-tools 34.0.0, NDK 26.3), `./gradlew assembleDebug` produced an AAR and a harness APK for each of these:

| Sample | Strategy |
|---|---|
| Replin's `voice-coach-mcp` example (MCP server) | remote-bridge |
| `examples/echo-mcp` | remote-bridge |
| `tests/fixtures/java_lib` (Java) | jvm-library |
| `tests/fixtures/kotlin_lib` (Kotlin `object`) | jvm-library |
| `tests/fixtures/node_lib` (CommonJS) and `esm_lib` (ESM) | js-quickjs |
| `tests/fixtures/static_pwa` | webview |
| `tests/fixtures/py_lib` | python-chaquopy |
| `tests/fixtures/go_lib` after `native/build-go.sh` | go-gomobile |
| `tests/fixtures/c_cmake` (stub shim) | native-ndk |

No phone or emulator was attached, so the on-device smoke test has not run yet. The Rust path (cargo-ndk) is generated but was not compiled. CI builds three samples on every push.

## Replin

[Replin](https://github.com/spiderth0n/Replin) packages MCP servers as plugins. Plugtest's own MCP server has a ready manifest in `examples/replin/plugtest-manifest.json`:

```bash
replin convert examples/replin/plugtest-manifest.json claude_desktop --out dist
replin convert examples/replin/plugtest-manifest.json generic_mcp --out dist
replin convert examples/replin/plugtest-manifest.json android_shell --out dist
replin convert examples/replin/plugtest-manifest.json ios_shell --out dist
```

Or do a live handshake: `replin inspect "plugtest mcp"`. Plugtest's Android output is independent of Replin: Replin wraps an MCP server in a host shell; Plugtest analyses any repo and generates a native Android library for it.

## Development

```bash
make install && make lint && make test   # offline: one fixture repo per language, a few seconds
make demo                                # analyze + build + static verify of examples/echo-mcp
make android-demo                        # same, plus gradle assembleDebug (needs JDK 17 + SDK)
```

## Licence and EULA

Plugtest's source is MIT (see `LICENSE`). `EULA.md` adds terms for built or packaged distributions. A repo you wrap keeps its own licence; the report flags copyleft or missing licences before you ship them in an APK.

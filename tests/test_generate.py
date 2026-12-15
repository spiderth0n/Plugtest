import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from plugtest.generate import BuildError, build, bundle_js, esm_to_cjs, slugify
from plugtest.verify import verify

FIX = Path(__file__).parent / "fixtures"
NODE = shutil.which("node")


def static_ok(out: Path):
    r = verify(out, gradle=False, device=False)
    failed = [c for c in r.checks if c.status == "fail"]
    assert r.ok, failed
    return r


def no_placeholders(out: Path):
    for f in out.rglob("*"):
        if f.is_file() and f.suffix in (".kts", ".kt", ".xml", ".json", ".py", ".c", ".txt", ".rs", ".toml", ".pro"):
            assert "@@" not in f.read_text(encoding="utf-8"), f


@pytest.mark.parametrize(
    "fixture, strategy, extra",
    [
        ("py_mcp", "remote-bridge", "bridge/plugtest_bridge.py"),
        ("java_lib", "jvm-library", "plugin/src/main/java/com/example/textutil/TextUtil.java"),
        ("kotlin_lib", "jvm-library", "plugin/src/main/java/com/example/units/Units.kt"),
        ("node_lib", "js-quickjs", "plugin/src/main/assets/plugtest/js/bundle.js"),
        ("static_pwa", "webview", "plugin/src/main/assets/plugtest/web/manifest.webmanifest"),
        ("py_lib", "python-chaquopy", "plugin/src/main/python/textkit/__init__.py"),
        ("go_lib", "go-gomobile", "native/build-go.sh"),
        ("rust_lib", "native-ndk", "native/rust-shim/src/lib.rs"),
        ("c_cmake", "native-ndk", "plugin/src/main/cpp/jni_bridge.c"),
    ],
)
def test_build_each_strategy(tmp_path, fixture, strategy, extra):
    out = tmp_path / "out"
    res = build(FIX / fixture, out, probe=False)
    assert res.strategy == strategy
    for rel in (
        "gradlew",
        "gradle/wrapper/gradle-wrapper.jar",
        "settings.gradle.kts",
        "plugin/build.gradle.kts",
        "harness/build.gradle.kts",
        "harness/src/main/java/dev/plugtest/harness/MainActivity.kt",
        "plugin/src/main/java/dev/plugtest/PlugtestPlugin.kt",
        "plugtest-report.md",
        "README.md",
        extra,
    ):
        assert (out / rel).is_file(), rel
    no_placeholders(out)
    assert "/test/" not in " ".join(res.files)
    static_ok(out)


def test_remote_manifest_only_internet(tmp_path):
    res = build(FIX / "py_gpu", tmp_path / "o", probe=False)
    assert res.strategy == "remote-bridge"
    man = (tmp_path / "o/plugin/src/main/AndroidManifest.xml").read_text()
    assert "INTERNET" in man and "RECORD_AUDIO" not in man
    cfg = json.loads((tmp_path / "o/bridge/bridge.json").read_text())
    assert cfg["mode"] == "cli"
    assert "does **not** run the repo on the phone" in (tmp_path / "o/README.md").read_text()


def test_remote_probe_snapshots_tools(tmp_path):
    res = build(FIX / "py_mcp", tmp_path / "o")
    assert res.config["tools_snapshot"] == ["echo", "add"]


def test_force_and_nonempty_out(tmp_path):
    out = tmp_path / "o"
    build(FIX / "java_lib", out, probe=False)
    with pytest.raises(BuildError):
        build(FIX / "java_lib", out, probe=False)
    build(FIX / "java_lib", out, probe=False, force=True)


def test_out_inside_repo_rejected(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIX / "py_lib", repo)
    with pytest.raises(BuildError):
        build(repo, repo / "android", probe=False)


def test_static_check_catches_tampering(tmp_path):
    out = tmp_path / "o"
    build(FIX / "java_lib", out, probe=False)
    api = out / "plugin/src/main/java/dev/plugtest/PlugtestPlugin.kt"
    api.write_text(api.read_text().replace("fun stop()", "fun halt()"))
    man = out / "plugin/src/main/AndroidManifest.xml"
    man.write_text(
        man.read_text().replace("</manifest>", '<uses-permission android:name="android.permission.CAMERA" />\n</manifest>')
    )
    r = verify(out, gradle=False, device=False)
    failed = {c.name for c in r.checks if c.status == "fail"}
    assert {"API surface", "manifest permissions"} <= failed


def test_chaquopy_entry_runs_on_host(tmp_path):
    out = tmp_path / "o"
    build(FIX / "py_lib", out, probe=False)
    code = (
        "import json, plugtest_entry as e; tools = json.loads(e.list_tools_json()); "
        "print(sorted(t['name'] for t in tools)); print(e.call_json('textkit.slugify', json.dumps({'text': 'Hello World'})))"
    )
    p = subprocess.run([sys.executable, "-c", code], cwd=out / "plugin/src/main/python", capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "['textkit.slugify', 'textkit.word_count']" in p.stdout
    assert '{"value": "hello-world"}' in p.stdout


def test_slugify():
    assert slugify("Voice-Coach MCP") == "voice_coach_mcp"
    assert slugify("3d") == "r3d"


def test_esm_to_cjs():
    out = esm_to_cjs("import a, { b as c } from './x.mjs';\nexport function f() {}\nexport const g = 1;\nexport default f;\n")
    assert 'require("./x.mjs")' in out
    assert "exports.f = f;" in out and "exports.g = g;" in out
    assert "exports.default = f;" in out


def run_bundle(bundle: str, name: str, args: dict) -> str:
    js = (
        "const vm=require('vm');const c={};vm.createContext(c);vm.runInContext(require('fs').readFileSync(0,'utf8'),c);"
        f"console.log(JSON.stringify([c.__plugtest.list().map(t=>t.name), c.__plugtest.call({json.dumps(name)}, {json.dumps(json.dumps(args))})]))"
    )
    p = subprocess.run([NODE, "-e", js], input=bundle, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_cjs_bundle_executes():
    out = json.loads(run_bundle(bundle_js(FIX / "node_lib", "index.js"), "slugify", {"text": "Hello, Big World"}))
    assert out == [["slugify", "wordCount"], {"value": "hello-big-world"}]


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_esm_bundle_executes():
    bundle = bundle_js(FIX / "esm_lib", "index.mjs")
    assert json.loads(run_bundle(bundle, "hypot", {"a": 3, "b": 4}))[1] == {"value": 5}
    assert json.loads(run_bundle(bundle, "scale", {"x": 2}))[1] == {"value": 20}
    assert json.loads(run_bundle(bundle, "scale", {"args": [2, 3]}))[1] == {"value": 6}

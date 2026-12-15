from pathlib import Path

import pytest

from plugtest.analyze import analyze, detect_license

FIX = Path(__file__).parent / "fixtures"


def kinds(a):
    return {(e.kind, e.language) for e in a.entry_points}


@pytest.mark.parametrize(
    "name, lang, build, entry",
    [
        ("py_lib", "python", "python:pyproject", ("library", "python")),
        ("py_mcp", "python", None, ("mcp", "python")),
        ("py_gpu", "python", "python:requirements", ("cli", "python")),
        ("node_lib", "javascript", "node:npm", ("library", "javascript")),
        ("esm_lib", "javascript", "node:npm", ("library", "javascript")),
        ("node_server", "javascript", "node:npm", ("http", "node")),
        ("ts_web", "typescript", "typescript:tsc", ("web", "javascript")),
        ("static_pwa", "javascript", None, ("web", "html")),
        ("go_lib", "go", "go:modules", ("library", "go")),
        ("go_cli", "go", "go:modules", ("http", "go")),
        ("rust_lib", "rust", "rust:cargo", ("library", "rust")),
        ("c_cmake", "c", "c/cpp:cmake", ("library", "c")),
        ("java_lib", "java", "jvm:gradle", ("library", "java")),
        ("kotlin_lib", "kotlin", "jvm:gradle", ("library", "kotlin")),
        ("shell_cli", "shell", None, ("cli", "shell")),
    ],
)
def test_languages_build_systems_entry_points(name, lang, build, entry):
    a = analyze(FIX / name)
    assert a.primary_language == lang or lang in a.languages
    if build:
        assert build in a.build_systems
    assert entry in kinds(a), a.entry_points
    assert a.size_bytes > 0 and a.file_count > 0


def test_docker_only_detected():
    a = analyze(FIX / "docker_only")
    assert a.docker_only
    assert "docker" in a.build_systems and "docker:compose" in a.build_systems
    assert 7860 in a.ports
    assert "cuda" in a.gpu
    assert any(d["ecosystem"] == "system" and "ffmpeg" in d["name"] for d in a.native_deps)


def test_gpu_and_native_python_deps():
    a = analyze(FIX / "py_gpu")
    assert "torch" in a.gpu
    names = {d["name"]: d["android"] for d in a.native_deps}
    assert names["pyaudio"] == "unavailable"
    assert names["numpy"] == "chaquopy-wheel"


def test_ports_and_internet_permission():
    a = analyze(FIX / "node_server")
    assert 3000 in a.ports
    assert any(p["permission"] == "android.permission.INTERNET" for p in a.permissions)
    assert "fs" in a.node_builtins
    assert a.dependencies["node"] == ["express"]


def test_go_cli_has_main_and_port():
    a = analyze(FIX / "go_cli")
    assert ("cli", "go") in kinds(a)
    assert 8080 in a.ports
    assert "github.com/gin-gonic/gin" in a.dependencies["go"]


def test_jvm_classes_and_test_sources_skipped():
    a = analyze(FIX / "java_lib")
    assert a.facts["jvm_classes"] == ["com.example.textutil.TextUtil"]
    assert a.dependencies["jvm"] == ["com.google.code.gson:gson"]


def test_rust_sys_crate_and_license():
    a = analyze(FIX / "rust_lib")
    assert any(d["name"] == "openssl-sys" for d in a.native_deps)
    assert a.license == "Apache-2.0"


def test_license_files(tmp_path):
    (tmp_path / "LICENSE").write_text("GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3")
    assert detect_license(tmp_path, []) == ("AGPL-3.0", "LICENSE")
    a = analyze(FIX / "py_lib")
    assert a.license == "MIT"


def test_no_license_note():
    a = analyze(FIX / "shell_cli")
    assert a.license == "none found"
    assert any("No licence" in n for n in a.notes)


def test_skips_vendored_dirs(tmp_path):
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "index.js").write_text("module.exports = 1")
    (tmp_path / "main.py").write_text("print(1)\n")
    a = analyze(tmp_path)
    assert "javascript" not in a.languages
    assert a.languages == {"python": 9}


def test_missing_dir():
    with pytest.raises(FileNotFoundError):
        analyze(FIX / "nope")


def test_mcp_needs_strong_markers(tmp_path):
    (tmp_path / "notes.py").write_text('DOC = "we might add an mcp.server later"\n')
    (tmp_path / "srv.py").write_text(
        "from mcp.server.fastmcp import FastMCP\nmcp = FastMCP('x')\nif __name__ == '__main__':\n    mcp.run()\n"
    )
    a = analyze(tmp_path)
    assert [e.path for e in a.entries("mcp")] == ["srv.py"]
    assert a.entries("mcp")[0].command == ["python3", "srv.py"]

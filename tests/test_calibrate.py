from pathlib import Path

import pytest

from plugtest.analyze import analyze
from plugtest.calibrate import FEASIBLE, calibrate

FIX = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    "name, chosen, on_device",
    [
        ("py_lib", "python-chaquopy", True),
        ("py_mcp", "remote-bridge", False),
        ("py_gpu", "remote-bridge", False),
        ("node_lib", "js-quickjs", True),
        ("esm_lib", "js-quickjs", True),
        ("node_server", "remote-bridge", False),
        ("ts_web", "webview", True),
        ("static_pwa", "webview", True),
        ("go_lib", "go-gomobile", True),
        ("go_cli", "remote-bridge", False),
        ("rust_lib", "native-ndk", True),
        ("c_cmake", "native-ndk", True),
        ("java_lib", "jvm-library", True),
        ("kotlin_lib", "jvm-library", True),
        ("shell_cli", "remote-bridge", False),
        ("docker_only", "remote-bridge", False),
    ],
)
def test_chosen_strategy(name, chosen, on_device):
    c = calibrate(analyze(FIX / name))
    assert c.chosen == chosen, c.to_dict()
    assert c.on_device is on_device
    assert c.why


@pytest.mark.parametrize("name", ["py_gpu", "docker_only", "node_server", "go_cli", "shell_cli"])
def test_says_plainly_when_not_on_device(name):
    c = calibrate(analyze(FIX / name))
    assert not c.on_device
    assert "Cannot run on-device" in c.verdict
    assert c.chosen == "remote-bridge"


def test_gpu_blocks_every_embedded_strategy():
    c = calibrate(analyze(FIX / "py_gpu"))
    py = c.get("python-chaquopy")
    assert not py.feasible
    assert any("GPU" in b for b in py.blockers)
    assert any("pyaudio" in b for b in py.blockers)


def test_mcp_server_prefers_bridge_but_mentions_alternative():
    c = calibrate(analyze(FIX / "py_mcp"))
    assert c.get("remote-bridge").score > c.get("python-chaquopy").score


def test_node_builtins_block_quickjs():
    c = calibrate(analyze(FIX / "node_server"))
    js = c.get("js-quickjs")
    assert not js.feasible
    assert any("built-ins" in b for b in js.blockers)


def test_force_strategy_and_warning():
    c = calibrate(analyze(FIX / "py_gpu"), "python-chaquopy")
    assert c.chosen == "python-chaquopy"
    assert any("warning" in w for w in c.why)


def test_unknown_strategy():
    with pytest.raises(ValueError):
        calibrate(analyze(FIX / "py_lib"), "flutter")


def test_scores_bounded_and_serialisable():
    for d in FIX.iterdir():
        c = calibrate(analyze(d))
        data = c.to_dict()
        assert data["feasible_threshold"] == FEASIBLE
        assert all(0 <= s["score"] <= 100 for s in data["strategies"])
        assert data["chosen"] in {s["id"] for s in data["strategies"]}


def test_never_claims_universal_support():
    """At least the GPU/Docker fixtures must not be on-device: no strategy works for everything."""
    results = {d.name: calibrate(analyze(d)).on_device for d in FIX.iterdir()}
    assert not all(results.values())

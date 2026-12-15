import json
from pathlib import Path

from plugtest.analyze import analyze
from plugtest.calibrate import calibrate
from plugtest.report import build_report, to_json, to_markdown

FIX = Path(__file__).parent / "fixtures"


def test_json_and_markdown():
    a = analyze(FIX / "py_gpu")
    rep = build_report(a, calibrate(a))
    data = json.loads(to_json(rep))
    assert data["calibration"]["chosen"] == "remote-bridge"
    md = to_markdown(rep)
    assert md.startswith("# Plugtest report: py_gpu")
    assert "Cannot run on-device" in md
    assert "BLOCKER" in md
    assert "| Strategy | Score |" in md

"""Render an analysis + calibration as JSON or Markdown."""

from __future__ import annotations

import json
from typing import Any

from . import __version__
from .analyze import Analysis
from .calibrate import Calibration


def build_report(a: Analysis, c: Calibration) -> dict[str, Any]:
    return {"plugtest": __version__, "analysis": a.to_dict(), "calibration": c.to_dict()}


def to_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, sort_keys=False) + "\n"


def _human(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def to_markdown(report: dict[str, Any]) -> str:
    a = report["analysis"]
    c = report["calibration"]
    out: list[str] = []
    out.append(f"# Plugtest report: {a['name']}\n")
    out.append(f"Source: {a['source']}\n")
    out.append(f"**Verdict:** {c['verdict']}\n")
    out.append(f"**Chosen strategy:** {c['chosen']}\n")
    for w in c["why"]:
        out.append(f"- {w}")
    out.append("\n## Decipher\n")
    total = sum(a["languages"].values()) or 1
    langs = ", ".join(f"{k} {v * 100 // total}%" for k, v in sorted(a["languages"].items(), key=lambda kv: -kv[1]))
    out.append(f"- **Languages:** {langs or 'none detected'} (primary: {a['primary_language']})")
    out.append(f"- **Build systems:** {', '.join(a['build_systems']) or 'none'}")
    out.append(f"- **Size:** {_human(a['size_bytes'])} in {a['file_count']} files")
    out.append(f"- **Licence:** {a['license']}" + (f" ({a['license_file']})" if a["license_file"] else ""))
    out.append(f"- **Ports:** {', '.join(map(str, a['ports'])) or 'none found'}")
    if a["gpu"]:
        out.append(f"- **GPU:** {', '.join(a['gpu'])}")
    if a["desktop_only"]:
        out.append(f"- **Desktop-only APIs:** {', '.join(a['desktop_only'])}")
    if a["node_builtins"]:
        out.append(f"- **Node built-ins used:** {', '.join(a['node_builtins'])}")
    out.append("\n### Entry points\n")
    if a["entry_points"]:
        out.append("| Kind | Language | Where | Detail |")
        out.append("|---|---|---|---|")
        for e in a["entry_points"]:
            out.append(f"| {e['kind']} | {e['language']} | {e['path']} | {e['detail']} |")
    else:
        out.append("None found.")
    out.append("\n### Native dependencies\n")
    if a["native_deps"]:
        for d in a["native_deps"]:
            out.append(f"- {d['ecosystem']}: **{d['name']}** ({d['android']}): {d['note']}")
    else:
        out.append("None found.")
    out.append("\n### Android permissions it would need\n")
    if a["permissions"]:
        for p in a["permissions"]:
            out.append(f"- {p['permission']}: {p['why']} (seen in {p['evidence']})")
    else:
        out.append("None beyond the defaults.")
    out.append("\n## Calibrate\n")
    out.append(f"Strategies scoring {c['feasible_threshold']}+ with no blockers are workable.\n")
    out.append("| Strategy | Score | Workable | Generator | Notes |")
    out.append("|---|---|---|---|---|")
    for s in c["strategies"]:
        if not s["applicable"]:
            continue
        notes = "; ".join(["BLOCKER: " + b for b in s["blockers"]] + s["reasons"])
        out.append(f"| {s['id']} | {s['score']} | {'yes' if s['feasible'] else 'no'} | {s['generator']} | {notes} |")
    skipped = [s["id"] for s in c["strategies"] if not s["applicable"]]
    if skipped:
        out.append(f"\nNot applicable: {', '.join(skipped)}.")
    if a["notes"]:
        out.append("\n## Notes\n")
        out += [f"- {n}" for n in a["notes"]]
    out.append(
        "\n_Plugtest scores are heuristics from static analysis. No repo runs on every Android device; check the blockers._\n"
    )
    return "\n".join(out)

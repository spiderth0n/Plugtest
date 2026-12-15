"""plugtest command line."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .analyze import analyze
from .calibrate import STRATEGIES, calibrate
from .doctor import doctor, render
from .generate import BuildError, build
from .report import build_report, to_json, to_markdown
from .source import repo_name, resolve


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="plugtest", description="Decipher any repo and calibrate it into an Android plugin.")
    p.add_argument("--version", action="version", version=f"plugtest {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="detect languages, entry points, deps, ports, permissions, licence; score strategies")
    a.add_argument("target", help="local path or git URL (https://..., git@..., gh:owner/repo)")
    a.add_argument("--report-dir", default="plugtest-reports", help="where to write <name>.json and <name>.md")
    a.add_argument("--json", action="store_true", help="print the JSON report instead of Markdown")
    a.add_argument("--strategy", default="auto", choices=["auto", *STRATEGIES], help="score as if this strategy were forced")
    a.add_argument("--ref", help="git branch/tag to clone")
    a.add_argument("--refresh", action="store_true", help="re-clone a cached git URL")

    b = sub.add_parser("build", help="generate plugin/ (AAR), harness/ (APK), Gradle wrapper, and a bridge if needed")
    b.add_argument("target")
    b.add_argument("--out", required=True)
    b.add_argument("--strategy", default="auto", choices=["auto", *STRATEGIES])
    b.add_argument("--name", help="plugin name (default: repo directory name)")
    b.add_argument("--js-entry", help="JS entry file for js-quickjs (default: package.json main)")
    b.add_argument("--no-probe", action="store_true", help="don't start the repo to snapshot its MCP tools")
    b.add_argument("--force", action="store_true", help="replace a non-empty --out")
    b.add_argument("--ref")
    b.add_argument("--refresh", action="store_true")

    v = sub.add_parser(
        "verify", help="static checks, ./gradlew assembleDebug if the SDK exists, adb smoke test if a device is connected"
    )
    v.add_argument("outdir")
    v.add_argument("--no-gradle", action="store_true")
    v.add_argument("--no-device", action="store_true")
    v.add_argument("--smoke-tool", help="tool to invoke on the device")
    v.add_argument("--smoke-args", default="{}")
    v.add_argument("--json", action="store_true")

    d = sub.add_parser("doctor", help="check the local toolchain")
    d.add_argument("--json", action="store_true")
    sub.add_parser("strategies", help="list the integration strategies")
    sub.add_parser("mcp", help="run Plugtest as a stdio MCP server")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (BuildError, FileNotFoundError, RuntimeError, ValueError) as e:
        print(f"plugtest: error: {e}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace) -> int:
    if args.cmd == "analyze":
        root, src = resolve(args.target, refresh=args.refresh, ref=args.ref)
        a = analyze(root, source=src, name=repo_name(args.target) if src != str(root) else None)
        rep = build_report(a, calibrate(a, None if args.strategy == "auto" else args.strategy))
        outdir = Path(args.report_dir)
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / f"{a.name}.json").write_text(to_json(rep), encoding="utf-8")
        (outdir / f"{a.name}.md").write_text(to_markdown(rep), encoding="utf-8")
        print(to_json(rep) if args.json else to_markdown(rep))
        print(f"reports: {outdir / (a.name + '.json')} and {outdir / (a.name + '.md')}", file=sys.stderr)
        return 0
    if args.cmd == "build":
        root, src = resolve(args.target, refresh=args.refresh, ref=args.ref)
        name = args.name or (repo_name(args.target) if src != str(root) else None)
        res = build(
            root,
            Path(args.out),
            args.strategy,
            source=src,
            name=name,
            js_entry=args.js_entry,
            probe=not args.no_probe,
            force=args.force,
        )
        print(f"strategy: {res.strategy} ({'on-device' if res.on_device else 'remote bridge, NOT on-device'})")
        print(f"wrote {len(res.files)} files to {res.out}")
        for wmsg in res.warnings:
            print(f"warning: {wmsg}")
        print("next:")
        for i, step in enumerate(res.next_steps, 1):
            print(f"  {i}. {step}")
        print(f"  then: plugtest verify {res.out}")
        return 0
    if args.cmd == "verify":
        from .verify import verify

        r = verify(
            Path(args.outdir),
            gradle=not args.no_gradle,
            device=not args.no_device,
            smoke_tool=args.smoke_tool,
            smoke_args=args.smoke_args,
        )
        if args.json:
            print(json.dumps(r.to_dict(), indent=2))
        else:
            print(f"{r.project} [{r.strategy}]")
            for c in r.checks:
                detail = c.detail.replace("\n", "\n      ")
                print(f"  {c.status.upper():4}  {c.name}" + (f": {detail}" if detail else ""))
            print("OK" if r.ok else "FAILED")
        return 0 if r.ok else 1
    if args.cmd == "doctor":
        rows = doctor()
        print(json.dumps(rows, indent=2) if args.json else render(rows))
        return 0
    if args.cmd == "strategies":
        for sid, meta in STRATEGIES.items():
            print(f"{sid:16} {meta['family']:9} {meta['generator']:8} {meta['title']}")
        return 0
    if args.cmd == "mcp":
        from .mcp_server import serve

        serve()
        return 0
    return 1  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())

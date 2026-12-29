"""Assemble the self-contained offline Agent Trace observatory.

Usage (from the agent-trace-lab root, with the project deps installed):
    python -m agent_trace.build_observatory

Reads the artifacts produced by `python -m agent_trace.experiments`
and `python -m agent_trace.falsification`, cross-checks
them via agent_trace.observatory, and embeds the resulting dataset — together
with the Inspectable Systems stylesheet and the rendering script — into a
single self-contained HTML file. The output needs no server and no network;
open it directly in a browser.

The observatory embeds web/app.css unchanged.
The addendum stylesheet only introduces new panel classes.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .observatory import (
    ObservatoryError,
    build_dataset,
    build_html,
)

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
DEFAULT_OUT = WEB / "observatory.standalone.html"
DEFAULT_EXPERIMENTS = HERE.parents[1] / "experiments"

# Placeholders that must all be substituted before the file is shipped.
PLACEHOLDERS = (
    "/*__OBS_BASE_CSS__*/",
    "/*__OBS_EXTRA_CSS__*/",
    "/*__OBS_DATA__*/",
    "/*__OBS_JS__*/",
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="agent_trace.build_observatory")
    parser.add_argument("--experiments", type=Path, default=DEFAULT_EXPERIMENTS,
                        help="directory holding the committed artifacts")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    try:
        dataset = build_dataset(args.experiments)
    except ObservatoryError as error:
        print(f"BLOCKED: {error}", file=sys.stderr)
        print("Generate the artifacts first:", file=sys.stderr)
        print("  python -m agent_trace.experiments --seeds 12,13", file=sys.stderr)
        print("  python -m agent_trace.falsification", file=sys.stderr)
        return 2

    template = (WEB / "observatory.html").read_text(encoding="utf-8")
    base_css = (WEB / "app.css").read_text(encoding="utf-8")
    addendum_css = (WEB / "observatory.css").read_text(encoding="utf-8")
    render_js = (WEB / "observatory.js").read_text(encoding="utf-8")

    html = build_html(dataset, template, base_css, addendum_css, render_js)

    # Refuse to ship a half-substituted document.
    leftover = [p for p in PLACEHOLDERS if p in html]
    if leftover:
        print(f"BLOCKED: unreplaced placeholders: {leftover}", file=sys.stderr)
        return 3

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")

    summary = dataset["summary"]
    print(f"wrote {args.out} ({len(html)} bytes)")
    print(f"runs: {len(dataset['run_order'])} | "
          f"comparisons: {len(dataset['comparisons'])} | "
          f"falsification experiments: {len(dataset['falsification'])} | "
          f"execution_mode: {dataset['execution_mode']}")
    print(f"permission boundary held everywhere: "
          f"{summary['permission_boundary_held_everywhere']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

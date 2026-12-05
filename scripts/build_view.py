"""Bundle recorded examples into an offline HTML file without fetching dependencies."""

import argparse
import json
from pathlib import Path

from agent_trace.view import dataset, standalone

p = argparse.ArgumentParser()
for name in ("report", "recordings", "out"):
    p.add_argument("--" + name, required=True, type=Path)
a = p.parse_args()
a.out.write_text(
    standalone(
        dataset(
            json.loads(a.report.read_bytes()), json.loads(a.recordings.read_bytes())
        )
    ),
    encoding="utf-8",
)

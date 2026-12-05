"""Generate a read-only viewer from previously recorded, verified event chains."""

import json
from importlib.resources import files

from .catalog import cases
from .storage import verify


def dataset(report, traces):
    catalog = cases()
    if set(catalog) != set(traces):
        raise ValueError("Incomplete recording set")
    trials = report["trials"]
    index = {(r["fixture"], r["seed"]): r for r in trials}
    rows = {}
    for key, tr in traces.items():
        h = verify(tr)
        match = index[(key, tr["seed"])]
        if key != tr["fixture"] or h != match["trace_hash"]:
            raise ValueError("Mismatched recording")
        rows[key] = {
            "title": catalog[key].title,
            "task": catalog[key].task,
            "trace": tr,
            "result": match,
        }
    return {
        "runs": rows,
        "metrics": report["metrics"],
        "outcomes": [
            {k: r[k] for k in ("fixture", "seed", "passed", "goal_met")} for r in trials
        ],
    }


def asset(name):
    return files("agent_trace").joinpath("web", name).read_text(encoding="utf-8")


def standalone(data):
    raw = json.dumps(
        data, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).replace("<", "\\u003c")
    return (
        asset("index.html")
        .replace(
            '<link rel="stylesheet" href="/app.css">',
            "<style>" + asset("app.css") + "</style>",
        )
        .replace('<script src="/app.js" defer></script>', "")
        .replace(
            "</body>",
            '<script type="application/json" id="recordings">'
            + raw
            + "</script><script>"
            + asset("app.js")
            + "</script></body>",
        )
    )

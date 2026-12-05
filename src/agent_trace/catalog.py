import json
from importlib.resources import files

from .contracts import Case


def resource_rows(name):
    text = files("agent_trace").joinpath("fixtures", name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def cases() -> dict[str, Case]:
    rows = [Case.model_validate(row) for row in resource_rows("tasks.jsonl")]
    if len({r.id for r in rows}) != len(rows):
        raise ValueError("Duplicate fixture ID")
    return {r.id: r for r in rows}


def experiments() -> dict[str, Case]:
    """Opt-in cases. Keep the golden suite and default viewer unchanged."""
    from .contracts import Budget

    return {
        "geo-" + k: Case(
            id="geo-" + k,
            title=k,
            task="geometry",
            fault="clean",
            budget=Budget(calls=5, retries=0, wall_ms=5000, tool_ms=2000),
        )
        for k in ("valid", "invalid", "revise", "outage", "contradiction")
    }

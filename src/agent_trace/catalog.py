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

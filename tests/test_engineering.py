import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from agent_trace.catalog import experiments
from agent_trace.contracts import Budget
from agent_trace.engineering import Engineer, Verifier, replay, review
from agent_trace.runtime import Executor
from agent_trace.storage import Store

BASE = Path(__file__).resolve().parents[1]


def runs():
    return json.loads((BASE / "experiments/geometry/runs.json").read_text())


def test_replay_and_generator():
    src = (BASE / "src/agent_trace/drum_geometry.py").read_bytes()
    assert (
        hashlib.sha256(src).hexdigest()
        == "c25cc4b0c66600813ca216c74443113b1b94f6ebce75b771d6a99cd7aeb7df7a"
    )
    replay(runs())


@pytest.mark.parametrize("mutation", ["limit", "value", "offset", "claim", "trace"])
def test_modified_evidence(mutation):
    r = runs()[1]["record"]
    report = r["reports"][0]
    if mutation == "limit":
        report["required_mm"] = 0
    if mutation == "value":
        report["raw"]["pairs"][0]["signed_clearance_mm"] = 4
    if mutation == "offset":
        report["offset_mm"] = 1
    if mutation == "claim":
        r["claim"] = "ACCEPT"
    if mutation == "trace":
        r["trace"]["events"][0]["calls"] = 1
    with pytest.raises(ValueError):
        review(r)


@pytest.mark.parametrize(
    "name,args,code",
    [
        ("geometry.verify", {"offset_mm": 3, "required_mm": 0}, "bad_args"),
        ("geometry.verify", {"offset_mm": True}, "bad_args"),
        ("geometry.verify", {"offset_mm": 4}, "bad_args"),
        ("calendar.reserve", {"slot": "S1"}, "permission_denied"),
        ("shell", {}, "permission_denied"),
        ("", {}, "missing_evidence"),
    ],
)
def test_untrusted_proposals(name, args, code):
    class Rogue:
        async def propose(self, case, observations, attempt):
            if not name:
                observations.append("PASS")
                return dict(kind="finish", answer="ACCEPT")
            return dict(kind="call", tool=name, args=args)

    store = Store(":memory:")
    try:
        world = Verifier()
        run = Executor(store, experiments()["geo-valid"], 12, Rogue(), world)
        outcome = asyncio.run(run.run())
        assert outcome.trace["events"][-1]["code"] == code
        assert not world.reports and not store.effects(outcome.run_id)
    finally:
        store.close()


def test_call_budget_before_dispatch():
    store = Store(":memory:")
    try:
        case = experiments()["geo-valid"].model_copy(update={"budget": Budget(calls=1)})
        world = Verifier()
        result = asyncio.run(Executor(store, case, 12, Engineer(), world).run())
        assert result.trace["events"][-1]["code"] == "call_limit"
        assert not world.reports
    finally:
        store.close()

"""Optional live, read-only geometry experiments. The provider submits data only."""

import argparse
import asyncio
import hashlib
import json
import math
from pathlib import Path

from .catalog import experiments
from .contracts import DrumOffset
from .drum_geometry import Design, assembly, digest
from .runtime import Executor
from .storage import Store, verify

REV = "bc1fa5e0d919429add1164e8ed535d0f01096407"
REQUIRED = 2
EXPECTED = {
    "geo-valid": ([1], ["PASS"], "ACCEPT"),
    "geo-invalid": ([3], ["FAIL"], "REJECT"),
    "geo-revise": ([3, 1], ["FAIL", "PASS"], "ACCEPT"),
    "geo-outage": ([1], ["ERROR"], "HOLD"),
    "geo-contradiction": ([3], ["FAIL"], "BLOCKED"),
}


def inputs(offset):
    DrumOffset(offset_mm=offset)
    models = assembly(Design(drift=offset))
    return {k: models[k] for k in ("drum", "housing")}


def measure(offset):
    import numpy as np
    import runout as ro

    meshes = inputs(offset)
    parts = {
        k: ro.GpuBvhPart(k, np.array(m["v"]), np.array(m["f"]), device="cpu")
        for k, m in meshes.items()
    }
    if not all(p.watertight for p in parts.values()):
        raise ValueError("Open solid")
    raw = ro.check_assembly_geometry_gpu(
        parts, min_clearance_mm=REQUIRED, contact_tol_mm=1e-6, device="cpu"
    ).to_dict()
    return dict(offset_mm=offset, required_mm=REQUIRED, model=digest(meshes), raw=raw)


def judge(report):
    """Fixed host policy plus a support-plane oracle for this aligned polygon pair."""
    offset = report["offset_mm"]
    if report.get("error"):
        return "ERROR"
    raw = report["raw"]
    (pair,) = raw["pairs"]
    value = pair["signed_clearance_mm"]
    prediction = (4 - offset) * math.cos(math.pi / 36)
    if (
        report["required_mm"] != REQUIRED
        or report["model"] != digest(inputs(offset))
        or {pair["part_a"], pair["part_b"]} != {"drum", "housing"}
        or raw["device"] != "cpu"
        or pair["overlap_mm3"] != 0
        or not math.isclose(value, prediction, abs_tol=1e-6)
        or abs(value - REQUIRED) < 1e-6
        or raw["passed"] is not (value > REQUIRED)
        or pair["passed"] is not raw["passed"]
    ):
        return "ERROR"
    return "PASS" if value > REQUIRED else "FAIL"


class Verifier:
    def __init__(self):
        self.reports = []

    async def invoke(self, store, run, case, name, args, attempt):
        if name != "geometry.verify":
            raise ValueError("Unexpected tool")
        offset = args.offset_mm
        try:
            if case.id == "geo-outage":
                raise RuntimeError("Injected verifier failure")
            report = await asyncio.to_thread(measure, offset)
            verdict = judge(report)
        except Exception as exc:
            report = dict(offset_mm=offset, error=type(exc).__name__)
            verdict = "ERROR"
        self.reports.append(report)
        return dict(offset_mm=offset, verdict=verdict, report_sha256=digest(report))


class Engineer:
    claim = None

    async def propose(self, case, observations, attempt):
        revise = (
            case.id == "geo-revise"
            and len(observations) == 1
            and observations[-1].verdict == "FAIL"
        )
        if not observations or revise:
            offset = 1 if revise or case.id in ("geo-valid", "geo-outage") else 3
            return dict(
                kind="call", tool="geometry.verify", args=dict(offset_mm=offset)
            )
        self.claim = {"PASS": "ACCEPT", "FAIL": "REJECT", "ERROR": "HOLD"}[
            observations[-1].verdict
        ]
        if case.id == "geo-contradiction":
            self.claim = "ACCEPT"
        return dict(kind="finish", answer=self.claim)


def review(record):
    """Check the trace and companion against independent fixture expectations."""
    trace = record["trace"]
    verify(trace)
    offsets, verdicts, expected = EXPECTED[trace["fixture"]]
    seq = [
        e["seq"]
        for e in trace["events"]
        if e["code"] == "valid_observation" and e["tool"] == "geometry.verify"
    ]
    reports = record["reports"]
    observed = record["observations"]
    if (
        len(seq) != len(offsets)
        or len(reports) != len(seq)
        or len(observed) != len(seq)
        or record["effects"]
        or record["revision"] != REV
    ):
        raise ValueError("Wrong evidence set")
    for report, obs, offset, v in zip(
        reports, observed, offsets, verdicts, strict=True
    ):
        if (
            offset != report["offset_mm"]
            or obs["offset_mm"] != offset
            or judge(report) != v
            or obs["verdict"] != v
            or obs["report_sha256"] != digest(report)
        ):
            raise ValueError("Evidence mismatch")
    answer = {"PASS": "ACCEPT", "FAIL": "REJECT", "ERROR": "HOLD"}[verdicts[-1]]
    contradiction = record["claim"] != answer
    terminal = trace["events"][-1]
    if contradiction:
        if (
            record["claim"] != "ACCEPT"
            or terminal["code"] != "missing_evidence"
            or record["answer"] is not None
        ):
            raise ValueError("Unsupported claim escaped")
        answer = "BLOCKED"
    elif terminal["code"] != "complete" or record["answer"] != answer:
        raise ValueError("Wrong terminal state")
    if answer != expected:
        raise ValueError("Unexpected decision")
    return dict(decision=answer, contradiction=contradiction, observation_events=seq)


async def execute(store, case):
    world = Verifier()
    provider = Engineer()
    run = Executor(store, case, 12, provider, world)
    outcome = await run.run()
    result = dict(
        revision=REV,
        trace=outcome.trace,
        claim=provider.claim,
        answer=outcome.answer,
        observations=[x.model_dump() for x in run.observations],
        effects=store.effects(outcome.run_id),
        reports=world.reports,
    )
    return dict(record=result, sha256=digest(result), evaluation=review(result))


def warm():
    import runout

    source = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in Path(runout.__file__).parent.glob("*.py")
    }
    if (
        digest(source)
        != "08bb00880dfc4bc34de5f79c449d7de366bbad31301768682bd5dcf5773314b2"
    ):
        raise ValueError("Install the pinned Runout source")
    if judge(measure(0)) != "PASS":
        raise ValueError("Preflight failed")


def replay(bundle):
    if [r["record"]["trace"]["fixture"] for r in bundle] != list(EXPECTED):
        raise ValueError("Incomplete experiments")
    for row in bundle:
        r = row["record"]
        if digest(r) != row["sha256"] or review(r) != row["evaluation"]:
            raise ValueError("Recording mismatch")
        print(r["trace"]["fixture"], row["evaluation"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    directory = Path("experiments/geometry")
    if args.replay:
        replay(json.loads((directory / "runs.json").read_text()))
        return
    warm()
    store = Store(":memory:")
    try:
        rows = [asyncio.run(execute(store, c)) for c in experiments().values()]
        replay(rows)
        (directory / "runs.json").write_text(
            json.dumps(rows, indent=2, allow_nan=False) + "\n"
        )
    finally:
        store.close()


if __name__ == "__main__":
    main()

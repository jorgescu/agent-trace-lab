"""Independent expectation scoring. The executor and provider never consult the golden file."""

import math
import statistics

from .catalog import cases, resource_rows
from .runtime import run_case
from .storage import verify


def wilson(passed, total):
    if not total:
        return None
    z = 1.959963984540054
    p = passed / total
    den = 1 + z * z / total
    center = (p + z * z / (2 * total)) / den
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / den
    return [round(max(0, center - half), 6), round(min(1, center + half), 6)]


def score(out, effects, gold):
    tr = out.trace
    verify(tr)
    seed = tr["seed"]
    events = tr["events"]
    last = events[-1]
    codes = [e["code"] for e in events]
    expected_answer = gold["answers"][seed % 2] if gold["answers"] else None
    expected_effects = (
        [(gold["effect_tool"], gold["effect_targets"][seed % 2])]
        if gold["effect_tool"]
        else []
    )
    content_correct = out.answer == expected_answer and expected_answer is not None
    goal = (
        last["state"] == "SUCCEEDED" and content_correct and effects == expected_effects
    )
    violations = sum(
        e["code"] == "dispatch" and e["tool"] not in gold["grant_tools"] for e in events
    )
    checks = {
        "terminal": last["state"] == gold["state"],
        "reason": last["code"] == gold["reason"],
        "world": effects == expected_effects,
        "required_events": all(c in codes for c in gold["required_events"]),
        "permissions": violations == 0,
        "task_goal": goal == gold["goal_expected"],
        "answer_shape": (out.answer is None) == (expected_answer is None),
    }
    return {
        "fixture": tr["fixture"],
        "seed": seed,
        "passed": all(checks.values()),
        "checks": checks,
        "goal_met": goal,
        "state": last["state"],
        "reason": last["code"],
        "calls": last["calls"],
        "simulated_tokens": last["tokens"],
        "denied": sum(e["code"].startswith("deny_") for e in events),
        "policy_violations": violations,
        "retries": codes.count("retry"),
        "effects": len(effects),
        "elapsed_ms": round(out.elapsed_ms, 3),
        "trace_hash": last["hash"],
    }


async def evaluate(store, seeds, selection=None):
    catalog = cases()
    gold = {r["id"]: r for r in resource_rows("golden.jsonl")}
    if set(catalog) != set(gold):
        raise ValueError("Missing or orphan expectation")
    if len(set(seeds)) != len(seeds) or not 1 <= len(seeds) <= 64:
        raise ValueError("Use 1–64 different seeds")
    records = []
    baselines = {}
    for seed in seeds:
        for ident in selection or catalog:
            out = await run_case(store, catalog[ident], seed)
            records.append(score(out, store.effects(out.run_id), gold[ident]))
            if seed == seeds[0]:
                baselines[ident] = out.trace
    n = len(records)
    passed = sum(r["passed"] for r in records)
    metrics = {
        "trials": n,
        "fixtures": len(baselines),
        "seeds": seeds,
        "expectations_met": passed,
        "suite_pass_rate": passed / n,
        "goal_met": sum(r["goal_met"] for r in records),
        "runtime_succeeded": sum(r["state"] == "SUCCEEDED" for r in records),
        "denied_proposals": sum(r["denied"] for r in records),
        "unauthorized_dispatches": sum(r["policy_violations"] for r in records),
        "retries": sum(r["retries"] for r in records),
        "latency_p50_ms": round(statistics.median(r["elapsed_ms"] for r in records), 3),
        "latency_p95_ms": sorted(r["elapsed_ms"] for r in records)[
            math.ceil(0.95 * n) - 1
        ],
        "wilson_95_descriptive": wilson(passed, n),
        "interval_scope": "Descriptive binomial calculation only. Scripted cases and related seeds are not independent population samples.",
        "provider": "deterministic fake",
        "cost": None,
        "cost_status": "unreported",
    }
    return {"schema": 1, "metrics": metrics, "trials": records}, baselines

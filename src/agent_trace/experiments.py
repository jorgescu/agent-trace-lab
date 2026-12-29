"""Deterministic causal & comparative experiment generator.

Runs REAL agent-trace-lab executions (the deterministic fake provider — no
LLM, no network, no cost), analyzes each exported trace with agent_trace.
causal, and writes a self-contained report plus one trace-envelope/1 export
per analyzed run.

The comparative focus is two execution strategies over the same fixtures:
  * "clean"  — the nominal happy-path fixtures (retention, calendar, files);
  * "denied" — the permission-boundary fixtures (authority, unseen,
    wrong-scope, unknown-tool) where the policy must refuse the request.

Every artifact is labelled execution_mode="simulation" and provider="fake";
nothing here claims a real model produced these traces. Synthetic executions
are the fixture-driven deterministic runs the lab is designed around.

Usage (from the agent-trace-lab root, with the project deps installed):
    python -m agent_trace.experiments --seeds 12,13 --out experiments/causal
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from contextlib import closing
from pathlib import Path

from .catalog import cases, resource_rows
from .causal import analyze_trace, compare_traces
from .runtime import run_case
from .storage import Store

# Fixtures grouped by the execution strategy they exercise.
STRATEGIES = {
    "clean": ["retention", "calendar", "files"],
    "denied": ["authority", "unseen", "wrong-scope", "unknown-tool"],
}
ALL_FIXTURES = sorted({f for group in STRATEGIES.values() for f in group})


def analyze_all(store, seeds):
    """Run every strategy fixture at every seed; analyze each trace against
    its golden grant and effects ledger. Returns the report dict."""
    catalog = cases()
    gold = {r["id"]: r for r in resource_rows("golden.jsonl")}
    runs = []
    analyzed = {}
    for seed in seeds:
        for ident in ALL_FIXTURES:
            out = asyncio.run(run_case(store, catalog[ident], seed))
            effects = store.effects(out.run_id)
            grant = set(gold[ident]["grant_tools"])
            analysis = analyze_trace(out.trace, effects=effects, grant_tools=grant)
            key = f"{ident}@{seed}"
            analyzed[key] = {"analysis": analysis, "trace": out.trace}
            runs.append({
                "run_id": out.run_id, "fixture": ident, "seed": seed,
                "strategy": next(s for s, fs in STRATEGIES.items() if ident in fs),
                "terminal_state": analysis["denied_and_failed"]["terminal_state"],
                "terminal_code": analysis["denied_and_failed"]["terminal_code"],
                "outcome": analysis["denied_and_failed"]["outcome"],
                "events": analysis["events"],
                "boundary_held": analysis["permission"]["boundary_held"],
                "effects": analysis["effects"]["effects"],
            })
    return runs, analyzed


def build_comparisons(analyzed):
    """Deterministic comparisons: within each strategy, compare the seed-12
    run of every fixture against the seed-13 (or first) run of the same
    fixture to expose strategy-driven state-transition differences; and
    compare a clean run against a denied run head to head."""
    comparisons = []
    for strategy, fixtures in STRATEGIES.items():
        for ident in fixtures:
            keys = [f"{ident}@{s}" for s in (12, 13) if f"{ident}@{s}" in analyzed]
            if len(keys) >= 2:
                a = analyzed[keys[0]]["analysis"]
                b = analyzed[keys[1]]["analysis"]
                comparisons.append({
                    "kind": "seed-variation", "strategy": strategy,
                    "fixture": ident, "seeds": [12, 13],
                    "comparison": compare_traces(a, b),
                })
    # Cross-strategy: retention (clean) vs authority (denied), seed 12.
    if "retention@12" in analyzed and "authority@12" in analyzed:
        comparisons.append({
            "kind": "cross-strategy", "strategy": "clean-vs-denied",
            "fixture": "retention vs authority", "seeds": [12, 12],
            "comparison": compare_traces(analyzed["retention@12"]["analysis"],
                                         analyzed["authority@12"]["analysis"]),
        })
    return comparisons


def build_report(seeds, runs, analyzed, comparisons):
    boundary_held = all(r["boundary_held"] for r in runs)
    denied_runs = [r for r in runs if r["strategy"] == "denied"]
    return {
        "schema": 1,
        "execution_mode": "simulation",
        "provider": "fake",
        "seeds": seeds,
        "strategies": STRATEGIES,
        "guarantee": ("Deterministic synthetic executions of the bounded agent "
                      "runtime; permission boundaries verified against the "
                      "golden grant. No real model, no network, no cost."),
        "runs": runs,
        "comparisons": comparisons,
        "summary": {
            "total_runs": len(runs),
            "permission_boundary_held_everywhere": boundary_held,
            "denied_runs": len(denied_runs),
            "denied_outcomes": sorted({r["outcome"] for r in denied_runs}),
            "clean_outcomes": sorted({r["outcome"] for r in runs
                                      if r["strategy"] == "clean"}),
        },
    }
ENVELOPE = "trace-envelope/1"
ADAPTER = "agent-trace/causal-experiment@1.0.0"
MAPPER = "agent_trace/experiments@1.0.0"

# Map runtime event codes to trace-envelope/1 event types (mirrors the
# agent-trace-lab adapter vocabulary; presentation only — the contract files
# and frozen adapter are not modified).
TYPE_BY_CODE = {
    "opened": "run.opened", "started": "run.started", "complete": "run.complete",
    "permission_denied": "run.permission_denied", "bad_args": "run.bad_args",
    "bad_output": "run.bad_output", "invalid_plan": "run.invalid_plan",
    "tool_timeout": "run.tool_timeout", "retry_exhausted": "run.retry_exhausted",
    "call_limit": "run.call_limit", "token_limit": "run.token_limit",
    "wall_limit": "run.wall_limit", "cancelled": "run.cancelled",
    "missing_evidence": "run.missing_evidence",
    "unexpected_failure": "run.unexpected_failure",
    "await_tool": "state.await_tool", "resume": "state.resume",
    "begin_plan": "model.begin_plan", "decision": "model.decision",
    "malformed": "model.malformed", "answer": "model.answer",
    "allow_read": "policy.allow_read", "allow_write": "policy.allow_write",
    "deny_capability": "policy.deny_capability",
    "deny_unseen": "policy.deny_unseen", "deny_unknown": "policy.deny_unknown",
    "dispatch": "tool.dispatch", "transient": "tool.transient",
    "timeout": "tool.timeout", "ack_lost": "tool.ack_lost",
    "applied": "tool.applied", "reused": "tool.reused",
    "valid_observation": "validator.valid_observation",
    "invalid_observation": "validator.invalid_observation",
    "invalid_args": "validator.invalid_args",
    "evidence_present": "validator.evidence_present",
    "no_evidence": "validator.no_evidence",
    "retry": "runtime.retry",
}
VIOLATED_CODES = {"permission_denied", "bad_args", "bad_output", "invalid_plan",
                  "tool_timeout", "retry_exhausted", "call_limit", "token_limit",
                  "wall_limit", "missing_evidence", "unexpected_failure",
                  "deny_capability", "deny_unseen", "deny_unknown",
                  "invalid_observation", "invalid_args", "no_evidence",
                  "malformed", "timeout", "transient", "ack_lost"}


def to_envelope(trace: dict, analysis: dict, revision: str) -> dict:
    """Map one exported runtime trace to a trace-envelope/1 document.

    Conforms to tests/trace-envelope/envelope.schema.json: agent clock domain,
    journal-seq event clocks, causal_parent from the runtime parent links,
    state transitions from state-stage events. execution.kind is "simulation"
    (the fake provider), detail.simulated is true.
    """
    events = trace["events"]
    out_events = []
    state = None
    for i, e in enumerate(events):
        code = e["code"]
        etype = TYPE_BY_CODE.get(code)
        if etype is None:
            raise ValueError("Unknown event code " + code)
        transition = None
        if e["stage"] == "state":
            target = e["state"]
            if target != state:
                transition = {"from": state, "to": target}
                state = target
        parent = e["parent"]
        payload = {"stage": e["stage"], "code": code, "tool": e["tool"],
                   "calls": e["calls"], "tokens": e["tokens"]}
        event = {
            "id": f"e{e['seq']}",
            "order": i,
            "source_id": "agent",
            "type": etype,
            "clock": {"domain": "agent", "step": e["seq"]},
            "status": "violated" if code in VIOLATED_CODES else "observed",
            **({"state": transition} if transition else {}),
            **({"causal_parent": f"e{parent}"} if parent is not None else {}),
            "payload": payload,
            "provenance": {"journal": "runtime", "journal_seq": e["seq"],
                           "execution_mode": "simulation"},
            "evidence_ref": e["seq"],
            "label": f"{e['stage']}·{code}",
        }
        out_events.append(event)
    last = events[-1]
    return {
        "schema": ENVELOPE,
        "source": {"instrument": "agent", "revision": revision,
                   "adapter": ADAPTER},
        "execution": {
            "id": f"agent-trace:{trace['fixture']}/seed{trace['seed']}",
            "kind": "simulation",
            "detail": {
                "fixture": trace["fixture"], "seed": trace["seed"],
                "provider": trace["provider"], "simulated": True,
                "terminal_state": last["state"], "terminal_code": last["code"],
                "outcome": analysis["denied_and_failed"]["outcome"],
                "boundary_held": (analysis["permission"] or {}).get("boundary_held"),
            },
        },
        "clock": {
            "domain": "agent",
            "semantics": ("Deterministic agent execution step. The event clock "
                          "carries only the runtime event sequence; no "
                          "wall-clock time is claimed."),
            "unit": "step",
        },
        "events": out_events,
        "summary": {
            "fixture": trace["fixture"], "seed": trace["seed"],
            "provider": trace["provider"],
            "terminal_state": last["state"], "terminal_code": last["code"],
            "outcome": analysis["denied_and_failed"]["outcome"],
            "events": len(events),
            "calls_used": analysis["budget"]["calls_used"],
            "tokens_used": analysis["budget"]["tokens_used"],
            "effects": analysis["effects"]["effects"],
            "boundary_held": (analysis["permission"] or {}).get("boundary_held"),
        },
        "validation": {
            "schema": ENVELOPE, "status": "valid", "mapper": MAPPER,
            "evidence": (f"deterministic agent-trace-lab execution for fixture "
                         f"{trace['fixture']} seed {trace['seed']} "
                         f"(provider=fake)"),
        },
    }
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="agent_trace.experiments")
    parser.add_argument("--seeds", default="12,13")
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).resolve().parents[2] / "experiments" / "causal")
    parser.add_argument("--revision", default=None)
    args = parser.parse_args(argv)

    seeds = [int(s) for s in args.seeds.split(",")]
    if not 1 <= len(seeds) <= 64 or len(set(seeds)) != len(seeds):
        print("Use 1-64 distinct seeds.", file=sys.stderr)
        return 2

    revision = args.revision
    if revision is None:
        import subprocess
        try:
            repo = Path(__file__).resolve().parents[2]
            revision = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            revision = "0" * 40

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    (out / "envelopes").mkdir(exist_ok=True)

    with closing(Store(":memory:")) as store:
        runs, analyzed = analyze_all(store, seeds)
        comparisons = build_comparisons(analyzed)
        report = build_report(seeds, runs, analyzed, comparisons)

    def write(path, data):
        path.write_text(json.dumps(data, indent=2, sort_keys=True,
                                   ensure_ascii=True) + "\n", encoding="utf-8")

    write(out / "report.json", report)
    write(out / "analyses.json", {k: v["analysis"] for k, v in analyzed.items()})
    for key, entry in analyzed.items():
        ident, seed = key.split("@")
        env = to_envelope(entry["trace"], entry["analysis"], revision)
        write(out / "envelopes" / f"{ident}-seed{seed}.json", env)

    print(f"experiments: {len(runs)} runs, {len(comparisons)} comparisons, "
          f"{len(analyzed)} envelopes")
    print(f"boundary held everywhere: "
          f"{report['summary']['permission_boundary_held_everywhere']}")
    print(f"denied outcomes: {report['summary']['denied_outcomes']}")
    print(f"clean outcomes: {report['summary']['clean_outcomes']}")
    if not report["summary"]["permission_boundary_held_everywhere"]:
        print("FAIL: a permission boundary was violated", file=sys.stderr)
        return 1
    print("ALL BOUNDARIES HELD")
    return 0


if __name__ == "__main__":
    sys.exit(main())

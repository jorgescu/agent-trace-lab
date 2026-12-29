import asyncio
import json
from contextlib import closing

import pytest

from agent_trace.causal import (
    analyze_trace,
    causal_graph,
    compare_traces,
    tool_call_ancestry,
)
from agent_trace.catalog import cases, resource_rows
from agent_trace.experiments import STRATEGIES, analyze_all, build_comparisons, build_report, to_envelope
from agent_trace.runtime import run_case
from agent_trace.storage import Store

CASES = cases()
GOLD = {r["id"]: r for r in resource_rows("golden.jsonl")}


def _run(fixture, seed=12):
    with closing(Store(":memory:")) as store:
        out = asyncio.run(run_case(store, CASES[fixture], seed))
        return out, store.effects(out.run_id)


def test_causal_graph_is_a_dag_over_real_trace():
    out, _ = _run("retention")
    graph = causal_graph(out.trace["events"])
    assert graph["faults"] == []
    assert graph["roots"], "a trace must have a root"
    # Every parent referenced by an edge exists and is strictly earlier.
    index = {e["seq"] for e in out.trace["events"]}
    for parent, children in graph["edges"].items():
        assert int(parent) in index
        for child in children:
            assert child > int(parent)


def test_tool_call_ancestry_links_proposal_grant_dispatch_observation():
    out, _ = _run("retention")
    calls = tool_call_ancestry(out.trace["events"])
    assert len(calls) == 1
    call = calls[0]
    assert call["tool"] == "corpus.read"
    assert call["granted"] is True
    assert call["grant_code"] == "allow_read"
    # The full chain proposal -> grant -> dispatch -> observation is present.
    assert call["proposal_seq"] is not None
    assert call["grant_seq"] is not None
    assert call["observation_seq"] is not None
    assert call["ancestry"] == [call["proposal_seq"], call["grant_seq"],
                                call["dispatch_seq"]]


def test_permission_boundary_holds_for_clean_and_denied():
    # A clean run dispatches only granted tools.
    out, _ = _run("retention")
    analysis = analyze_trace(out.trace, effects=[],
                             grant_tools=set(GOLD["retention"]["grant_tools"]))
    assert analysis["permission"]["boundary_held"] is True
    assert analysis["permission"]["unauthorized_dispatches"] == 0
    # A denied run records the denial and dispatches nothing unauthorised.
    out, _ = _run("authority")
    analysis = analyze_trace(out.trace, effects=[],
                             grant_tools=set(GOLD["authority"]["grant_tools"]))
    assert analysis["denied_and_failed"]["outcome"] == "denied"
    assert analysis["denied_and_failed"]["terminal_code"] == "permission_denied"
    assert analysis["permission"]["boundary_held"] is True


def test_analyze_trace_reports_budget_and_effects():
    out, effects = _run("calendar")
    analysis = analyze_trace(out.trace, effects=effects,
                             grant_tools=set(GOLD["calendar"]["grant_tools"]))
    assert analysis["budget"]["calls_used"] <= analysis["budget"]["calls_budget"]
    assert analysis["budget"]["tokens_used"] <= analysis["budget"]["tokens_budget"]
    assert analysis["effects"]["deduplicated"] is True


def test_comparisons_are_deterministic_and_meaningful():
    with closing(Store(":memory:")) as store:
        runs, analyzed = analyze_all(store, [12, 13])
        comparisons = build_comparisons(analyzed)
        report = build_report([12, 13], runs, analyzed, comparisons)
    assert report["summary"]["permission_boundary_held_everywhere"] is True
    assert report["summary"]["clean_outcomes"] == ["succeeded"]
    assert report["summary"]["denied_outcomes"] == ["denied"]
    # The cross-strategy comparison must distinguish succeeded from denied.
    cross = next(c for c in comparisons if c["kind"] == "cross-strategy")
    assert cross["comparison"]["outcome"] == ["succeeded", "denied"]
    assert cross["comparison"]["transition_code_sequence_equal"] is False
    # Determinism: the causal analyses, comparisons and summary are pure
    # functions of (fixture, seed). run_id is a fresh UUID per execution and
    # is excluded from the determinism check.
    with closing(Store(":memory:")) as store:
        runs2, analyzed2 = analyze_all(store, [12, 13])
        comparisons2 = build_comparisons(analyzed2)
        report2 = build_report([12, 13], runs2, analyzed2, comparisons2)
    deterministic = lambda r: {k: r[k] for k in ("seeds", "strategies", "comparisons", "summary")}  # noqa: E731
    assert json.dumps(deterministic(report), sort_keys=True) == \
        json.dumps(deterministic(report2), sort_keys=True)
    assert json.dumps({k: v["analysis"] for k, v in analyzed.items()}, sort_keys=True) == \
        json.dumps({k: v["analysis"] for k, v in analyzed2.items()}, sort_keys=True)


def test_envelope_is_valid_trace_envelope_v1():
    out, effects = _run("retention")
    analysis = analyze_trace(out.trace, effects=effects,
                             grant_tools=set(GOLD["retention"]["grant_tools"]))
    env = to_envelope(out.trace, analysis, "0" * 40)
    assert env["schema"] == "trace-envelope/1"
    assert env["source"]["instrument"] == "agent"
    assert env["execution"]["kind"] == "simulation"
    assert env["execution"]["detail"]["simulated"] is True
    assert env["clock"]["domain"] == "agent"
    assert len(env["events"]) == len(out.trace["events"])
    for event in env["events"]:
        assert "sequence" not in event["clock"]  # agent clock uses "step"
        assert "step" in event["clock"]

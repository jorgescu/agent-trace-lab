"""Causal dependency and comparative analysis over agent-trace-lab traces.

A trace produced by the runtime is an append-only, hash-chained event log in
which every event may carry a `parent` seq — the event it causally depends
on (runtime.py `event(..., parent=...)`). This module turns that structure
into the following analyses without re-running the executor:

* causal dependency graph (parent edges + depth),
* tool-call ancestry (proposal -> grant -> dispatch -> observation),
* policy decisions and permission boundaries (allow_*/deny_*),
* tool-budget consumption (calls / simulated tokens vs the case budget),
* effects-ledger inspection (deduplicated synthetic effects),
* execution comparisons and state-transition differences,
* explicit denied and failed operations.

Every function is a pure transformation of an exported trace dict
(`storage.export` / `cli run --export`). Traces are content-free and
deterministic for a given (fixture, seed); this module adds no model calls
and no network. The analyzer is honest about what a trace does and does not
prove: it reports the recorded causal facts, it does not re-derive intent.
"""

from __future__ import annotations

from collections import defaultdict

# Event codes that terminate a run, mapped to their outcome family.
TERMINAL_CODES = {
    "complete": "succeeded",
    "permission_denied": "denied",
    "bad_args": "failed",
    "bad_output": "failed",
    "invalid_plan": "failed",
    "tool_timeout": "failed",
    "retry_exhausted": "failed",
    "call_limit": "budget",
    "token_limit": "budget",
    "wall_limit": "budget",
    "cancelled": "cancelled",
    "missing_evidence": "failed",
    "unexpected_failure": "failed",
}

# Policy decision codes (storage.CODES["policy"]).
ALLOW_CODES = {"allow_read", "allow_write"}
DENY_CODES = {"deny_capability", "deny_unseen", "deny_unknown"}

# Stages that consume tool budget vs model budget (runtime.charge).
MODEL_STAGE = "model"


def _by_seq(events: list[dict]) -> dict[int, dict]:
    return {e["seq"]: e for e in events}


def causal_graph(events: list[dict]) -> dict:
    """Build the causal dependency graph from parent links.

    Returns nodes (seq -> event summary), edges (parent -> [children]),
    roots (events with no parent), depth (longest path from a root) and the
    ancestry chain for every node. Detects the two structural faults the
    runtime must never produce: a parent that is not strictly earlier, and a
    cycle.
    """
    index = _by_seq(events)
    children: dict[int, list[int]] = defaultdict(list)
    roots: list[int] = []
    faults: list[str] = []
    for e in events:
        seq, parent = e["seq"], e["parent"]
        if parent is None:
            roots.append(seq)
            continue
        if not (isinstance(parent, int) and 1 <= parent < seq):
            faults.append(f"seq {seq}: parent {parent} is not strictly earlier")
            continue
        children[parent].append(seq)
    if not roots:
        faults.append("no root event (every event has a parent)")

    # Depth = longest path from any root; also detects cycles via recursion.
    depth: dict[int, int] = {}
    visiting: set[int] = set()

    def resolve(seq: int) -> int:
        if seq in depth:
            return depth[seq]
        if seq in visiting:
            faults.append(f"cycle detected at seq {seq}")
            return 0
        visiting.add(seq)
        parent = index[seq]["parent"]
        depth[seq] = 0 if parent is None else resolve(parent) + 1
        visiting.discard(seq)
        return depth[seq]

    for e in events:
        resolve(e["seq"])

    nodes = {
        str(e["seq"]): {
            "stage": e["stage"], "code": e["code"], "tool": e["tool"],
            "state": e["state"], "depth": depth.get(e["seq"], 0),
            "parent": e["parent"],
        }
        for e in events
    }
    return {
        "nodes": nodes,
        "edges": {str(k): sorted(v) for k, v in sorted(children.items())},
        "roots": sorted(roots),
        "faults": faults,
    }


def ancestry(events: list[dict], seq: int) -> list[int]:
    """The causal ancestry chain from a root down to (and including) seq."""
    index = _by_seq(events)
    chain: list[int] = []
    cur = seq
    seen: set[int] = set()
    while cur is not None and cur not in seen:
        chain.append(cur)
        seen.add(cur)
        cur = index[cur]["parent"]
    return list(reversed(chain))
def tool_call_ancestry(events: list[dict]) -> list[dict]:
    """Reconstruct each tool call's causal chain: the model proposal that
    requested it, the policy grant, the dispatch, and the observation that
    validated it. A write whose dispatch has no preceding allow_* grant in
    its ancestry is a permission-boundary violation."""
    index = _by_seq(events)
    # Children map: the runtime links an observation/retry/resume BACK to its
    # dispatch or grant (parent = the causing event), so the observation that
    # validates a dispatch is a DESCENDANT of that dispatch, not an ancestor.
    children: dict[int, list[int]] = defaultdict(list)
    for e in events:
        if e["parent"] is not None:
            children[e["parent"]].append(e["seq"])
    calls: list[dict] = []
    for e in events:
        if e["stage"] != "tool" or e["code"] != "dispatch":
            continue
        chain = ancestry(events, e["seq"])
        chain_events = [index[s] for s in chain]
        proposal = next((c for c in chain_events if c["stage"] == "model"
                         and c["code"] == "decision"), None)
        grant = next((c for c in chain_events if c["stage"] == "policy"
                      and c["code"] in ALLOW_CODES), None)
        deny = next((c for c in chain_events if c["stage"] == "policy"
                     and c["code"] in DENY_CODES), None)
        # The validating observation is a direct child of this dispatch (the
        # runtime records valid_observation with parent = the dispatch seq).
        observation = next((index[s] for s in children.get(e["seq"], [])
                            if index[s]["stage"] == "validator"
                            and index[s]["code"] == "valid_observation"), None)
        calls.append({
            "dispatch_seq": e["seq"],
            "tool": e["tool"],
            "proposal_seq": proposal["seq"] if proposal else None,
            "grant_seq": grant["seq"] if grant else None,
            "grant_code": grant["code"] if grant else None,
            "deny_seq": deny["seq"] if deny else None,
            "observation_seq": observation["seq"] if observation else None,
            "ancestry": chain,
            "granted": grant is not None,
        })
    return calls


def policy_decisions(events: list[dict]) -> dict:
    """Every policy decision with its outcome and the tool it guarded."""
    decisions = []
    for e in events:
        if e["stage"] != "policy":
            continue
        decisions.append({
            "seq": e["seq"],
            "code": e["code"],
            "tool": e["tool"],
            "outcome": "allow" if e["code"] in ALLOW_CODES else "deny",
            "parent": e["parent"],
        })
    allowed = [d for d in decisions if d["outcome"] == "allow"]
    denied = [d for d in decisions if d["outcome"] == "deny"]
    return {
        "decisions": decisions,
        "allowed": len(allowed),
        "denied": len(denied),
        "deny_reasons": sorted({d["code"] for d in denied}),
    }


def permission_boundary(events: list[dict], grant_tools: set[str]) -> dict:
    """Check the permission boundary: no dispatched tool may fall outside the
    case's golden grant, and every dispatch must be preceded (in its causal
    ancestry) by a matching allow decision."""
    calls = tool_call_ancestry(events)
    unauthorized = [c for c in calls if c["tool"] not in grant_tools]
    ungranted = [c for c in calls if not c["granted"] and c["deny_seq"] is None]
    denied_tools = sorted({d["tool"] for d in policy_decisions(events)["decisions"]
                           if d["outcome"] == "deny" and d["tool"]})
    return {
        "dispatches": len(calls),
        "unauthorized_dispatches": len(unauthorized),
        "unauthorized_tools": sorted({c["tool"] for c in unauthorized}),
        "dispatches_without_grant": len(ungranted),
        "denied_tools": denied_tools,
        "boundary_held": not unauthorized and not ungranted,
    }


def budget_consumption(trace: dict) -> dict:
    """Tool-budget and token consumption against the case budget, read from
    the final event's cumulative counters (runtime.charge accounting)."""
    events = trace["events"]
    budget = trace["budget"]
    last = events[-1]
    model_events = [e for e in events if e["stage"] == MODEL_STAGE]
    tool_dispatches = [e for e in events if e["stage"] == "tool"
                       and e["code"] == "dispatch"]
    retries = [e for e in events if e["stage"] == "runtime" and e["code"] == "retry"]
    return {
        "calls_used": last["calls"], "calls_budget": budget["calls"],
        "calls_remaining": budget["calls"] - last["calls"],
        "tokens_used": last["tokens"], "tokens_budget": budget["tokens"],
        "tokens_remaining": budget["tokens"] - last["tokens"],
        "model_proposals": len(model_events),
        "tool_dispatches": len(tool_dispatches),
        "retries": len(retries),
        "retries_budget": budget["retries"],
        "exhausted": last["code"] in {"call_limit", "token_limit", "wall_limit"},
        "exhaustion_code": last["code"] if last["code"] in
        {"call_limit", "token_limit", "wall_limit"} else None,
    }
def effects_ledger(effects) -> dict:
    """Inspect the transactional effects ledger (storage.effects). Effects
    are deduplicated by (tool, target); a repeated write returns the existing
    receipt rather than creating a second effect."""
    rows = [(tool, target) for tool, target in effects]
    by_tool: dict[str, list[str]] = defaultdict(list)
    for tool, target in rows:
        by_tool[tool].append(target)
    distinct = {(t, g) for t, g in rows}
    return {
        "effects": len(rows),
        "by_tool": {t: sorted(v) for t, v in sorted(by_tool.items())},
        "distinct": len(distinct),
        "deduplicated": len(rows) == len(distinct),
    }


def state_transitions(events: list[dict]) -> list[dict]:
    """The run's state-transition sequence with the reason code that caused
    each move (state-stage events only)."""
    return [
        {"seq": e["seq"], "code": e["code"], "state": e["state"],
         "parent": e["parent"]}
        for e in events if e["stage"] == "state"
    ]


def denied_and_failed(events: list[dict]) -> dict:
    """Explicit denied operations and failed/terminal outcomes — the evidence
    a falsification report needs, read straight from the trace."""
    denied = [
        {"seq": e["seq"], "code": e["code"], "tool": e["tool"]}
        for e in events if e["stage"] == "policy" and e["code"] in DENY_CODES
    ]
    failed_validations = [
        {"seq": e["seq"], "code": e["code"], "tool": e["tool"]}
        for e in events if e["stage"] == "validator"
        and e["code"] in {"invalid_observation", "invalid_args", "no_evidence"}
    ]
    last = events[-1]
    return {
        "denied": denied,
        "failed_validations": failed_validations,
        "terminal_state": last["state"],
        "terminal_code": last["code"],
        "outcome": TERMINAL_CODES.get(last["code"], "unknown"),
    }


def analyze_trace(trace: dict, effects=None, grant_tools=None) -> dict:
    """Full causal/comparative analysis of one exported trace."""
    events = trace["events"]
    graph = causal_graph(events)
    return {
        "fixture": trace["fixture"],
        "seed": trace["seed"],
        "provider": trace["provider"],
        "events": len(events),
        "causal_graph": {
            "roots": graph["roots"],
            "edges": graph["edges"],
            "faults": graph["faults"],
            "max_depth": max((n["depth"] for n in graph["nodes"].values()),
                             default=0),
        },
        "tool_calls": tool_call_ancestry(events),
        "policy": policy_decisions(events),
        "permission": permission_boundary(events, grant_tools)
        if grant_tools is not None else None,
        "budget": budget_consumption(trace),
        "effects": effects_ledger(effects or []),
        "state_transitions": state_transitions(events),
        "denied_and_failed": denied_and_failed(events),
    }


def compare_traces(a: dict, b: dict) -> dict:
    """Deterministic side-by-side comparison of two analyzed traces:
    outcome, state-transition differences, budget and effect differences."""
    ta, tb = a["state_transitions"], b["state_transitions"]
    codes_a = [t["code"] for t in ta]
    codes_b = [t["code"] for t in tb]
    ba, bb = a["budget"], b["budget"]
    return {
        "fixture": [a["fixture"], b["fixture"]],
        "seed": [a["seed"], b["seed"]],
        "outcome": [a["denied_and_failed"]["outcome"],
                    b["denied_and_failed"]["outcome"]],
        "terminal_state": [a["denied_and_failed"]["terminal_state"],
                           b["denied_and_failed"]["terminal_state"]],
        "terminal_code": [a["denied_and_failed"]["terminal_code"],
                          b["denied_and_failed"]["terminal_code"]],
        "events": [a["events"], b["events"]],
        "transition_code_sequence_equal": codes_a == codes_b,
        "transition_code_sequence": [codes_a, codes_b],
        "calls_used": [ba["calls_used"], bb["calls_used"]],
        "tokens_used": [ba["tokens_used"], bb["tokens_used"]],
        "effects": [a["effects"]["effects"], b["effects"]["effects"]],
        "denied": [len(a["denied_and_failed"]["denied"]),
                   len(b["denied_and_failed"]["denied"])],
        "policy_violations": [
            a["permission"]["unauthorized_dispatches"] if a["permission"] else None,
            b["permission"]["unauthorized_dispatches"] if b["permission"] else None,
        ],
    }

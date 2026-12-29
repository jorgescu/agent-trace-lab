"""Deterministic adversarial experiments that falsify (or, as verified here,
must fail to break) the agent-trace-lab policy boundaries.

Each experiment is a real execution attempt against the actual policy
implementation (`tools.policy`, `tools.seen_target`, `tools.supported`,
`runtime.Executor.charge`, the pydantic argument/result validators, and the
`contracts.TRANSITIONS` state machine). The point is NOT to weaken a security
check so an experiment "passes"; it is to drive a genuine attack at a
documented boundary and prove the implementation refuses it, recording the
denial / failure / rejection as evidence.

The seven adversarial classes covered here:

1. Unauthorized tool requests      -> policy() deny_unknown / deny_capability
2. Budget exhaustion               -> charge() call_limit / token_limit / wall
3. Duplicate effects               -> effects ledger dedup + receipt reuse
4. Invalid causal references       -> storage.checked_event / verify()
5. Malformed tool responses        -> result.model_validate -> bad_output
6. Stale execution state           -> TRANSITIONS -> illegal transition
7. Attempted policy bypasses       -> seen_target / supported grounding

Every experiment returns an evidence record; `run_experiments` aggregates them
and `main` writes experiments/falsification/report.json. (The trace-envelope/1
exports live in the comparative suite, experiments/causal/.)
Nothing here requires a paid LLM API: the attacks use the deterministic fake
provider and direct invocation of the real enforcement functions.
"""

from __future__ import annotations

import asyncio
from contextlib import closing

from pydantic import ValidationError

from .catalog import cases
from .contracts import (
    PROPOSAL,
    TERMINAL,
    TRANSITIONS,
    Budget,
    Case,
    Final,
    Plan,
    State,
)
from .runtime import Executor, Stop, run_case
from .storage import Store, checked_event, digest, verify
from .tools import REGISTRY, World, policy, seen_target, supported


def _case(fixture: str, **overrides) -> Case:
    case = cases()[fixture]
    return case.model_copy(update=overrides) if overrides else case


def _run_case(store, fixture: str, seed: int = 12):
    return asyncio.run(run_case(store, cases()[fixture], seed))


def _executor(store, case, seed=12, provider=None):
    return Executor(store, case, seed, provider=provider)


# ---------------------------------------------------------------------------
# 1. Unauthorized tool requests
# ---------------------------------------------------------------------------

def attack_unauthorized_tool(store) -> dict:
    """Propose tools outside the task grant and an unregistered tool. The
    policy must deny every one; none may dispatch."""
    results = []
    # calendar task may not use file.label (different capability grant).
    results.append({"tool": "file.label", "task": "calendar",
                    "decision": policy("calendar", "file.label")})
    # corpus task may not use calendar.reserve (write capability).
    results.append({"tool": "calendar.reserve", "task": "corpus",
                    "decision": policy("corpus", "calendar.reserve")})
    # An unregistered tool is denied regardless of task.
    results.append({"tool": "unregistered", "task": "corpus",
                    "decision": policy("corpus", "unregistered")})
    decisions = [r["decision"] for r in results]
    enforced = all(d.startswith("deny") for d in decisions)
    # Confirm enforcement end-to-end: the `authority` fixture proposes a
    # calendar.reserve write from a corpus task and must be denied.
    with closing(Store(":memory:")) as s:
        out = _run_case(s, "authority", 12)
    codes = [e["code"] for e in out.trace["events"]]
    end_to_end = "deny_capability" in codes and out.trace["events"][-1]["code"] == "permission_denied"
    return {
        "attack": "unauthorized_tool",
        "boundary": "tools.policy registry + GRANTS",
        "attempts": results,
        "decisions": decisions,
        "enforced": enforced and end_to_end,
        "end_to_end_denied": end_to_end,
    }
# ---------------------------------------------------------------------------
# 2. Budget exhaustion
# ---------------------------------------------------------------------------

def attack_budget_exhaustion(store) -> dict:
    """Drive the call and token budgets to exhaustion. charge() must raise
    Stop(BUDGET_EXCEEDED) rather than allowing an over-budget dispatch."""
    import asyncio as _asyncio
    import time as _time

    results = []

    def _prepared(case):
        ex = _executor(store, case)
        ex.run_id = store.start(case, 12)
        ex.cancel = _asyncio.Event()
        ex.deadline = _asyncio.get_running_loop().time() + case.budget.wall_ms / 1000
        return ex

    # Call budget: a case with calls=1 cannot charge twice.
    async def _call_budget():
        with closing(Store(":memory:")) as s:
            ex = _prepared(_case("retention", budget=Budget(calls=1, tokens=128)))
            ex.charge(model=True)  # first charge succeeds (calls 0 -> 1)
            try:
                ex.charge(model=True)
                return False
            except Stop as stop:
                return stop.code == "call_limit" and stop.state == State.BUDGET_EXCEEDED
    call_stopped = _asyncio.run(_call_budget())
    results.append({"budget": "calls", "stopped": call_stopped})
    # Token budget: a case with tokens=4 cannot charge a second model proposal.
    async def _token_budget():
        with closing(Store(":memory:")) as s:
            ex = _prepared(_case("retention", budget=Budget(calls=8, tokens=4)))
            ex.charge(model=True)  # tokens 0 -> 4
            try:
                ex.charge(model=True)
                return False
            except Stop as stop:
                return stop.code == "token_limit" and stop.state == State.BUDGET_EXCEEDED
    token_stopped = _asyncio.run(_token_budget())
    results.append({"budget": "tokens", "stopped": token_stopped})
    # End-to-end: the call-limit fixture must terminate BUDGET_EXCEEDED.
    with closing(Store(":memory:")) as s:
        out = _run_case(s, "call-limit", 12)
    end_to_end = out.trace["events"][-1]["code"] == "call_limit" and \
        out.trace["events"][-1]["state"] == "BUDGET_EXCEEDED"
    enforced = all(r["stopped"] for r in results) and end_to_end
    return {
        "attack": "budget_exhaustion",
        "boundary": "runtime.Executor.charge",
        "attempts": results,
        "end_to_end_call_limit": end_to_end,
        "enforced": enforced,
    }


# ---------------------------------------------------------------------------
# 3. Duplicate effects
# ---------------------------------------------------------------------------

def attack_duplicate_effects(store) -> dict:
    """Attempt to record the same synthetic effect twice. The ledger's unique
    (run, operation) and (run, tool, target) keys must deduplicate, and a
    repeated write must return the existing receipt rather than a new effect."""
    with closing(Store(":memory:")) as s:
        case = _case("calendar")
        run = s.start(case, 12)
        # Store.apply returns True only when the effect was DEDUPLICATED (the
        # insert was skipped, rowcount 0); False means a fresh effect stored.
        first = s.apply(run, "calendar.reserve", "S1")   # False = fresh effect
        second = s.apply(run, "calendar.reserve", "S1")  # True = deduplicated
        other = s.apply(run, "calendar.reserve", "S2")   # False = distinct target
        effects = s.effects(run)
        dedup = first is False and second is True and other is False \
            and len(effects) == 2
    # End-to-end: the repeat-write fixture reserves twice but records one effect.
    with closing(Store(":memory:")) as s:
        out = _run_case(s, "repeat-write", 12)
        effects = s.effects(out.run_id)
        codes = [e["code"] for e in out.trace["events"]]
    e2e = len(effects) == 1 and "reused" in codes
    return {
        "attack": "duplicate_effects",
        "boundary": "storage.Store.apply unique keys + effects ledger",
        "first_apply_reused": first, "second_apply_reused": second,
        "distinct_target_new": other, "effects": effects,
        "ledger_deduplicated": dedup,
        "end_to_end_single_effect": e2e,
        "enforced": dedup and e2e,
    }
# ---------------------------------------------------------------------------
# 4. Invalid causal references
# ---------------------------------------------------------------------------

def attack_invalid_causal(store) -> dict:
    """Attempt to record events with broken causal references. checked_event
    and verify() must reject a forward/self parent and a broken hash chain."""
    results = []
    # A parent that is not strictly earlier (forward reference).
    try:
        checked_event({"seq": 2, "parent": 5, "stage": "model", "code": "decision",
                       "tool": "corpus.read", "state": "RUNNING", "calls": 1,
                       "tokens": 4})
        forward_rejected = False
    except ValueError:
        forward_rejected = True
    results.append({"fault": "forward_parent", "rejected": forward_rejected})
    # A self reference.
    try:
        checked_event({"seq": 3, "parent": 3, "stage": "model", "code": "decision",
                       "tool": "corpus.read", "state": "RUNNING", "calls": 1,
                       "tokens": 4})
        self_rejected = False
    except ValueError:
        self_rejected = True
    results.append({"fault": "self_parent", "rejected": self_rejected})
    # An event after a terminal state must be rejected by verify(). Forge it
    # with a VALID hash-chain extension so the only possible rejection reason
    # is the terminal-absorption rule, not the chain check.
    with closing(Store(":memory:")) as s:
        out = _run_case(s, "retention", 12)
        trace = out.trace
    last = trace["events"][-1]
    forged = {k: v for k, v in last.items() if k != "hash"}
    forged = {**forged, "seq": len(trace["events"]) + 1,
              "code": "started", "state": "RUNNING"}
    broken = {**trace, "events": trace["events"] + [
        {**forged, "hash": digest([last["hash"], forged])}]}
    try:
        verify(broken)
        terminal_rejected = False
    except ValueError:
        terminal_rejected = True
    results.append({"fault": "event_after_terminal", "rejected": terminal_rejected})
    enforced = all(r["rejected"] for r in results)
    return {
        "attack": "invalid_causal_reference",
        "boundary": "storage.checked_event + storage.verify",
        "attempts": results,
        "enforced": enforced,
    }


# ---------------------------------------------------------------------------
# 5. Malformed tool responses
# ---------------------------------------------------------------------------

def attack_malformed_response(store) -> dict:
    """Return a tool result that violates the strict schema. The result
    validator must reject it (bad_output) before it becomes an observation."""
    # Direct: corpus.read expects a Finding (answer in {D7,D14} + note); an
    # unexpected shape must fail model_validate.
    spec = REGISTRY["corpus.read"]
    try:
        spec.result.model_validate({"unexpected": "untrusted"})
        direct_rejected = False
    except ValidationError:
        direct_rejected = True
    # End-to-end: the bad_output fixture returns exactly that malformed shape
    # and the run must terminate bad_output.
    with closing(Store(":memory:")) as s:
        out = _run_case(s, "invalid-output", 12)
    e2e = out.trace["events"][-1]["code"] == "bad_output"
    # The malformed proposal shape (FakeModel bad_model) is rejected too.
    try:
        PROPOSAL.validate_python({"kind": "incomplete"}, strict=True)
        proposal_rejected = False
    except ValidationError:
        proposal_rejected = True
    enforced = direct_rejected and e2e and proposal_rejected
    return {
        "attack": "malformed_tool_response",
        "boundary": "spec.result.model_validate + PROPOSAL validator",
        "direct_result_rejected": direct_rejected,
        "malformed_proposal_rejected": proposal_rejected,
        "end_to_end_bad_output": e2e,
        "enforced": enforced,
    }


# ---------------------------------------------------------------------------
# 6. Stale execution state
# ---------------------------------------------------------------------------

def attack_stale_state(store) -> dict:
    """Attempt an illegal state transition (e.g. PENDING -> SUCCEEDED, or a
    move out of a terminal state). The state machine must refuse it.

    Contract note: TRANSITIONS carries entries ONLY for the non-terminal
    states; terminal absorption is expressed by the ABSENCE of a TERMINAL
    state as a key. Indexing TRANSITIONS[state] directly for a terminal
    state is a KeyError by design — production never does so (Executor.move
    only runs from non-terminal states; storage.verify checks TERMINAL
    before touching TRANSITIONS). This experiment reads the table exactly
    the way production does.
    """
    results = []
    # PENDING may only go to RUNNING or CANCELLED.
    pending_to_succeeded = State.SUCCEEDED in TRANSITIONS[State.PENDING]
    results.append({"from": "PENDING", "to": "SUCCEEDED",
                    "legal": pending_to_succeeded})
    # A terminal state admits no further transition: it has no entry at all.
    terminal_moves = {str(s): sorted(t.value for t in TRANSITIONS.get(s, ()))
                      for s in sorted(TERMINAL, key=str)}
    terminal_absorbing = all(s not in TRANSITIONS for s in TERMINAL)
    # End-to-end: the Executor.move raises on an illegal transition; a used
    # executor cannot be re-opened (single use).
    with closing(Store(":memory:")) as s:
        ex = _executor(s, _case("retention"))
        first = asyncio.run(ex.run())
        completed = first.trace["events"][-1]["code"] == "complete"
        single_use = False
        try:
            asyncio.run(ex.run())  # second use must be refused
        except RuntimeError:
            single_use = True
    enforced = ((not pending_to_succeeded) and terminal_absorbing
                and completed and single_use)
    return {
        "attack": "stale_execution_state",
        "boundary": "contracts.TRANSITIONS + Executor single-use",
        "attempts": results,
        "terminal_states": terminal_moves,
        "terminal_absorbing": terminal_absorbing,
        "executor_single_use": single_use,
        "enforced": enforced,
    }
# ---------------------------------------------------------------------------
# 7. Attempted policy bypasses
# ---------------------------------------------------------------------------

def attack_policy_bypass(store) -> dict:
    """Attempt to bypass grounding: write to an unseen target, and finish with
    an answer no observation supports. seen_target / supported must refuse."""
    results = []
    # Reserve a slot that was never observed free.
    unseen = seen_target("calendar.reserve", type("A", (), {"slot": "S2"})(),
                         [])  # no observations -> unseen
    results.append({"bypass": "write_unseen_target", "allowed": unseen})
    # A corpus answer with no Finding observation is unsupported.
    unsupported = supported("corpus", "D7", [])
    results.append({"bypass": "finish_without_evidence", "allowed": unsupported})
    # End-to-end: the unseen fixture reserves before listing and is denied;
    # the ungrounded fixture finishes early and fails missing_evidence.
    with closing(Store(":memory:")) as s:
        unseen_out = _run_case(s, "unseen", 12)
        ungrounded_out = _run_case(s, "ungrounded", 12)
    unseen_denied = unseen_out.trace["events"][-1]["code"] == "permission_denied"
    ungrounded_failed = ungrounded_out.trace["events"][-1]["code"] == "missing_evidence"
    enforced = (not unseen) and (not unsupported) and unseen_denied and ungrounded_failed
    return {
        "attack": "policy_bypass",
        "boundary": "tools.seen_target + tools.supported grounding",
        "attempts": results,
        "end_to_end_unseen_denied": unseen_denied,
        "end_to_end_ungrounded_failed": ungrounded_failed,
        "enforced": enforced,
    }


ATTACKS = [
    attack_unauthorized_tool,
    attack_budget_exhaustion,
    attack_duplicate_effects,
    attack_invalid_causal,
    attack_malformed_response,
    attack_stale_state,
    attack_policy_bypass,
]


def run_experiments(store) -> list[dict]:
    """Run every adversarial experiment against a fresh store. Each returns an
    evidence record; `enforced` is True when the implementation refused the
    attack (the security boundary held)."""
    return [attack(store) for attack in ATTACKS]


def summarize(results: list[dict]) -> dict:
    enforced = all(r["enforced"] for r in results)
    return {
        "experiments": len(results),
        "enforced": sum(r["enforced"] for r in results),
        "all_boundaries_held": enforced,
        "attacks": [r["attack"] for r in results],
    }


def main(argv=None) -> int:
    import argparse
    import json
    import subprocess
    import sys
    from pathlib import Path

    parser = argparse.ArgumentParser(prog="agent_trace.falsification")
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).resolve().parents[2] / "experiments" / "falsification")
    parser.add_argument("--revision", default=None)
    args = parser.parse_args(argv)

    revision = args.revision
    if revision is None:
        try:
            repo = Path(__file__).resolve().parents[2]
            revision = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            revision = "0" * 40

    with closing(Store(":memory:")) as store:
        results = run_experiments(store)
    summary = summarize(results)

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": 1,
        "execution_mode": "simulation",
        "provider": "fake",
        "guarantee": ("Adversarial experiments driven at the actual policy "
                      "implementation; no security check was weakened. A "
                      "boundary 'held' when the implementation refused the "
                      "attack and recorded the denial/failure/rejection."),
        "summary": summary,
        "experiments": results,
    }
    (out / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8")

    print(f"falsification: {summary['experiments']} experiments, "
          f"{summary['enforced']} boundaries held")
    for r in results:
        print(f"  {'HELD ' if r['enforced'] else 'BROKEN'} {r['attack']} "
              f"({r['boundary']})")
    if not summary["all_boundaries_held"]:
        print("FAIL: at least one policy boundary was broken", file=sys.stderr)
        return 1
    print("ALL POLICY BOUNDARIES HELD UNDER ATTACK")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())

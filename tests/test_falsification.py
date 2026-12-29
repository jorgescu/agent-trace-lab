"""Regression and coverage tests for the falsification experiments.

The key regression: attack_stale_state once indexed TRANSITIONS[s] directly
for terminal states and crashed with KeyError(State.BUDGET_EXCEEDED). The
state-machine contract expresses terminal absorption by ABSENCE of a TERMINAL
state as a key of TRANSITIONS; production (Executor.move, storage.verify)
reads the table accordingly and must stay untouched.
"""

from contextlib import closing

from agent_trace.contracts import TERMINAL, TRANSITIONS
from agent_trace.falsification import (
    ATTACKS,
    attack_duplicate_effects,
    attack_invalid_causal,
    attack_stale_state,
    run_experiments,
    summarize,
)
from agent_trace.storage import Store


def test_terminal_states_are_absent_from_TRANSITIONS():
    # Terminal absorption is expressed by absence: no TERMINAL state may be a
    # key of TRANSITIONS. Regression guard for the KeyError crash.
    for state in TERMINAL:
        assert state not in TRANSITIONS


def test_attack_stale_state_survives_terminal_absence():
    with closing(Store(":memory:")) as store:
        record = attack_stale_state(store)
    assert record["enforced"] is True
    assert record["terminal_absorbing"] is True
    assert record["executor_single_use"] is True
    # Every terminal state is reported with an empty (absent) move set.
    assert set(record["terminal_states"]) == {str(s) for s in TERMINAL}
    assert all(moves == [] for moves in record["terminal_states"].values())


def test_attack_duplicate_effects_reads_apply_dedup_semantics():
    with closing(Store(":memory:")) as store:
        record = attack_duplicate_effects(store)
    # Store.apply() -> False = fresh effect stored; True = deduplicated.
    assert record["first_apply_reused"] is False
    assert record["second_apply_reused"] is True
    assert record["ledger_deduplicated"] is True
    assert record["enforced"] is True


def test_attack_invalid_causal_rejects_well_hashed_terminal_event():
    with closing(Store(":memory:")) as store:
        record = attack_invalid_causal(store)
    assert record["enforced"] is True
    by_fault = {a["fault"]: a["rejected"] for a in record["attempts"]}
    assert by_fault == {
        "forward_parent": True,
        "self_parent": True,
        "event_after_terminal": True,
    }


def test_every_attack_holds_its_boundary():
    with closing(Store(":memory:")) as store:
        results = run_experiments(store)
    assert len(results) == len(ATTACKS) == 7
    broken = [r["attack"] for r in results if not r["enforced"]]
    assert broken == []
    summary = summarize(results)
    assert summary["all_boundaries_held"] is True
    assert summary["enforced"] == summary["experiments"] == 7

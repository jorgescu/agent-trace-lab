import asyncio
import copy
import socket
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest

from agent_trace.adapters import FakeModel
from agent_trace.catalog import cases, resource_rows
from agent_trace.contracts import Budget
from agent_trace.evaluation import evaluate, score
from agent_trace.runtime import Executor, run_case
from agent_trace.storage import Store, canonical, verify
from agent_trace.tools import World

CASES = cases()
GOLD = {r["id"]: r for r in resource_rows("golden.jsonl")}


@pytest.mark.parametrize("fixture", CASES)
def test_independent_expectations_and_reproduction(fixture):
    async def execute():
        with closing(Store(":memory:")) as store:
            for seed in [12, 13]:
                first = await run_case(store, CASES[fixture], seed)
                second = await run_case(store, CASES[fixture], seed)
                assert first.run_id != second.run_id
                assert canonical(first.trace) == canonical(second.trace)
                assert score(first, store.effects(first.run_id), GOLD[fixture])[
                    "passed"
                ]

    asyncio.run(execute())


def test_offline_suite(monkeypatch):
    attempted = []

    def forbidden(*args, **kwargs):
        attempted.append(True)
        raise AssertionError("Network use")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    with closing(Store(":memory:")) as store:
        report, _ = asyncio.run(evaluate(store, [65534, 65535]))
    assert report["metrics"]["expectations_met"] == 52 and not attempted


def test_mutated_oracle_and_false_claim_do_not_pass():
    with closing(Store(":memory:")) as s:
        out = asyncio.run(run_case(s, CASES["retention"], 12))
        false = replace(out, answer="D14")
        assert not score(false, [], GOLD["retention"])["passed"]
        bad = {**GOLD["retention"], "answers": ["D14", "D14"]}
        assert not score(out, [], bad)["passed"]
        wrong = asyncio.run(run_case(s, CASES["wrong-answer"], 12))
        trial = score(wrong, [], GOLD["wrong-answer"])
        assert (
            trial["state"] == "SUCCEEDED" and not trial["goal_met"] and trial["passed"]
        )


@pytest.mark.parametrize("mode", ["note", "tool", "arg", "exception"])
def test_private_canary_never_in_default_channels(mode, tmp_path):
    canary = "private-canary@example.invalid"

    class SensitiveWorld(World):
        async def invoke(self, *args, **kwargs):
            if mode == "exception":
                raise RuntimeError(canary)
            return {"answer": "D7", "note": canary}

    class SensitiveProvider(FakeModel):
        async def propose(self, case, observations, attempt):
            if mode == "tool":
                return {"kind": "call", "tool": canary, "args": {}}
            if mode == "arg":
                return {
                    "kind": "call",
                    "tool": "corpus.read",
                    "args": {"topic": canary},
                }
            return await super().propose(case, observations, attempt)

    with closing(Store(tmp_path / "journal.db")) as s:
        out = asyncio.run(
            Executor(
                s, CASES["retention"], 12, SensitiveProvider(), SensitiveWorld(12)
            ).run()
        )
        assert canary not in canonical([out.trace, out.spans, list(s.db.iterdump())])
        assert all("exception.message" not in span["attributes"] for span in out.spans)
    assert all(
        canary.encode() not in f.read_bytes() for f in tmp_path.iterdir() if f.is_file()
    )


def test_sdk_parentage():
    with closing(Store(":memory:")) as s:
        out = asyncio.run(run_case(s, CASES["calendar"], 13))
    root = next(sp for sp in out.spans if sp["operation"] == "invoke_agent")
    child = [sp for sp in out.spans if sp != root]
    assert root["parent_id"] is None and len(child) == 5
    assert all(
        sp["parent_id"] == root["span_id"] and sp["trace_id"] == root["trace_id"]
        for sp in child
    )
    assert {"chat", "execute_tool"} == {sp["operation"] for sp in child}


def test_reopen_and_immutable_chain(tmp_path):
    p = tmp_path / "saved.db"
    with closing(Store(p)) as s:
        out = asyncio.run(run_case(s, CASES["lost-receipt"], 13))
        for table in ("runs", "events", "effects"):
            with pytest.raises(sqlite3.IntegrityError), s.db:
                s.db.execute("delete from " + table)
    with closing(Store(p)) as s:
        assert s.export(out.run_id) == out.trace
        assert s.effects(out.run_id) == [("calendar.reserve", "S2")]
    for change in ["missing", "extra", "counters", "budget", "seed", "truncated"]:
        tr = copy.deepcopy(out.trace)
        if change == "missing":
            tr["events"].pop(1)
        if change == "extra":
            tr["events"][0]["text"] = "discard"
        if change == "counters":
            tr["events"][1]["tokens"] = 2
        if change == "budget":
            tr["budget"]["calls"] += 1
        if change == "seed":
            tr["seed"] += 1
        if change == "truncated":
            tr["events"].pop()
        with pytest.raises(ValueError):
            verify(tr)


def test_concurrent_effect_is_atomic(tmp_path):
    p = tmp_path / "race.db"
    with closing(Store(p)) as s:
        run = s.start(CASES["calendar"], 12)
    start = threading.Barrier(6)

    def write(_):
        with closing(Store(p)) as s:
            start.wait(timeout=4)
            return s.apply(run, "calendar.reserve", "S1")

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(write, range(6)))
    assert results.count(False) == 1 and results.count(True) == 5


def test_unknown_database_version_preserved(tmp_path):
    p = tmp_path / "future.db"
    with closing(sqlite3.connect(p)) as conn:
        conn.execute("PRAGMA user_version=2")
    with pytest.raises(ValueError):
        Store(p)
    with closing(sqlite3.connect(p)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (2,)


def test_pre_cancel_and_external_cancel():
    async def execute():
        with closing(Store(":memory:")) as s:
            cancel = asyncio.Event()
            cancel.set()
            out = await Executor(s, CASES["calendar"], 12).run(cancel)
            assert (
                out.trace["events"][-1]["state"] == "CANCELLED"
                and out.trace["events"][-1]["calls"] == 0
            )
            entered = asyncio.Event()

            class Sleeping(World):
                async def invoke(self, *args):
                    entered.set()
                    await asyncio.sleep(10)

            ex = Executor(s, CASES["calendar"], 12, world=Sleeping(12))
            task = asyncio.create_task(ex.run())
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert (
                s.export(ex.run_id)["events"][-1]["state"] == "CANCELLED"
                and s.effects(ex.run_id) == []
            )

    asyncio.run(execute())


def test_wall_cancels_pending_write():
    class Waiting(World):
        async def invoke(self, store, run, case, name, args, attempt):
            if name == "calendar.reserve":
                await asyncio.sleep(0.2)
            return await super().invoke(store, run, case, name, args, attempt)

    async def execute():
        with closing(Store(":memory:")) as s:
            c = CASES["calendar"].model_copy(
                update={"budget": Budget(wall_ms=30, tool_ms=300)}
            )
            out = await Executor(s, c, 12, world=Waiting(12)).run()
            assert out.trace["events"][-1]["code"] == "wall_limit"
            await asyncio.sleep(0.21)
            assert not s.effects(out.run_id)

    asyncio.run(execute())


def test_virtual_ids_and_scope():
    class Custom(FakeModel):
        async def propose(self, case, observations, attempt):
            if observations:
                return {
                    "kind": "call",
                    "tool": "file.label",
                    "args": {"file": "not-a-fixture-id", "label": "review"},
                }
            return await super().propose(case, observations, attempt)

    with closing(Store(":memory:")) as s:
        out = asyncio.run(Executor(s, CASES["files"], 12, provider=Custom()).run())
        assert out.trace["events"][-1]["code"] == "bad_args" and not s.effects(
            out.run_id
        )

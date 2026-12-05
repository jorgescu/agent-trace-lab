"""Append-only content-free event log and transactional synthetic effects."""

import hashlib
import json
import sqlite3
import uuid

from .contracts import TERMINAL, TRANSITIONS, State

TOOLS = frozenset(
    {
        "geometry.verify",
        "corpus.read",
        "calendar.list",
        "calendar.reserve",
        "file.list",
        "file.label",
    }
)
CODES = {
    "state": {
        "opened",
        "started",
        "await_tool",
        "resume",
        "complete",
        "permission_denied",
        "bad_args",
        "bad_output",
        "invalid_plan",
        "tool_timeout",
        "retry_exhausted",
        "call_limit",
        "token_limit",
        "wall_limit",
        "cancelled",
        "missing_evidence",
        "unexpected_failure",
    },
    "model": {"decision", "malformed", "answer"},
    "policy": {
        "allow_read",
        "allow_write",
        "deny_capability",
        "deny_unseen",
        "deny_unknown",
    },
    "tool": {"dispatch", "transient", "timeout", "ack_lost", "applied", "reused"},
    "validator": {
        "valid_observation",
        "invalid_observation",
        "invalid_args",
        "evidence_present",
        "no_evidence",
    },
    "runtime": {"retry", "begin_plan"},
}
STATE_FOR_CODE = {
    "opened": "PENDING",
    "started": "RUNNING",
    "await_tool": "WAITING_TOOL",
    "resume": "RUNNING",
    "complete": "SUCCEEDED",
    "cancelled": "CANCELLED",
    "wall_limit": "BUDGET_EXCEEDED",
    "token_limit": "BUDGET_EXCEEDED",
    "call_limit": "BUDGET_EXCEEDED",
}
EMPTY_HASH = "0" * 64


def canonical(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,fixture TEXT NOT NULL,seed INTEGER NOT NULL,limits TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(run TEXT NOT NULL REFERENCES runs(id),seq INTEGER NOT NULL,payload TEXT NOT NULL,hash TEXT NOT NULL,PRIMARY KEY(run,seq));
CREATE TABLE IF NOT EXISTS effects(run TEXT NOT NULL REFERENCES runs(id),operation TEXT NOT NULL,tool TEXT NOT NULL,target TEXT NOT NULL,PRIMARY KEY(run,operation),UNIQUE(run,tool,target));
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable event'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable event'); END;
CREATE TRIGGER IF NOT EXISTS runs_no_update BEFORE UPDATE ON runs BEGIN SELECT RAISE(ABORT,'immutable run'); END;
CREATE TRIGGER IF NOT EXISTS runs_no_delete BEFORE DELETE ON runs BEGIN SELECT RAISE(ABORT,'immutable run'); END;
CREATE TRIGGER IF NOT EXISTS effects_no_update BEFORE UPDATE ON effects BEGIN SELECT RAISE(ABORT,'immutable effect'); END;
CREATE TRIGGER IF NOT EXISTS effects_no_delete BEFORE DELETE ON effects BEGIN SELECT RAISE(ABORT,'immutable effect'); END;
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=5)
        try:
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version not in {0, 1}:
                raise ValueError("Unsupported database version")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA journal_mode=WAL")
            if version == 0:
                self.db.executescript(
                    "BEGIN IMMEDIATE;" + SCHEMA + "PRAGMA user_version=1; COMMIT;"
                )
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def start(self, case, seed):
        run = uuid.uuid4().hex
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES (?,?,?,?)",
                (run, case.id, seed, canonical(case.budget.model_dump())),
            )
        return run

    def append(self, run, event, record_hash):
        with self.db:
            self.db.execute(
                "INSERT INTO events VALUES(?,?,?,?)",
                (run, event["seq"], canonical(event), record_hash),
            )

    def apply(self, run, tool, target):
        if (tool, target) not in {
            ("calendar.reserve", "S1"),
            ("calendar.reserve", "S2"),
            ("file.label", "F1"),
            ("file.label", "F2"),
        }:
            raise ValueError("Invalid synthetic effect")
        key = digest([tool, target])
        with self.db:
            row = self.db.execute(
                "INSERT INTO effects VALUES(?,?,?,?) ON CONFLICT(run,operation) DO NOTHING",
                (run, key, tool, target),
            )
            return row.rowcount == 0

    def effects(self, run):
        return list(
            self.db.execute(
                "SELECT tool,target FROM effects WHERE run=? ORDER BY tool,target",
                (run,),
            )
        )

    def export(self, run):
        row = self.db.execute(
            "SELECT fixture,seed,limits FROM runs WHERE id=?", (run,)
        ).fetchone()
        if row is None:
            raise ValueError("Unknown run")
        obj = header(row[0], row[1], json.loads(row[2]))
        obj["events"] = [
            {**json.loads(raw), "hash": h}
            for raw, h in self.db.execute(
                "SELECT payload,hash FROM events WHERE run=? ORDER BY seq", (run,)
            )
        ]
        verify(obj)
        return obj


def header(fixture, seed, limits):
    return {
        "schema": 1,
        "fixture": fixture,
        "seed": seed,
        "budget": limits,
        "provider": "fake",
        "content": "redacted",
        "events": [],
    }


def anchor(doc):
    return digest({k: v for k, v in doc.items() if k != "events"})


def checked_event(ev):
    fields = {"seq", "parent", "stage", "code", "tool", "state", "calls", "tokens"}
    if (
        set(ev) != fields
        or ev["stage"] not in CODES
        or ev["code"] not in CODES[ev["stage"]]
    ):
        raise ValueError("Invalid event")
    if ev["tool"] not in TOOLS | {None} or ev["state"] not in State:
        raise ValueError("Invalid metadata")
    if any(type(ev[k]) is not int or ev[k] < 0 for k in ("seq", "calls", "tokens")):
        raise ValueError("Invalid counter")
    if ev["parent"] is not None and (
        type(ev["parent"]) is not int or not 1 <= ev["parent"] < ev["seq"]
    ):
        raise ValueError("Invalid parent")
    if ev["stage"] == "state" and ev["state"] != STATE_FOR_CODE.get(
        ev["code"], "FAILED"
    ):
        raise ValueError("Invalid transition reason")


def verify(doc):
    from .catalog import cases, experiments
    from .contracts import Budget

    if (
        not isinstance(doc, dict)
        or set(doc)
        != {"schema", "fixture", "seed", "budget", "provider", "content", "events"}
        or type(doc["schema"]) is not int
        or doc["schema"] != 1
        or doc["provider"] != "fake"
        or doc["content"] != "redacted"
    ):
        raise ValueError("Unknown trace contract")
    if (
        not isinstance(doc["fixture"], str)
        or doc["fixture"] not in (cases() | experiments())
        or type(doc["seed"]) is not int
        or not 0 <= doc["seed"] < 65536
    ):
        raise ValueError("Unknown fixture or seed")
    b = Budget.model_validate(doc["budget"])
    if not isinstance(doc["events"], list) or not 2 <= len(doc["events"]) <= 256:
        raise ValueError("Invalid event count")
    previous = anchor(doc)
    state = None
    calls = tokens = 0
    for i, rec in enumerate(doc["events"], 1):
        if not isinstance(rec, dict):
            raise TypeError("Invalid event record")
        ev = {k: v for k, v in rec.items() if k != "hash"}
        checked_event(ev)
        if ev["seq"] != i or digest([previous, ev]) != rec.get("hash"):
            raise ValueError("Broken event chain")
        if state in TERMINAL:
            raise ValueError("Event after terminal state")
        s = State(ev["state"])
        if ev["stage"] == "state":
            if (
                state is None
                and (s != State.PENDING or i != 1)
                or state is not None
                and s not in TRANSITIONS[state]
            ):
                raise ValueError("Illegal transition")
        elif s != state:
            raise ValueError("Missing state transition")
        if (
            not calls <= ev["calls"] <= b.calls
            or not tokens <= ev["tokens"] <= b.tokens
        ):
            raise ValueError("Invalid budget accounting")
        previous = rec["hash"]
        state = s
        calls, tokens = ev["calls"], ev["tokens"]
    if state not in TERMINAL:
        raise ValueError("Incomplete recording")
    return previous

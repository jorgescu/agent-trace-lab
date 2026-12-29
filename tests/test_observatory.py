"""Tests for the interactive Agent Trace observatory.

These verify the observatory is a faithful, self-contained transformation of
the GENUINE committed artifacts — not a decorative dashboard. The claims under
test:

* every run's report roster, causal analysis and trace-envelope/1 export agree,
* every embedded envelope is a valid, honestly-labelled simulation,
* the provenance fingerprints match the artifacts on disk,
* the builder REFUSES inconsistent artifacts rather than rendering them,
* the standalone HTML is self-contained and byte-deterministic.

The rendering logic itself is verified head-lessly by
tests/observatory-functional.test.mjs (real JS against the real dataset).
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from agent_trace.build_observatory import PLACEHOLDERS, main as build_main
from agent_trace.observatory import (
    ENVELOPE_SCHEMA,
    ObservatoryError,
    build_observatory,
    build_dataset,
    build_run,
    load_artifacts,
    run_key,
)

REPO = Path(__file__).resolve().parents[1]
EXPERIMENTS = REPO / "experiments"
WEB = REPO / "src" / "agent_trace" / "web"
STANDALONE = WEB / "observatory.standalone.html"


@pytest.fixture(scope="module")
def dataset():
    return build_dataset(EXPERIMENTS)


def _counts(envelope: dict) -> dict:
    """Count policy/tool/effect events straight from the envelope."""
    allow = deny = dispatch = applied = reused = violated = 0
    for event in envelope["events"]:
        code = event["payload"]["code"]
        if code in {"allow_read", "allow_write"}:
            allow += 1
        if code in {"deny_capability", "deny_unseen", "deny_unknown"}:
            deny += 1
        if event["payload"]["stage"] == "tool" and code == "dispatch":
            dispatch += 1
        if code == "applied":
            applied += 1
        if code == "reused":
            reused += 1
        if event["status"] == "violated":
            violated += 1
    return {"allow": allow, "deny": deny, "dispatch": dispatch,
            "applied": applied, "reused": reused, "violated": violated,
            "roots": sum(1 for e in envelope["events"]
                         if e.get("causal_parent") is None)}


def test_dataset_is_complete_and_ordered(dataset):
    assert dataset["schema"] == 1
    assert dataset["execution_mode"] == "simulation"
    assert dataset["provider"] == "fake"
    assert len(dataset["run_order"]) == 14
    assert set(dataset["run_order"]) == set(dataset["runs"])
    assert len(dataset["comparisons"]) == 8
    assert len(dataset["falsification"]) == 7
    # Clean strategy precedes denied; deterministic within each.
    strategies = [dataset["runs"][k]["strategy"] for k in dataset["run_order"]]
    assert strategies == sorted(strategies, key=["clean", "denied"].index)
    assert dataset["run_order"][:6] == [
        "calendar@12", "calendar@13", "files@12", "files@13",
        "retention@12", "retention@13",
    ]
    assert dataset["run_order"][6:] == [
        "authority@12", "authority@13", "unknown-tool@12", "unknown-tool@13",
        "unseen@12", "unseen@13", "wrong-scope@12", "wrong-scope@13",
    ]


def test_every_embedded_envelope_is_trace_envelope_1_and_honest(dataset):
    for key in dataset["run_order"]:
        run = dataset["runs"][key]
        envelope = run["envelope"]
        assert envelope["schema"] == ENVELOPE_SCHEMA, key
        assert envelope["validation"]["status"] == "valid", key
        assert envelope["execution"]["kind"] == "simulation", key
        assert envelope["execution"]["detail"]["simulated"] is True, key
        assert envelope["execution"]["detail"]["provider"] == "fake", key
        assert envelope["clock"]["domain"] == "agent", key
        assert run["boundary_held"] is True, key
def test_envelope_event_counts_agree_with_the_committed_analysis(dataset):
    """The panels are fed from the envelope, so the envelope's own event
    counts must agree with the analysis of the same run."""
    for key in dataset["run_order"]:
        run = dataset["runs"][key]
        analysis = run["analysis"]
        counts = _counts(run["envelope"])
        assert counts["allow"] == analysis["policy"]["allowed"], key
        assert counts["deny"] == analysis["policy"]["denied"], key
        assert counts["dispatch"] == analysis["permission"]["dispatches"], key
        assert (counts["applied"] + counts["reused"]
                == analysis["effects"]["effects"]), key
        assert len(run["envelope"]["events"]) == analysis["events"], key
        # Denied fixtures really do carry a denial. The tool the policy
        # refused must never appear among the dispatched tools — a denied run
        # may still legitimately dispatch an earlier, granted tool (the
        # authority fixture reads the corpus before its write is refused).
        if analysis["denied_and_failed"]["outcome"] == "denied":
            assert counts["deny"] >= 1, key
            dispatched = {
                e["payload"]["tool"]
                for e in run["envelope"]["events"]
                if e["payload"]["stage"] == "tool"
                and e["payload"]["code"] == "dispatch"
            }
            assert dispatched.isdisjoint(
                analysis["permission"]["denied_tools"]), key
            assert analysis["permission"]["unauthorized_dispatches"] == 0, key


def test_provenance_fingerprints_match_the_artifacts_on_disk(dataset):
    for label, entry in dataset["provenance"].items():
        if "/" not in label:
            path = EXPERIMENTS / "causal" / "envelopes" / label
        else:
            path = EXPERIMENTS / label
        assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert entry["bytes"] == path.stat().st_size, label
    assert len(dataset["provenance"]) == 17


def test_build_run_refuses_an_envelope_that_disagrees(dataset):
    key = "calendar@12"
    run = dataset["runs"][key]
    roster = {"run_id": run["run_id"], "fixture": run["fixture"],
              "seed": run["seed"], "strategy": run["strategy"],
              "outcome": run["outcome"],
              "terminal_state": run["terminal_state"],
              "terminal_code": run["terminal_code"],
              "boundary_held": run["boundary_held"],
              "events": run["events"], "effects": run["effects"]}

    with pytest.raises(ObservatoryError):
        build_run(key, roster, run["analysis"],
                  {**run["envelope"], "schema": "trace-envelope/2"})

    wrong_seed = json.loads(json.dumps(run["envelope"]))
    wrong_seed["summary"]["seed"] = 999
    with pytest.raises(ObservatoryError):
        build_run(key, roster, run["analysis"], wrong_seed)

    wrong_kind = json.loads(json.dumps(run["envelope"]))
    wrong_kind["execution"]["kind"] = "live"
    with pytest.raises(ObservatoryError):
        build_run(key, roster, run["analysis"], wrong_kind)

    wrong_sim = json.loads(json.dumps(run["envelope"]))
    wrong_sim["execution"]["detail"]["simulated"] = False
    with pytest.raises(ObservatoryError):
        build_run(key, roster, run["analysis"], wrong_sim)

    # A run whose analysis disagrees with its envelope is refused too.
    # calendar@12 succeeds, so a "denied" verdict cannot match it.
    wrong_analysis = json.loads(json.dumps(run["analysis"]))
    wrong_analysis["denied_and_failed"]["outcome"] = "denied"
    with pytest.raises(ObservatoryError):
        build_run(key, roster, wrong_analysis, run["envelope"])


def test_build_observatory_refuses_inconsistent_artifacts():
    report, analyses, envelopes, falsification, provenance = load_artifacts(
        EXPERIMENTS)

    with pytest.raises(ObservatoryError):
        build_dataset(REPO / "does-not-exist")

    broken = json.loads(json.dumps(falsification))
    broken["experiments"][0]["enforced"] = False
    with pytest.raises(ObservatoryError, match="unenforced"):
        build_observatory(report, analyses, envelopes, broken, provenance)

    orphaned = json.loads(json.dumps(analyses))
    orphaned["ghost@99"] = orphaned["calendar@12"]
    with pytest.raises(ObservatoryError, match="absent from the report roster"):
        build_observatory(report, orphaned, envelopes, falsification, provenance)

    trimmed = json.loads(json.dumps(report))
    trimmed["runs"] = trimmed["runs"][:-1]
    with pytest.raises(ObservatoryError):
        build_observatory(trimmed, analyses, envelopes, falsification, provenance)

    with pytest.raises(ObservatoryError):
        build_observatory({**report, "schema": 99}, analyses, envelopes,
                          falsification, provenance)


def test_envelope_filenames_map_to_canonical_keys():
    report, _, envelopes, _, _ = load_artifacts(EXPERIMENTS)
    assert set(envelopes) == {run_key(r["fixture"], r["seed"])
                              for r in report["runs"]}
    assert run_key("calendar", 12) == "calendar@12"
def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _build_to(path: Path) -> str:
    assert build_main(["--experiments", str(EXPERIMENTS),
                       "--out", str(path)]) == 0
    return path.read_text(encoding="utf-8")


def test_standalone_build_is_deterministic_and_self_contained(tmp_path):
    first = _build_to(tmp_path / "a.html")
    second = _build_to(tmp_path / "b.html")
    assert first == second, "a rebuild must be byte-identical"

    for placeholder in PLACEHOLDERS:
        assert placeholder not in first
    # Self-contained: no remote asset, no stylesheet link, no @import.
    assert 'src="http' not in first
    assert 'href="http' not in first
    assert "<link" not in first
    assert "@import" not in first
    # The dataset is embedded, and the shared stylesheet is reused verbatim.
    assert 'id="obsData"' in first
    assert "--purple:#57429a" in first          # app.css design tokens
    assert ".meterbar" in first                 # addendum panel primitives


def test_standalone_embeds_every_envelope_and_is_up_to_date(tmp_path):
    built = _build_to(tmp_path / "fresh.html")
    assert STANDALONE.exists(), "run `python -m agent_trace.build_observatory`"
    assert STANDALONE.read_text(encoding="utf-8") == built, \
        "the committed standalone HTML is stale — rebuild it"

    dataset = build_dataset(EXPERIMENTS)
    for key in dataset["run_order"]:
        envelope = dataset["runs"][key]["envelope"]
        # Every event id of every run must be present in the shipped file.
        for event in envelope["events"]:
            assert f'"{event["id"]}"' in built, f"{key}: {event['id']} missing"
    assert dataset["summary"]["total_runs"] == 14


def test_build_reports_blocked_when_the_artifacts_are_missing(tmp_path):
    code = build_main(["--experiments", str(tmp_path / "nope"),
                       "--out", str(tmp_path / "out.html")])
    assert code == 2


@pytest.mark.skipif(not STANDALONE.exists(), reason="observatory not built")
def test_serve_observatory_binds_loopback_and_serves_it():
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "agent_trace.serve_observatory",
         "--port", str(port), "--no-open"],
        cwd=str(REPO),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, "PYTHONPATH": "src"},
    )
    try:
        body = None
        for _ in range(100):
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/", timeout=2) as response:
                    body = response.read().decode("utf-8")
                    assert response.headers["X-Content-Type-Options"] == "nosniff"
                    break
            except OSError:
                time.sleep(0.1)
        assert body is not None, "the observatory server never responded"
        assert "Agent Trace Observatory" in body
        assert 'id="obsData"' in body
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()

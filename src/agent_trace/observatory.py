"""Interactive Agent Trace observatory dataset.

This module is a pure transformation of the artifacts already
committed in the repository:

    experiments/causal/report.json          run roster + comparisons
    experiments/causal/analyses.json        causal analysis per run
    experiments/causal/envelopes/*.json     trace-envelope/1 exports
    experiments/falsification/report.json   adversarial boundary evidence

It invents no metric. Every number the observatory shows is read from one of
those artifacts, or recomputed at render time from the envelope's own event
list (the live prefix panels in observatory.js). Cross-checks between the
three views of the same run (report roster, analysis, envelope) are enforced
here: if they disagree, the builder raises instead of rendering a dataset it
cannot trace back to its sources.

The result is labelled exactly as its sources are — execution_mode
"simulation", provider "fake" — so a simulated deterministic run is never
presented as a live model execution.

Usage:
    python -m agent_trace.build_observatory
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

# The contract every embedded envelope must declare.
ENVELOPE_SCHEMA = "trace-envelope/1"

# Runtime event codes carrying a policy verdict. Restated here — rather than
# imported from causal.py — so the observatory stays a READER of the exported
# envelope and not a second authority on policy.
ALLOW_CODES = frozenset({"allow_read", "allow_write"})
DENY_CODES = frozenset({"deny_capability", "deny_unseen", "deny_unknown"})
DISPATCH_CODE = "dispatch"
EFFECT_CODES = frozenset({"applied", "reused"})

# Selector ordering: clean strategy first, then denied; alphabetical within.
STRATEGY_ORDER = ("clean", "denied")

# Artifact paths relative to the experiments directory.
REPORT = Path("causal") / "report.json"
ANALYSES = Path("causal") / "analyses.json"
ENVELOPES = Path("causal") / "envelopes"
FALSIFICATION = Path("falsification") / "report.json"


class ObservatoryError(RuntimeError):
    """The committed artifacts are missing or mutually inconsistent.

    Raised rather than papered over: the observatory must never display a
    figure it cannot attribute to a source artifact.
    """


def _read_json(path: Path) -> dict:
    if not path.exists():
        raise ObservatoryError(f"missing artifact: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_key(fixture: str, seed) -> str:
    """The canonical run identifier used across all artifacts."""
    return f"{fixture}@{seed}"


def load_artifacts(experiments: Path) -> tuple[dict, dict, dict, dict, dict]:
    """Load and fingerprint the four genuine artifact groups.

    Returns (report, analyses, envelopes_by_key, falsification, provenance).
    Envelopes are keyed by canonical run key so the cross-checks in
    build_observatory can align all three views of a run.
    """
    report = _read_json(experiments / REPORT)
    analyses = _read_json(experiments / ANALYSES)
    falsification = _read_json(experiments / FALSIFICATION)

    env_dir = experiments / ENVELOPES
    if not env_dir.is_dir():
        raise ObservatoryError(f"missing envelope directory: {env_dir}")

    envelopes: dict[str, dict] = {}
    provenance: dict[str, dict] = {}
    for path in sorted(env_dir.glob("*.json")):
        # Filenames are "{fixture}-seed{seed}.json" (see experiments.main).
        stem = path.stem
        marker = "-seed"
        if marker not in stem:
            raise ObservatoryError(
                f"unrecognised envelope filename: {path.name} "
                f"(expected '{{fixture}}{marker}{{seed}}.json')")
        fixture, _, seed_text = stem.partition(marker)
        if not fixture or not seed_text.isdigit():
            raise ObservatoryError(f"unrecognised envelope filename: {path.name}")
        key = run_key(fixture, int(seed_text))
        if key in envelopes:
            raise ObservatoryError(f"duplicate envelope for run {key}")
        doc = _read_json(path)
        # The envelope must agree with its own filename.
        summary = doc.get("summary", {})
        if (summary.get("fixture") != fixture
                or summary.get("seed") != int(seed_text)):
            raise ObservatoryError(
                f"{path.name}: envelope summary does not match its filename")
        envelopes[key] = doc
        provenance[path.name] = {
            "sha256": _sha256(path), "bytes": path.stat().st_size,
        }

    for label, path in (("causal/report.json", experiments / REPORT),
                        ("causal/analyses.json", experiments / ANALYSES),
                        ("falsification/report.json", experiments / FALSIFICATION)):
        provenance[label] = {
            "sha256": _sha256(path), "bytes": path.stat().st_size,
        }
    return report, analyses, envelopes, falsification, provenance
def check_envelope(key: str, envelope: dict) -> dict:
    """Assert one envelope is a valid, honestly-labelled trace-envelope/1
    document. Returns the execution detail for embedding."""
    schema = envelope.get("schema")
    if schema != ENVELOPE_SCHEMA:
        raise ObservatoryError(
            f"{key}: envelope declares schema {schema!r}, "
            f"expected {ENVELOPE_SCHEMA!r}")
    execution = envelope.get("execution") or {}
    detail = execution.get("detail") or {}
    if execution.get("kind") != "simulation":
        raise ObservatoryError(f"{key}: execution.kind is not 'simulation'")
    if detail.get("simulated") is not True:
        raise ObservatoryError(f"{key}: execution.detail.simulated is not true")
    if detail.get("provider") != "fake":
        raise ObservatoryError(f"{key}: provider is not 'fake'")
    validation = envelope.get("validation") or {}
    if validation.get("status") != "valid":
        raise ObservatoryError(f"{key}: validation.status is not 'valid'")
    if validation.get("schema") != ENVELOPE_SCHEMA:
        raise ObservatoryError(f"{key}: validation.schema mismatch")
    return detail


def build_run(key: str, roster: dict, analysis: dict, envelope: dict) -> dict:
    """Align the three committed views of one run into a single observatory
    entry, refusing to proceed if any of them disagrees."""
    summary = envelope["summary"]
    if summary["fixture"] != roster["fixture"] or summary["seed"] != roster["seed"]:
        raise ObservatoryError(
            f"{key}: envelope summary ({summary['fixture']}@{summary['seed']}) "
            f"disagrees with the report roster")
    detail = check_envelope(key, envelope)

    # Event counts must agree across analysis and envelope.
    if analysis["events"] != len(envelope["events"]):
        raise ObservatoryError(
            f"{key}: analysis reports {analysis['events']} events, the envelope "
            f"carries {len(envelope['events'])}")

    # The terminal verdict must agree across analysis, roster and envelope.
    verdict = analysis["denied_and_failed"]
    for label in ("terminal_state", "terminal_code", "outcome"):
        got, want = verdict[label], summary[label]
        if got != want:
            raise ObservatoryError(
                f"{key}: analysis {label} {got!r} != envelope {want!r}")
        if roster[label] != want:
            raise ObservatoryError(
                f"{key}: report {label} {roster[label]!r} != envelope {want!r}")
    if verdict["outcome"] != detail["outcome"]:
        raise ObservatoryError(f"{key}: analysis outcome != envelope detail")

    return {
        "key": key,
        "run_id": roster["run_id"],
        "fixture": roster["fixture"],
        "seed": roster["seed"],
        "strategy": roster["strategy"],
        "outcome": roster["outcome"],
        "terminal_state": roster["terminal_state"],
        "terminal_code": roster["terminal_code"],
        "boundary_held": roster["boundary_held"],
        "events": roster["events"],
        "effects": roster["effects"],
        "analysis": analysis,
        "envelope": envelope,
    }
def build_observatory(report: dict, analyses: dict, envelopes: dict,
                      falsification: dict, provenance: dict) -> dict:
    """Assemble the full observatory dataset from the four genuine artifacts."""
    if report.get("schema") != 1:
        raise ObservatoryError(
            f"causal report schema is {report.get('schema')!r}, expected 1")
    if falsification.get("schema") != 1:
        raise ObservatoryError(
            f"falsification report schema is {falsification.get('schema')!r}, "
            "expected 1")

    runs: list[dict] = []
    for roster in report["runs"]:
        key = run_key(roster["fixture"], roster["seed"])
        if key not in analyses:
            raise ObservatoryError(f"{key}: no analysis in analyses.json")
        if key not in envelopes:
            raise ObservatoryError(f"{key}: no committed envelope")
        runs.append(build_run(key, roster, analyses[key], envelopes[key]))

    known = {r["key"] for r in runs}
    unknown = sorted(set(analyses) - known)
    if unknown:
        raise ObservatoryError(
            f"analyses.json holds runs absent from the report roster: {unknown}")

    # Deterministic selector order: clean strategy, then denied; then name,
    # then seed. Independent of dict/JSON insertion order.
    runs.sort(key=lambda r: (STRATEGY_ORDER.index(r["strategy"]),
                             r["fixture"], r["seed"]))

    experiments = falsification["experiments"]
    if not experiments:
        raise ObservatoryError("falsification report carries no experiments")
    unenforced = [e["attack"] for e in experiments if not e.get("enforced")]
    if unenforced:
        raise ObservatoryError(
            f"falsification report records unenforced boundaries: {unenforced}")

    return {
        "schema": 1,
        "execution_mode": report["execution_mode"],
        "provider": report["provider"],
        "guarantee": report["guarantee"],
        "falsification_guarantee": falsification["guarantee"],
        "seeds": report["seeds"],
        "strategies": report["strategies"],
        "summary": report["summary"],
        "falsification_summary": falsification["summary"],
        "runs": {r["key"]: r for r in runs},
        "run_order": [r["key"] for r in runs],
        "comparisons": report["comparisons"],
        "falsification": experiments,
        "provenance": provenance,
    }


def build_dataset(experiments: Path) -> dict:
    """Load, cross-check and assemble the observatory dataset."""
    report, analyses, envelopes, falsification, provenance = load_artifacts(
        experiments)
    return build_observatory(report, analyses, envelopes, falsification,
                             provenance)


def build_html(dataset: dict, template: str, base_css: str, addendum_css: str,
               render_js: str) -> str:
    """Embed the dataset, the Inspectable Systems stylesheet and the rendering
    script into one self-contained HTML document (no server, no network)."""

    def script_safe(obj) -> str:
        # Escape "<" so an embedded "</script>" cannot break out of the inline
        # script element. JSON needs no other HTML escaping.
        return json.dumps(obj).replace("<", "\\u003c")

    html = template
    html = html.replace("/*__OBS_BASE_CSS__*/", base_css)
    html = html.replace("/*__OBS_EXTRA_CSS__*/", addendum_css)
    html = html.replace("/*__OBS_DATA__*/", script_safe(dataset))
    html = html.replace("/*__OBS_JS__*/", render_js)
    return html

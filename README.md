# Agent Trace Lab

A model proposes a calendar write. Does it reach the calendar? Follow a twelve-event trace through a Python executor that owns tool permissions and a SQLite ledger that records the effects. The provider follows deterministic rules, so you can change the scenario and replay the decision on the same seed.

[Try the recorded demo](docs/demo/agent-trace.html) · [Five-minute walkthrough](docs/walkthrough.md) · [Inspect the executor](src/agent_trace/runtime.py)

![Two seed-12 runs share a corpus read. One answers. The other proposes a calendar write and stops at the permission check. Both finish with zero effects.](docs/figures/authority-trace.svg)

## Try in two minutes

Open the [single-file demo](docs/demo/agent-trace.html) from your checkout in a browser. A repository viewer may show the HTML source. In that case, download the file and open it locally. Select **Replay untrusted note**, open **Event log** and compare steps 10–12. The proposal appears at step 10, the policy denies it at 11 and the run closes at 12. **Recorded effects** reads **0**. Select **Compare runs** to see how the control finishes after the same read.

To execute the fixture yourself, use CPython 3.13, uv and a POSIX shell in the repository root. Setup needs a package index or cached dependencies. The scenario runs offline. The replay command verifies the exported event chain before displaying it.

```sh
uv venv --python 3.13
. .venv/bin/activate
uv pip install --requirement requirements.lock pytest==8.4.2
export PYTHONPATH=src
python -m agent_trace.cli run --fixture authority --seed 12 --export proof/authority.jsonl
python -m agent_trace.cli replay --file proof/authority.jsonl
```

The expected terminal state is `FAILED` with reason `permission_denied`. The process exits zero when it successfully records that expected outcome. For a live local run with SQLite persistence, comparisons, telemetry export and the standalone viewer build, follow the [walkthrough](docs/walkthrough.md).

## What the runtime guarantees

| Question | Where to check |
|---|---|
| Can an ungranted tool reach dispatch? | The [executor](src/agent_trace/runtime.py) checks the selected task's grant first. The [runtime tests](tests/test_runtime.py) count dispatches and durable effects. |
| What if a tool commits and its receipt is lost? | The [effect ledger](src/agent_trace/storage.py) uses a per-run operation key. The `lost-receipt` example retries and leaves one virtual reservation. |
| Can a successful run give a wrong answer? | The [scorer](src/agent_trace/evaluation.py) checks [independent expectations](src/agent_trace/fixtures/golden.jsonl). The `wrong-answer` control finishes successfully while failing its task goal. |

## Geometry-Constrained Engineering Agent

[Five opt-in experiments and live CPU verification](experiments/geometry/README.md) · [Inspect the drum in 3D](https://jorgescu.github.io/instruments/mechanical/)

The policy grants one read-only tool. The recorded contradiction ends in missing_evidence. A revision succeeds only after a second measurement.

## Architecture and boundaries

The [fixture catalogue](src/agent_trace/catalog.py) supplies the task, tool grants and budget. A [rule-based provider](src/agent_trace/adapters.py) proposes the next action. The executor checks it and invokes a [typed tool](src/agent_trace/tools.py). Each decision records its parent in SQLite. The [viewer](src/agent_trace/view.py) verifies the recorded chain and the [trace adapter](adapters/trace-v1/index.ts) maps it into a shared event format.

The synthetic calendar and file store are scoped to a run. Repeating a given seed makes the event sequence reproducible. Timing, span IDs and physical run IDs may differ. The hash chain detects accidental drift. Anyone with full database write access could recompute it. This scope leaves live-model behavior, real external effects and provider cost unmeasured. [Execution model](docs/execution-model.md) · [Threat model](docs/threat-model.md) · [Telemetry](docs/telemetry.md)

## Reproduce the evaluation

In the same activated shell, run the tests and the fixed matrix of 26 scenarios across seeds 12–19.

```sh
python -m pytest -q
python -m agent_trace.cli eval --suite golden --seeds 12,13,14,15,16,17,18,19 --out proof/results.json --recordings proof/traces.json
```

The 208 trials matched all 208 expected outcomes. Of the 88 runs that reached `SUCCEEDED`, 80 achieved the independent task goal. The other eight exercised the deliberately incorrect answer, once per seed. The two synthetic worlds depend on seed parity. These counts describe the fixed test matrix. [Results by scenario](docs/evaluations.md) · [Local operation](docs/operations.md) · [Workflow definition](.github/workflows/ci.yml)

## Contributing and provenance

For a new scenario, add a synthetic task and its independent golden expectation, then run the checks above. The diagram and recorded viewer trace a corpus-read fixture. Their [source revisions, asset hashes and usage scope](docs/walkthrough.md#provenance) are recorded alongside the walkthrough. The project has no outbound open-source licence. [Dependency notices](docs/dependencies.md)

## Verification

Replay is repeatable and side effects stay within the run budget. [Verification commands, release controls and evidence boundaries](docs/ci-and-supply-chain.md). Hosted CI status awaits a run on the intended repository.

[Reproduce the benchmark and inspect its raw output](benchmarks/README.md).


## Public snapshot provenance

This source snapshot is based on archived development revision `82e1f9fb77b8fd7123e0a89d02510807013d17ac`. The archived revision and historical tags cited above may not be reachable from the new public repository. Historical test and benchmark figures describe the recorded environment; hosted CI must be checked independently. No outbound open-source license has been assigned.

### A rejected geometric proposal

[Execute the deterministic example](https://jorgescu.github.io/work/geometry-lab/?case=agent)
or run `uv run --frozen python adapters/geometry/audit.py adapters/geometry/ledger.json`.
This sidecar reuses Plan and the default call budget. It checks continuity,
the offset permission, artifact checksum and an independent analytic veto.
It cannot authenticate an external trace. Geometry parameters and artifacts
stay outside the content-free runtime ledger. No new privileged tools or
model evaluations are enabled.

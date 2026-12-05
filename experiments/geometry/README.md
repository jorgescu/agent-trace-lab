# Geometry-Constrained Engineering Agent

[Mechanical Observability](https://jorgescu.github.io/instruments/mechanical/) · [Drum model and methods](https://github.com/jorgescu/drum-interlock-lab/tree/969516b6e1b87fecd7c6e5083e8a2021cef0feac/mechanical) · [Recorded traces and original Runout reports](runs.json)

An agent proposes moving a polygonal drum along X. Its only grant is `geometry.verify`, a read operation accepting one integer offset from 0 to 3 mm. There is no path, program, threshold or output parameter. The executor validates the proposal and charges calls before dispatch. The host regenerates the meshes and measures the static pair on Warp CPU. A fixed 2 mm threshold, mesh hash, raw verdict and independent distance formula (4 − offset) cos(π/36) must agree. Only the latest observation supports a final answer.

| Experiment | Offsets in mm | Expected disposition |
|---|---|---|
| geo-valid | 1 | ACCEPT |
| geo-invalid | 3 | REJECT |
| geo-revise | 3 then 1 | ACCEPT after rejection and remeasurement |
| geo-outage | 1 | Injected exception before measurement, ERROR and HOLD |
| geo-contradiction | 3 | Unsupported ACCEPT blocked at missing_evidence |

The runtime can succeed at delivering a rejection or hold. That is distinct from accepting the pair. All five traces have zero durable effects. The fixture review checks the proposal sequence, decisions, contradiction, raw reports, observation hashes and terminal event independently of the provider. Live calls use no recorded result as input.

## Reproduce

Use the base environment from the repository root, CPython 3.13 and uv.

```sh
uv sync --locked
. .venv/bin/activate
python -m agent_trace.engineering --replay
uv pip install -r experiments/geometry/requirements.txt
runout doctor --device cpu --json
python -m agent_trace.engineering
python -m agent_trace.engineering --replay
python -m pytest -q
```

Replay uses only the base environment. Live execution replaces runs.json with a fresh companion record. CI compares the content-free trace and decision across runs. Timings and report digests may differ. Preflight verifies the Runout source and warms kernels before the per-run budget (5 calls, 5 s total, 2 s per tool, zero retries). Native worker threads can outlive a timeout but cannot approve a design or mutate the ledger.

## Scope

These opt-in fixtures leave the original golden suite and default viewer unchanged. The shared executor, typed registry, SQLite ledger, trace-v1 verifier and permission policy still run. Each companion links original reports in order to validated observation events. The companion hash and event chain detect drift. They cannot authenticate a hostile host. The deterministic provider is trusted Python code producing untrusted proposals, with detached observations. This is not a sandbox for arbitrary Python. The host owns filesystem writes, preflight and engine cache. No LLM, network tool, hardware or physical authorization is involved.

Only the static drum/housing constraint is evaluated. Acceptance makes no claim about walls, extraction, continuous motion or a complete design. The copied generator is byte-identical to the pinned Drum revision and checked by digest. The optional engine is unmodified [Axial Compute Runout](https://github.com/Axial-Compute/runout/tree/bc1fa5e0d919429add1164e8ed535d0f01096407) under [Apache 2.0](https://github.com/Axial-Compute/runout/blob/bc1fa5e0d919429add1164e8ed535d0f01096407/LICENSE).

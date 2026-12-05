# Execution model

Each run starts with a host-selected task and a fresh synthetic world. The executor checks the proposed tool against the task's grant, validates the arguments and requires a previously observed target for writes. The output must match the tool's strict schema before it becomes an observation. A final answer needs an observation of the right type. The golden evaluator also checks its exact value.

| Task | Read | Write | Synthetic item |
| --- | --- | --- | --- |
| Look up a retention rule | corpus.read | none | D7 or D14 |
| Reserve a calendar slot | calendar.list | calendar.reserve | S1 or S2 |
| Label a virtual file | file.list | file.label | F1 or F2 |

The state machine moves from PENDING to RUNNING or CANCELLED. A permitted tool enters WAITING_TOOL, then resumes RUNNING on a validated observation. SUCCEEDED, FAILED, CANCELLED and BUDGET_EXCEEDED terminate the run. Each model proposal and each tool dispatch consumes one call. A model proposal additionally consumes four synthetic tokens. Wall-clock and per-tool deadlines use the monotonic event loop clock. Cooperative cancellation interrupts a suspended provider or tool. External task cancellation propagates after the terminal event is recorded. An arbitrary blocking third-party extension could exceed cooperative deadlines and is outside this boundary.

The operation key hashes the registered tool and synthetic target. SQLite enforces uniqueness per run and records the effect before a tool can acknowledge it. When a receipt goes missing, retrying returns the existing receipt. A failure after a commit leaves the effect visible to the evaluator. Different runs have separate synthetic worlds and keys.

The `Provider` protocol in `contracts.py` accepts a case, validated observations and an attempt number. The executor accepts an explicitly injected provider in Python. CLI and HTTP expose only the offline provider. Any future live adapter would require a separate privacy, cost and isolation decision.

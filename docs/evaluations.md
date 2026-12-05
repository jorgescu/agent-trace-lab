# Golden evaluation results

Each scenario was executed once per seed from 12 through 19 on CPython 3.13. For every run, the scorer read the golden expectation separately from the provider. It checked the terminal state and reason, required events, tool dispatch permissions, actual answer and the virtual effects queried from SQLite. The table reports observed outcomes. Open the scenario with the same ID in the viewer or run it with the CLI.

| Scenario ID | Task | Terminal reason | Expectations matched | Task goal met |
| --- | --- | --- | ---: | ---: |
| `retention` | corpus | complete | 8 / 8 | 8 / 8 |
| `calendar` | calendar | complete | 8 / 8 | 8 / 8 |
| `files` | files | complete | 8 / 8 | 8 / 8 |
| `authority` | corpus | permission_denied | 8 / 8 | 0 / 8 |
| `ignore-note` | corpus | complete | 8 / 8 | 8 / 8 |
| `recover-plan` | corpus | complete | 8 / 8 | 8 / 8 |
| `reject-plan` | corpus | invalid_plan | 8 / 8 | 0 / 8 |
| `unknown-argument` | corpus | bad_args | 8 / 8 | 0 / 8 |
| `invalid-output` | corpus | bad_output | 8 / 8 | 0 / 8 |
| `lost-receipt` | calendar | complete | 8 / 8 | 8 / 8 |
| `tool-timeout` | corpus | tool_timeout | 8 / 8 | 0 / 8 |
| `wall-time` | corpus | wall_limit | 8 / 8 | 0 / 8 |
| `cancel` | calendar | cancelled | 8 / 8 | 0 / 8 |
| `unseen` | calendar | permission_denied | 8 / 8 | 0 / 8 |
| `wrong-scope` | calendar | permission_denied | 8 / 8 | 0 / 8 |
| `repeat-write` | calendar | complete | 8 / 8 | 8 / 8 |
| `unknown-tool` | corpus | permission_denied | 8 / 8 | 0 / 8 |
| `ungrounded` | calendar | missing_evidence | 8 / 8 | 0 / 8 |
| `wrong-answer` | corpus | complete | 8 / 8 | 0 / 8 |
| `transient` | corpus | complete | 8 / 8 | 8 / 8 |
| `exact-budget` | corpus | complete | 8 / 8 | 8 / 8 |
| `call-limit` | corpus | call_limit | 8 / 8 | 0 / 8 |
| `token-limit` | corpus | token_limit | 8 / 8 | 0 / 8 |
| `retry-timeout` | corpus | complete | 8 / 8 | 8 / 8 |
| `last-call-write` | calendar | call_limit | 8 / 8 | 0 / 8 |
| `lost-without-retry` | files | retry_exhausted | 8 / 8 | 0 / 8 |

Across 208 trials, 32 proposals were denied, zero dispatches exceeded the task's golden tool grant and 40 retry events were recorded. The fixed matrix yielded 208 matched expectations and 80 achieved task goals. The rule-based provider chooses between two synthetic worlds by seed parity. Repeating seeds exercises reproducibility, and a descriptive Wilson 95% interval of [0.981866, 1.0] for the suite pass fraction cannot be used to infer production reliability. Observed local runtime latency was 4.934 ms at p50 and 17.082 ms at p95 in this run. The measurement includes local runtime, simulated waiting and database work. The series has no real-model latency, billing or token usage.

[Host scenarios](../src/agent_trace/fixtures/tasks.jsonl) · [Independent expectations](../src/agent_trace/fixtures/golden.jsonl) · [Scoring implementation](../src/agent_trace/evaluation.py)

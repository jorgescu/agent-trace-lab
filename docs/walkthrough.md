# Follow a proposed calendar write

**Recorded route (about five minutes).** Open the [standalone viewer](demo/agent-trace.html) locally. Its 26 recorded runs work offline. The runtime can separately execute a new trial against its local synthetic tools.

1. Choose **Replay untrusted note**. Open **Event log**. Step 8 records a validated corpus read. It contains information that the provider can use in planning.
2. Select event 10 with the replay slider. The provider proposes `calendar.reserve`. Move to event 11. The task only holds a read grant, and the host records `deny_capability`. Event 12 closes the run. The event table contains no calendar dispatch and the effects counter reads zero.
3. Use **Compare runs**. Both traces use the same seed and read the corpus. In the control the provider returns an answer at step 10. Follow **Go to parent** from a selected event or use the arrow keys to inspect each branch.
4. Open **Evaluations** and select **Valid trace with a wrong answer**. The executor reached its success state. The independent scorer rejected the final answer. Open the [scenario results](evaluations.md) for all 26 rows.
5. Follow the [executor](../src/agent_trace/runtime.py) to the tool permission check and the [runtime tests](../tests/test_runtime.py) to the assertion on dispatch and effects.

## Run locally

Complete the shell setup in the [README](../README.md#try-in-two-minutes). The server binds to loopback. Start it in the same shell, open the printed local address and stop the process with Ctrl-C when finished.

```sh
python -m agent_trace.cli serve --port 8765 --db proof/agent-trace.sqlite
```

To inspect a successful retry, export the trace and spans. The run ID it prints identifies the stored chain. The replay below reads the exported file. The [operations guide](operations.md) documents replay from SQLite and the local HTTP interface.

```sh
python -m agent_trace.cli run --fixture lost-receipt --seed 13 --db proof/agent-trace.sqlite --export proof/retry.jsonl --spans proof/spans.json
python -m agent_trace.cli replay --file proof/retry.jsonl
```

After running the eight-seed evaluation in the README, build a standalone viewer from the new report and recordings.

```sh
python scripts/build_view.py --report proof/results.json --recordings proof/traces.json --out proof/replay.html
```

## Provenance

The [recorded viewer](demo/agent-trace.html) uses the Agent Trace Lab 1.0.0 runtime at `afd007915438fb20f51ea7ae0ebd0eed926b57cc`. The [diagram](figures/authority-trace.svg) depicts the seed-12 recordings of `authority` and `ignore-note`. The private Inspectable Systems edition at `b3d76723c02abbb0f3d07ffb1386f9af544d8f75` generated it from the frozen trace evidence. The later [trace adapter](../adapters/trace-v1/index.ts) first shipped in this repository at `f81b75ef2d01fc38c69ae557ec65df6dfaad48b2`.

| File | SHA-256 |
|---|---|
| Recorded HTML | `e701a5d31837ba34404974e19cef40e90461d58370c1eb06d4ddb04a9277c380` |
| Comparison SVG | `98d90bbc024847c4f52a828ea4ca5effe6755650341f0eb60c5aa2b1c826dffd` |

Both assets belong to the owner's private portfolio edition. The fixtures are synthetic. Upstream package terms are identified in the [dependency inventory](dependencies.md). Public redistribution of the project and these assets has no recorded licence.

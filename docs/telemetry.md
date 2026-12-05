# Local telemetry

Every run opens an OpenTelemetry SDK root span named `invoke_agent`. Model decisions produce `chat` child spans and tool attempts produce `execute_tool` children. The per-run tracer has an in-memory exporter and explicit local sampling. Each run starts a new trace context. `--spans` writes a local projection with actual span and parent IDs and duration in nanoseconds. The projection omits input, output, argument values and exception text.

The lab sets `gen_ai.operation.name`, `gen_ai.provider.name` and the registered `gen_ai.tool.name` where applicable. The provider name `lab.fake` is local. `lab.simulated_tokens` is a synthetic counter; billing cost stays null. No OTLP endpoint is configured. The causal event chain is independent of SDK timestamps and span IDs. It includes the fixture, seed and budgets in its initial digest and records the parent sequence number for each attributed decision.

The event store and exported recordings use the same whitelist. A redaction test injected a canary into a provider observation and inspected persisted pages, a database dump, the event trace and span projections. These tests cover the bundled paths and fixtures. Raw provider content should never be added as span events or exception messages.

[OpenTelemetry GenAI attribute registry](https://opentelemetry.io/docs/specs/semconv/registry/attributes/gen-ai/) · [Python 3.13 task cancellation](https://docs.python.org/3.13/library/asyncio-task.html)

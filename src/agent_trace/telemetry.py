"""Local SDK spans. No global provider, content capture or network exporter."""

from contextlib import contextmanager

from opentelemetry.context import Context
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON


class Telemetry:
    def __init__(self):
        self.provider = TracerProvider(shutdown_on_exit=False, sampler=ALWAYS_ON)
        self.sink = InMemorySpanExporter()
        self.provider.add_span_processor(SimpleSpanProcessor(self.sink))
        self.tracer = self.provider.get_tracer("agent_trace.lab", "1.0")

    @contextmanager
    def span(self, operation, tool=None):
        attrs = {
            "gen_ai.operation.name": operation,
            "gen_ai.provider.name": "lab.fake",
            "lab.content": "redacted",
        }
        if tool:
            attrs["gen_ai.tool.name"] = tool
        with self.tracer.start_as_current_span(
            operation,
            context=Context() if operation == "invoke_agent" else None,
            attributes=attrs,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            yield span

    def records(self):
        return [
            {
                "operation": s.name,
                "trace_id": format(s.context.trace_id, "032x"),
                "span_id": format(s.context.span_id, "016x"),
                "parent_id": format(s.parent.span_id, "016x") if s.parent else None,
                "duration_ns": s.end_time - s.start_time,
                "attributes": dict(s.attributes),
            }
            for s in self.sink.get_finished_spans()
        ]

    def close(self):
        self.provider.shutdown()

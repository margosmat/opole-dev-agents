from collections import OrderedDict
from threading import RLock
from time import time_ns

from opentelemetry.sdk.trace import SpanProcessor
from opentelemetry.trace import StatusCode


class LiveTraceProcessor(SpanProcessor):
    """Retain recent active and completed spans for the local execution view."""

    def __init__(self, capacity: int = 4096):
        self.capacity = capacity
        self.spans = OrderedDict()
        self.lock = RLock()
        self.closed = False

    def on_start(self, span, parent_context=None):
        with self.lock:
            if not self.closed:
                self.spans[span.context.span_id] = span
                while len(self.spans) > self.capacity:
                    self.spans.popitem(last=False)

    def on_end(self, span):
        with self.lock:
            if not self.closed and span.context.span_id in self.spans:
                self.spans[span.context.span_id] = span

    def shutdown(self):
        with self.lock:
            self.closed = True
            self.spans.clear()

    def force_flush(self, timeout_millis=30000):
        return True

    def for_session(self, session_id: str) -> list[dict]:
        now = time_ns()
        with self.lock:
            spans = list(self.spans.values())
            trace_ids = {
                span.context.trace_id for span in spans
                if (span.attributes or {}).get("gen_ai.conversation.id") == session_id
                or (span.attributes or {}).get("gcp.vertex.agent.session_id") == session_id
            }
            result = []
            for span in spans:
                if span.context.trace_id not in trace_ids:
                    continue
                attributes = dict(span.attributes or {})
                if not (
                    span.name.startswith(("invoke_", "generate_content"))
                    or span.name == "basal.decide"
                    or attributes.get("gen_ai.operation.name") in {"execute_tool", "chat"}
                ):
                    continue
                ended = span.end_time
                result.append({
                    "id": format(span.context.span_id, "016x"),
                    "trace_id": format(span.context.trace_id, "032x"),
                    "parent_id": format(span.parent.span_id, "016x") if span.parent else None,
                    "name": span.name,
                    "start_time": span.start_time / 1_000_000,
                    "duration_ms": ((ended or now) - span.start_time) / 1_000_000,
                    "status": "running" if ended is None else (
                        "error" if span.status.status_code == StatusCode.ERROR else "ok"
                    ),
                    "attributes": attributes,
                })
        return sorted(result, key=lambda span: span["start_time"])

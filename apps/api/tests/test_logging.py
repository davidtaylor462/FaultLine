import json
import logging

from opentelemetry.sdk.trace import TracerProvider

from app.core.logging import JsonFormatter


def _format(msg: str) -> dict:
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, msg, (), None)
    return json.loads(JsonFormatter().format(rec))


def test_log_line_carries_trace_and_span_ids() -> None:
    tracer = TracerProvider().get_tracer("test")
    with tracer.start_as_current_span("op") as span:
        out = _format("hello")
        ctx = span.get_span_context()
    assert out["trace_id"] == format(ctx.trace_id, "032x")
    assert out["span_id"] == format(ctx.span_id, "016x")
    assert out["message"] == "hello"


def test_log_line_without_span_has_null_ids() -> None:
    out = _format("no span")
    assert out["trace_id"] is None and out["span_id"] is None

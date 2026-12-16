"""OpenTelemetry-compatible spans written to JSONL, one finished span per line. No collector needed.

Each line uses the OTLP/JSON span fields (traceId, spanId, parentSpanId, name, start/end time in
unix nanoseconds, attributes as typed key/value pairs, status). `to_otlp()` wraps lines into an
OTLP export request that a collector accepts. LLM and tool spans use the gen_ai.* semantic
convention names. Lines are flushed as each span ends, so a killed process keeps every span it
finished; the trace id is stored with the run, so a resumed run continues the same trace.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


def _attr(key: str, value: Any) -> dict:
    if isinstance(value, bool):
        typed = {"boolValue": value}
    elif isinstance(value, int):
        typed = {"intValue": str(value)}
    elif isinstance(value, float):
        typed = {"doubleValue": value}
    else:
        typed = {"stringValue": str(value)}
    return {"key": key, "value": typed}


class Span:
    def __init__(self, name: str, trace_id: str, parent: str | None, attrs: dict):
        self.name, self.trace_id, self.parent = name, trace_id, parent
        self.span_id = secrets.token_hex(8)
        self.attrs = dict(attrs)
        self.start = time.time_ns()
        self.error: str | None = None

    def set(self, key: str, value: Any) -> None:
        self.attrs[key] = value

    def to_json(self, end: int) -> dict:
        span = {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "name": self.name,
            "kind": 1,
            "startTimeUnixNano": str(self.start),
            "endTimeUnixNano": str(end),
            "attributes": [_attr(k, v) for k, v in self.attrs.items() if v is not None],
            "status": {"code": 2, "message": self.error} if self.error else {"code": 1},
        }
        if self.parent:
            span["parentSpanId"] = self.parent
        return span


class Tracer:
    def __init__(self, path: str | Path, trace_id: str | None = None, root_parent: str | None = None):
        self.path = Path(path)
        self.trace_id = trace_id or secrets.token_hex(16)
        self._local = threading.local()
        self._root_parent = root_parent
        self._lock = threading.Lock()

    def _stack(self) -> list[Span]:
        if not hasattr(self._local, "stack"):
            self._local.stack = []
        return self._local.stack

    @contextmanager
    def span(self, name: str, attrs: dict | None = None) -> Iterator[Span]:
        stack = self._stack()
        parent = stack[-1].span_id if stack else self._root_parent
        span = Span(name, self.trace_id, parent, attrs or {})
        stack.append(span)
        try:
            yield span
        except Exception as exc:
            span.error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            stack.pop()
            line = json.dumps(span.to_json(time.time_ns()))
            with self._lock, open(self.path, "a") as fh:
                fh.write(line + "\n")
                fh.flush()
                os.fsync(fh.fileno())


class NullTracer:
    trace_id = None

    @contextmanager
    def span(self, name: str, attrs: dict | None = None) -> Iterator[Span]:
        yield Span(name, "0" * 32, None, attrs or {})


def read_spans(path: str | Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def attr(span: dict, key: str) -> Any:
    for item in span.get("attributes", []):
        if item["key"] == key:
            ((kind, value),) = item["value"].items()
            return int(value) if kind == "intValue" else value
    return None


def to_otlp(spans: list[dict], service: str = "longhaul") -> dict:
    """An OTLP/JSON ExportTraceServiceRequest holding the spans."""
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [_attr("service.name", service)]},
                "scopeSpans": [{"scope": {"name": "longhaul"}, "spans": spans}],
            }
        ]
    }

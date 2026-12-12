"""A tiny decorator SDK that records GenAI spans and exports them as OTLP/JSON.

Standard library only, so an app can copy this one file. It is not the
OpenTelemetry SDK: there is no sampling, batching across traces or context
propagation over the network. A trace is exported when its root span ends.

    rec = Recorder("my-app", endpoint="http://127.0.0.1:4318")

    @rec.retrieval()
    def search(query): return [{"id": "a.py:1-9", "score": 3.2, "text": "..."}]

    @rec.chat(model="qwen2.5:1.5b", provider="ollama")
    def ask_model(messages): return client.chat(...)

    with rec.span("ask", question=q):
        answer = ask_model(build_messages(q, search(q)))
"""

from __future__ import annotations

import contextvars
import functools
import json
import os
import secrets
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional

_current: contextvars.ContextVar[Optional[Span]] = contextvars.ContextVar("flight_recorder_span", default=None)

KIND_INTERNAL, KIND_CLIENT = 1, 3


def _value(v: Any) -> Dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, (list, tuple)) and all(isinstance(x, str) for x in v):
        return {"arrayValue": {"values": [{"stringValue": x} for x in v]}}
    if isinstance(v, (list, tuple, dict)):
        return {"stringValue": json.dumps(v)}
    return {"stringValue": str(v)}


def semconv_messages(messages: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """{role, content} chat messages in the GenAI `parts` shape."""
    return [{"role": m["role"], "parts": [{"type": "text", "content": m.get("content", "")}]} for m in messages]


class Span:
    def __init__(self, recorder: Recorder, name: str, kind: int, attrs: Dict[str, Any]):
        parent = _current.get()
        self.recorder = recorder
        self.parent = parent
        self.trace_id = parent.trace_id if parent else secrets.token_hex(16)
        self.span_id = secrets.token_hex(8)
        self.name = name
        self.kind = kind
        self.attrs = dict(attrs)
        self.status = (0, "")
        self.start_ns = time.time_ns()
        self.end_ns = 0
        self.children: List[Span] = []
        self._token = None

    def set(self, key: str, value: Any) -> Span:
        if value is not None:
            self.attrs[key] = value
        return self

    def set_input_messages(self, messages: List[Dict[str, str]]) -> Span:
        return self.set("gen_ai.input.messages", semconv_messages(messages))

    def set_output_text(self, text: str, finish_reason: str = "stop") -> Span:
        msg = semconv_messages([{"role": "assistant", "content": text}])[0]
        msg["finish_reason"] = finish_reason
        return self.set("gen_ai.output.messages", [msg])

    def set_usage(self, input_tokens: Optional[int] = None, output_tokens: Optional[int] = None) -> Span:
        self.set("gen_ai.usage.input_tokens", input_tokens)
        return self.set("gen_ai.usage.output_tokens", output_tokens)

    def set_documents(self, docs: List[Dict[str, Any]], query: Optional[str] = None) -> Span:
        self.set("gen_ai.retrieval.query.text", query)
        return self.set("gen_ai.retrieval.documents", docs)

    def error(self, exc: BaseException) -> None:
        self.status = (2, "%s: %s" % (type(exc).__name__, exc))
        self.attrs["error.type"] = type(exc).__name__

    def __enter__(self) -> Span:
        self._token = _current.set(self)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc is not None:
            self.error(exc)
        self.end_ns = time.time_ns()
        _current.reset(self._token)
        if self.parent is not None:
            self.parent.children.append(self)
        else:
            self.recorder.export(self)

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def otlp(self) -> Dict[str, Any]:
        out = {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "name": self.name,
            "kind": self.kind,
            "startTimeUnixNano": str(self.start_ns),
            "endTimeUnixNano": str(self.end_ns),
            "attributes": [{"key": k, "value": _value(v)} for k, v in self.attrs.items()],
            "status": {"code": self.status[0], "message": self.status[1]},
        }
        if self.parent is not None:
            out["parentSpanId"] = self.parent.span_id
        return out


class Recorder:
    """Records spans for one service. Give it an endpoint, a file, or both (or neither, to keep them in memory)."""

    def __init__(self, service: str, endpoint: Optional[str] = None, file: Optional[str] = None):
        self.service = service
        self.endpoint = endpoint if endpoint is not None else os.environ.get("FLIGHT_RECORDER_ENDPOINT")
        self.file = file
        self.exported: List[Dict[str, Any]] = []
        self.errors: List[str] = []

    def request(self, root: Span) -> Dict[str, Any]:
        resource = {"attributes": [{"key": "service.name", "value": {"stringValue": self.service}}]}
        scope = {"name": "flight_recorder.sdk", "version": "0.1.0"}
        spans = [s.otlp() for s in root.walk()]
        return {"resourceSpans": [{"resource": resource, "scopeSpans": [{"scope": scope, "spans": spans}]}]}

    def export(self, root: Span) -> None:
        req = self.request(root)
        self.exported.append(req)
        if self.file:
            with open(self.file, "a", encoding="utf-8") as f:
                f.write(json.dumps(req) + "\n")
        if self.endpoint:
            url = self.endpoint.rstrip("/") + "/v1/traces"
            data = json.dumps(req).encode()
            post = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(post, timeout=5):  # nosec B310 - user-configured collector
                    pass
            except OSError as e:  # never break the app because the recorder is down
                self.errors.append(str(e))

    def span(self, name: str, operation: Optional[str] = None, kind: int = KIND_INTERNAL, **attrs: Any) -> _SpanFactory:
        if operation:
            attrs["gen_ai.operation.name"] = operation
        return _SpanFactory(self, name, kind, attrs)

    def chat(self, model: str, provider: str = "ollama", **params: Any) -> Callable:
        """Decorate fn(messages, ...) -> str | {"text", "input_tokens", "output_tokens"}."""

        def wrap(fn: Callable) -> Callable:
            @functools.wraps(fn)
            def inner(messages, *args, **kwargs):
                attrs = {
                    "gen_ai.operation.name": "chat",
                    "gen_ai.provider.name": provider,
                    "gen_ai.request.model": model,
                }
                for k, v in params.items():
                    attrs["gen_ai.request." + k] = v
                with Span(self, "chat " + model, KIND_CLIENT, attrs) as s:
                    s.set_input_messages(messages)
                    out = fn(messages, *args, **kwargs)
                    if isinstance(out, dict):
                        s.set_output_text(out.get("text", ""))
                        s.set_usage(out.get("input_tokens"), out.get("output_tokens"))
                        s.set("gen_ai.response.model", out.get("model"))
                    else:
                        s.set_output_text(str(out))
                    return out

            return inner

        return wrap

    def retrieval(self, name: str = "retrieve") -> Callable:
        """Decorate fn(query, ...) -> [{"id", "score", "text"}, ...]."""

        def wrap(fn: Callable) -> Callable:
            @functools.wraps(fn)
            def inner(query, *args, **kwargs):
                with Span(self, name, KIND_INTERNAL, {"gen_ai.operation.name": "retrieval"}) as s:
                    docs = fn(query, *args, **kwargs)
                    s.set_documents(list(docs), query=str(query))
                    return docs

            return inner

        return wrap


class _SpanFactory:
    """`rec.span(...)` works as `with rec.span(...) as s:` and as `@rec.span(...)`."""

    def __init__(self, recorder: Recorder, name: str, kind: int, attrs: Dict[str, Any]):
        self.args = (recorder, name, kind, attrs)
        self._span: Optional[Span] = None

    def __enter__(self) -> Span:
        self._span = Span(*self.args)
        return self._span.__enter__()

    def __exit__(self, *exc) -> None:
        assert self._span is not None
        self._span.__exit__(*exc)

    def __call__(self, fn: Callable) -> Callable:
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            with Span(*self.args):
                return fn(*args, **kwargs)

        return inner

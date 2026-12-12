"""Decode OTLP/HTTP trace exports (JSON or protobuf) into flat span dicts.

Only what the recorder needs is kept: ids as lower-case hex, times in
nanoseconds, the service name from the resource, and attributes as a plain
dict. Both encodings end up in the same shape, so the rest of the code never
sees protobuf.
"""

from __future__ import annotations

import base64
import gzip
import json
from typing import Any, Dict, Iterable, List

SpanDict = Dict[str, Any]


def _hex(value: Any) -> str:
    """OTLP/JSON ids are hex strings; protobuf ids are bytes."""
    if not value:
        return ""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    text = str(value)
    try:
        int(text, 16)
        return text.lower()
    except ValueError:  # some exporters send base64 in JSON
        return base64.b64decode(text).hex()


def _json_value(v: Dict[str, Any]) -> Any:
    if "stringValue" in v:
        return v["stringValue"]
    if "intValue" in v:
        return int(v["intValue"])
    if "doubleValue" in v:
        return float(v["doubleValue"])
    if "boolValue" in v:
        return bool(v["boolValue"])
    if "arrayValue" in v:
        return [_json_value(x) for x in v["arrayValue"].get("values", [])]
    if "kvlistValue" in v:
        return {kv["key"]: _json_value(kv.get("value", {})) for kv in v["kvlistValue"].get("values", [])}
    if "bytesValue" in v:
        return v["bytesValue"]
    return None


def _json_attrs(items: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    return {kv["key"]: _json_value(kv.get("value", {})) for kv in items or []}


def _pb_value(v: Any) -> Any:
    kind = v.WhichOneof("value")
    if kind is None:
        return None
    if kind == "array_value":
        return [_pb_value(x) for x in v.array_value.values]
    if kind == "kvlist_value":
        return {kv.key: _pb_value(kv.value) for kv in v.kvlist_value.values}
    if kind == "bytes_value":
        return base64.b64encode(v.bytes_value).decode()
    return getattr(v, kind)


def _pb_attrs(items: Iterable[Any]) -> Dict[str, Any]:
    return {kv.key: _pb_value(kv.value) for kv in items}


def _span(trace_id, span_id, parent_id, name, kind, start, end, attrs, status_code, status_message, service, scope):
    return {
        "trace_id": trace_id,
        "span_id": span_id,
        "parent_id": parent_id or None,
        "name": name,
        "kind": int(kind or 0),
        "start_ns": int(start or 0),
        "end_ns": int(end or 0),
        "attributes": attrs,
        "status_code": int(status_code or 0),
        "status_message": status_message or "",
        "service": service,
        "scope": scope,
    }


def decode_json(doc: Dict[str, Any]) -> List[SpanDict]:
    out: List[SpanDict] = []
    for rs in doc.get("resourceSpans", []):
        res = _json_attrs(rs.get("resource", {}).get("attributes", []))
        service = str(res.get("service.name", "unknown"))
        for ss in rs.get("scopeSpans", []) or rs.get("instrumentationLibrarySpans", []):
            scope = (ss.get("scope") or {}).get("name", "")
            for s in ss.get("spans", []):
                status = s.get("status") or {}
                out.append(
                    _span(
                        _hex(s.get("traceId")),
                        _hex(s.get("spanId")),
                        _hex(s.get("parentSpanId")),
                        s.get("name", ""),
                        s.get("kind", 0),
                        s.get("startTimeUnixNano"),
                        s.get("endTimeUnixNano"),
                        _json_attrs(s.get("attributes", [])),
                        status.get("code", 0),
                        status.get("message", ""),
                        service,
                        scope,
                    )
                )
    return out


def decode_protobuf(body: bytes) -> List[SpanDict]:
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    req = ExportTraceServiceRequest()
    req.ParseFromString(body)
    out: List[SpanDict] = []
    for rs in req.resource_spans:
        res = _pb_attrs(rs.resource.attributes)
        service = str(res.get("service.name", "unknown"))
        for ss in rs.scope_spans:
            for s in ss.spans:
                out.append(
                    _span(
                        _hex(s.trace_id),
                        _hex(s.span_id),
                        _hex(s.parent_span_id),
                        s.name,
                        s.kind,
                        s.start_time_unix_nano,
                        s.end_time_unix_nano,
                        _pb_attrs(s.attributes),
                        s.status.code,
                        s.status.message,
                        service,
                        ss.scope.name,
                    )
                )
    return out


def decode(body: bytes, content_type: str = "", content_encoding: str = "") -> List[SpanDict]:
    """Decode one OTLP/HTTP request body, choosing the encoding from its headers."""
    if content_encoding.lower() == "gzip" or body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    if "json" in content_type.lower():
        return decode_json(json.loads(body))
    if "protobuf" in content_type.lower():
        return decode_protobuf(body)
    stripped = body.lstrip()
    if stripped[:1] == b"{":
        return decode_json(json.loads(body))
    return decode_protobuf(body)


def decode_file(path: str) -> List[SpanDict]:
    """A fixture file: OTLP JSON, JSON lines of OTLP requests, or one protobuf request (.pb)."""
    with open(path, "rb") as f:
        data = f.read()
    if path.endswith(".pb"):
        return decode_protobuf(data)
    if path.endswith(".jsonl"):
        spans: List[SpanDict] = []
        for line in data.decode().splitlines():
            if line.strip():
                spans.extend(decode_json(json.loads(line)))
        return spans
    return decode(data, "application/json")

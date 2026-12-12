import base64
import gzip
import json

from conftest import GATEWAY, LRA
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from flight_recorder import otlp


def test_json_fixture_decodes_with_tree():
    spans = otlp.decode_file(str(LRA))
    roots = [s for s in spans if s["parent_id"] is None]
    assert len(roots) == 3
    assert {s["name"] for s in spans} >= {"lra.ask", "retrieve bm25"}
    assert all(s["service"] == "local-repo-assistant" for s in spans)
    assert all(len(s["trace_id"]) == 32 and len(s["span_id"]) == 16 for s in spans)
    chat = next(s for s in spans if s["name"].startswith("chat "))
    assert chat["attributes"]["gen_ai.operation.name"] == "chat"
    assert chat["end_ns"] > chat["start_ns"]


def test_protobuf_fixture_from_llm_gateway():
    spans = otlp.decode_file(str(GATEWAY[0]))
    by_name = {s["name"]: s for s in spans}
    assert set(by_name) == {"gateway.chat", "upstream.attempt"}
    assert by_name["upstream.attempt"]["parent_id"] == by_name["gateway.chat"]["span_id"]
    assert by_name["gateway.chat"]["attributes"]["llm.model"] == "fast"
    assert isinstance(by_name["gateway.chat"]["attributes"]["llm.tokens"], int)


def test_decode_picks_encoding_and_handles_gzip():
    raw = GATEWAY[1].read_bytes()
    assert otlp.decode(gzip.compress(raw), "application/x-protobuf", "gzip") == otlp.decode(raw, "")
    doc = json.loads(LRA.read_text().splitlines()[0])
    assert otlp.decode(json.dumps(doc).encode(), "") == otlp.decode_json(doc)


def test_json_value_types_and_base64_ids():
    tid = bytes(range(16))
    doc = {
        "resourceSpans": [
            {
                "resource": {"attributes": []},
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": base64.b64encode(tid).decode(),
                                "spanId": "00f067aa0ba902b7",
                                "name": "x",
                                "attributes": [
                                    {"key": "i", "value": {"intValue": "7"}},
                                    {"key": "d", "value": {"doubleValue": 0.5}},
                                    {"key": "b", "value": {"boolValue": True}},
                                    {"key": "a", "value": {"arrayValue": {"values": [{"stringValue": "p"}]}}},
                                    {"key": "k", "value": {"kvlistValue": {"values": [{"key": "z", "value": {}}]}}},
                                ],
                            }
                        ]
                    }
                ],
            }
        ]
    }
    (s,) = otlp.decode_json(doc)
    assert s["trace_id"] == tid.hex() and s["service"] == "unknown"
    assert s["attributes"] == {"i": 7, "d": 0.5, "b": True, "a": ["p"], "k": {"z": None}}


def test_protobuf_round_trip_of_empty_request():
    assert otlp.decode_protobuf(ExportTraceServiceRequest().SerializeToString()) == []

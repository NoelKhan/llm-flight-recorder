import json

import pytest

from flight_recorder import otlp
from flight_recorder.sdk import Recorder
from flight_recorder.store import Store


def test_nested_spans_export_one_trace(tmp_path):
    out = tmp_path / "t.jsonl"
    rec = Recorder("demo", endpoint="", file=str(out))

    @rec.retrieval()
    def search(q):
        return [{"id": "a.md:1-3", "score": 1.5, "text": "alpha"}, {"id": "b.md:4", "score": 0.5, "text": "beta"}]

    @rec.chat(model="tiny", temperature=0, seed=7)
    def ask(messages):
        return {"text": "It is alpha [1].", "input_tokens": 12, "output_tokens": 4}

    @rec.span("post-process")
    def post(text):
        return text.upper()

    with rec.span("ask", question="q?") as root:
        docs = search("what?")
        ask([{"role": "user", "content": "[1] alpha\n[2] beta\nwhat?"}])
        post("x")
    assert len(docs) == 2
    spans = otlp.decode_file(str(out))
    assert len(spans) == 4 and len({s["trace_id"] for s in spans}) == 1
    assert all(s["parent_id"] == root.span_id for s in spans if s["name"] != "ask")
    chat = next(s for s in spans if s["name"] == "chat tiny")
    assert chat["kind"] == 3
    assert chat["attributes"]["gen_ai.request.seed"] == 7
    assert json.loads(chat["attributes"]["gen_ai.input.messages"])[0]["parts"][0]["type"] == "text"

    store = Store()
    store.add_spans(spans)
    (row,) = store.list_traces()
    assert row["root_name"] == "ask" and row["input_tokens"] == 12 and row["output_tokens"] == 4


def test_errors_mark_the_span_and_propagate():
    rec = Recorder("demo", endpoint="")
    with pytest.raises(ValueError):
        with rec.span("boom", operation="chat"):
            raise ValueError("bad")
    (span,) = rec.exported[0]["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert span["status"]["code"] == 2 and "bad" in span["status"]["message"]


def test_unreachable_endpoint_never_breaks_the_app():
    rec = Recorder("demo", endpoint="http://127.0.0.1:9")
    with rec.span("x", operation="chat"):
        pass
    assert rec.errors and rec.exported


def test_plain_string_chat_return():
    rec = Recorder("demo", endpoint="")

    @rec.chat(model="m")
    def ask(messages):
        return "plain"

    assert ask([{"role": "user", "content": "hi"}]) == "plain"
    (span,) = rec.exported[0]["resourceSpans"][0]["scopeSpans"][0]["spans"]
    attrs = {a["key"]: a["value"] for a in span["attributes"]}
    assert "plain" in attrs["gen_ai.output.messages"]["stringValue"]

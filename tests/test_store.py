from flight_recorder import genai
from flight_recorder.store import Store


def _span(trace, span, parent=None, attrs=None, name="s"):
    return {
        "trace_id": trace,
        "span_id": span,
        "parent_id": parent,
        "name": name,
        "kind": 1,
        "start_ns": 1_000_000,
        "end_ns": 3_000_000,
        "attributes": attrs or {},
        "status_code": 0,
        "status_message": "",
        "service": "svc",
        "scope": "",
    }


def test_lists_genai_traces_from_both_sources(store):
    rows = store.list_traces()
    assert len(rows) == 5
    services = {r["service"] for r in rows}
    assert services == {"local-repo-assistant", "llm-gateway"}
    lra = [r for r in rows if r["service"] == "local-repo-assistant"]
    assert all(r["root_name"] == "lra.ask" for r in lra)
    # One question made lra retry (the model answered with citations only): two chat spans.
    assert sorted(r["spans"] for r in lra) == [3, 3, 4]
    assert all(r["input_tokens"] > 0 and r["output_tokens"] > 0 for r in lra)
    gw = [r for r in rows if r["service"] == "llm-gateway"]
    assert {r["models"] for r in gw} == {"fast", "mistral:7b-instruct"}
    assert all(r["total_tokens"] > 0 for r in gw)


def test_search_and_detail(store, lra_trace_ids):
    assert len(store.list_traces(search="mistral")) == 1
    spans = store.get_trace(lra_trace_ids[0])
    chat = next(s for s in spans if s["operation"] == "chat")
    assert chat["input_messages"][0]["role"] == "system"
    assert chat["output_messages"][0]["role"] == "assistant"
    retrieval = next(s for s in spans if s["operation"] == "retrieval")
    assert len(retrieval["documents"]) == 4 and retrieval["query"]
    assert spans[0]["duration_ms"] > 0


def test_non_genai_traces_are_dropped_but_late_spans_are_kept():
    s = Store()
    res = s.add_spans([_span("a" * 32, "1" * 16), _span("b" * 32, "2" * 16, attrs={"gen_ai.request.model": "m"})])
    assert res == {"accepted": 1, "dropped": 1}
    # A later batch of the same GenAI trace carries a plain child span: it belongs in the waterfall.
    assert s.add_spans([_span("b" * 32, "3" * 16, parent="2" * 16)])["accepted"] == 1
    assert [r["trace_id"] for r in s.list_traces()] == ["b" * 32]
    assert s.list_traces()[0]["spans"] == 2


def test_reingest_is_idempotent(store, lra_trace_ids):
    before = len(store.get_trace(lra_trace_ids[0]))
    from conftest import LRA

    from flight_recorder import otlp

    store.add_spans(otlp.decode_file(str(LRA)))
    assert len(store.get_trace(lra_trace_ids[0])) == before


def test_genai_mapping_variants():
    f = genai.extract(
        {
            "gen_ai.system": "openai",
            "gen_ai.request.model": "m",
            "gen_ai.usage.prompt_tokens": "5",
            "gen_ai.usage.completion_tokens": 2,
            "gen_ai.prompt": "hello",
            "gen_ai.completion": '[{"role": "assistant", "content": "hi [1]"}]',
        }
    )
    assert f["provider"] == "openai" and f["total_tokens"] == 7
    assert f["input_messages"] == [{"role": "user", "content": "hello"}]
    assert genai.output_text(f["output_messages"]) == "hi [1]"
    docs = genai.documents('[{"id": "a"}, "b"]')
    assert genai.cited_ids("see [2] and [1] and [2] and [9]", docs) == ["b", "a"]

import json

import pytest

from flight_recorder import cases, replay, report


@pytest.fixture
def all_cases(store, lra_trace_ids):
    return [cases.build_case(t, store.get_trace(t), "note %d" % i) for i, t in enumerate(lra_trace_ids)]


def test_case_freezes_prompt_documents_and_answer(all_cases):
    c = all_cases[0]
    assert c["case_id"] == "case-" + c["trace_id"][:12]
    assert c["request"]["model"].startswith("hf.co/")
    assert c["request"]["temperature"] is not None and c["request"]["seed"] == 42
    assert c["request"]["messages"][-1]["content"].startswith("Sources:")
    assert len(c["documents"]) >= 1 and c["query"]
    assert c["baseline"]["answer"] and c["baseline"]["latency_ms"] > 0


def test_cases_file_round_trip(tmp_path, all_cases):
    path = str(tmp_path / "c" / "cases.jsonl")
    for c in all_cases:
        cases.append_case(path, c)
    assert [c["case_id"] for c in cases.load_cases(path)] == [c["case_id"] for c in all_cases]
    assert cases.load_cases(path, all_cases[1]["trace_id"][:8])[0] == all_cases[1]
    with pytest.raises(cases.CaseError):
        cases.load_cases(path, "nope")


def test_replay_with_stub_is_deterministic(all_cases):
    a = replay.replay_all(all_cases, "stub")
    b = replay.replay_all(all_cases, "stub")
    assert [r["replay"]["answer"] for r in a["results"]] == [r["replay"]["answer"] for r in b["results"]]
    assert a["temperature"] == 0 and a["results"][0]["replay"]["options"] == {"temperature": 0, "seed": 42}
    assert sum(a["summary"].values()) == 3
    for r in a["results"]:
        assert r["diff"]["answer_changed"] is True
        assert r["diff"]["cited_ids"] == [r["case"]["documents"][0]["id"]]


def _case(answer, cited, latency=100.0, tokens=10):
    docs = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    base = {"answer": answer, "cited_ids": cited, "latency_ms": latency, "output_tokens": tokens}
    return {"documents": docs, "baseline": base}


def test_diff_verdicts():
    c = _case("Opens at 29 C [1].", ["a"])
    same = replay.diff(c, {"answer": "opens at  29 c [1].", "latency_ms": 80.0, "output_tokens": 9})
    assert same["verdict"] == "unchanged" and same["latency_delta_ms"] == -20.0 and same["output_tokens_delta"] == -1
    reworded = replay.diff(c, {"answer": "The vent opens at 29 C [1].", "latency_ms": 100.0})
    assert reworded["verdict"] == "reworded" and 0 < reworded["answer_similarity"] < 1
    moved = replay.diff(c, {"answer": "29 C [1][2].", "latency_ms": None})
    assert moved["verdict"] == "citations changed" and moved["cited_overlap"] == 0.5
    assert moved["cited_added"] == ["b"] and moved["latency_delta_ms"] is None
    assert replay.diff(c, {"answer": "", "error": "down"})["verdict"] == "error"
    none = replay.diff(_case("x", []), {"answer": "y"})
    assert none["cited_overlap"] == 1.0


def test_failed_model_call_is_reported_not_raised(all_cases):
    def broken(messages, options):
        raise replay.ReplayError("Ollama call failed")

    run = replay.replay_all(all_cases[:1], "broken", model=broken)
    assert run["summary"] == {"error": 1} and run["results"][0]["replay"]["error"]


def test_report_html_escapes_and_lists_cases(all_cases):
    all_cases[0]["note"] = "<script>alert(1)</script>"
    run = replay.replay_all(all_cases, "stub")
    html = report.render(run)
    assert html.startswith("<!doctype html>") and "<script>" not in html
    assert all(c["case_id"] in html for c in all_cases)
    assert "cited overlap" in html and "temperature 0, seed 42" in html
    json.dumps(run)  # the JSON next to the report must serialise

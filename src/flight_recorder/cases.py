"""Turn a flagged trace into a regression case and keep cases in a JSONL file.

A case freezes what the model saw (the exact input messages and the retrieved
documents) and what it answered. Replay sends the same messages to another
model, so retrieval differences never leak into the comparison.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from typing import Any, Dict, List, Optional

from . import genai

CHAT_OPS = {"chat", "text_completion", "generate_content"}


class CaseError(Exception):
    pass


def _is_llm(span: Dict[str, Any]) -> bool:
    return span.get("operation") in CHAT_OPS or bool(span.get("input_messages"))


def build_case(trace_id: str, spans: List[Dict[str, Any]], note: str = "") -> Dict[str, Any]:
    if not spans:
        raise CaseError("trace %s not found" % trace_id)
    llm = [s for s in spans if _is_llm(s)]
    if not llm:
        raise CaseError("trace %s has no LLM span with input messages to replay" % trace_id)
    final = llm[-1]  # the call whose answer the user saw
    if not final.get("input_messages"):
        raise CaseError("trace %s: the LLM span has no recorded input messages" % trace_id)
    docs: List[Dict[str, Any]] = []
    query = None
    for s in spans:
        if s.get("documents"):
            docs = s["documents"]
            query = s.get("query") or query
    attrs = final.get("attributes") or {}
    answer = genai.output_text(final.get("output_messages") or [])
    return {
        "case_id": "case-%s" % trace_id[:12],
        "trace_id": trace_id,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "note": note,
        "service": final.get("service"),
        "query": query,
        "request": {
            "model": final.get("request_model") or final.get("response_model"),
            "provider": final.get("provider"),
            "messages": final["input_messages"],
            "temperature": attrs.get("gen_ai.request.temperature"),
            "seed": attrs.get("gen_ai.request.seed"),
        },
        "documents": docs,
        "baseline": {
            "model": final.get("response_model") or final.get("request_model"),
            "answer": answer,
            "cited_ids": genai.cited_ids(answer, docs),
            "latency_ms": final.get("duration_ms"),
            "input_tokens": final.get("input_tokens"),
            "output_tokens": final.get("output_tokens"),
        },
    }


def append_case(path: str, case: Dict[str, Any]) -> None:
    """Add a case, replacing any earlier case of the same trace."""
    cases = [c for c in load_cases(path) if c["case_id"] != case["case_id"]] if os.path.exists(path) else []
    cases.append(case)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(c, sort_keys=True) + "\n")
    os.replace(tmp, path)


def load_cases(path: str, case_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        cases = [json.loads(line) for line in f if line.strip()]
    if case_id:
        cases = [c for c in cases if c["case_id"] == case_id or c["trace_id"].startswith(case_id)]
        if not cases:
            raise CaseError("no case %s in %s" % (case_id, path))
    return cases

"""Replay cases against a model and diff the result on structured signals.

Signals, in order of trust: which documents the answer cites (overlap with the
baseline), whether the answer text changed at all, and the latency and token
deltas. There is no LLM judge: a changed answer with the same citations is
"reworded", and changed citations are what a reviewer should look at first.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from . import genai

DEFAULT_SEED = 42
OLLAMA_URL = os.environ.get("FLIGHT_RECORDER_OLLAMA_URL", "http://127.0.0.1:11434")

ModelFn = Callable[[List[Dict[str, str]], Dict[str, Any]], Dict[str, Any]]


class ReplayError(Exception):
    pass


def stub_model(messages: List[Dict[str, str]], options: Dict[str, Any]) -> Dict[str, Any]:
    """A deterministic stand-in for CI: cites the first source of the prompt."""
    prompt = messages[-1]["content"] if messages else ""
    first = re.search(r"\[(\d+)\]", prompt)
    cite = "[%s]" % first.group(1) if first else ""
    words = len(prompt.split())
    return {
        "text": "Stub answer for a %d-word prompt %s." % (words, cite),
        "input_tokens": words,
        "output_tokens": 8,
    }


def ollama_model(name: str, base_url: str = OLLAMA_URL, timeout: float = 300) -> ModelFn:
    def call(messages, options):
        body = {"model": name, "messages": messages, "stream": False, "options": options}
        req = urllib.request.Request(
            base_url.rstrip("/") + "/api/chat",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - local Ollama URL
                data = json.load(resp)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ReplayError("Ollama call failed for %s: %s" % (name, e)) from e
        return {
            "text": data.get("message", {}).get("content", ""),
            "input_tokens": data.get("prompt_eval_count"),
            "output_tokens": data.get("eval_count"),
        }

    return call


def resolve_model(name: str) -> ModelFn:
    if name == "stub":
        return stub_model
    return ollama_model(name.removeprefix("ollama:"))


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def diff(case: Dict[str, Any], replay: Dict[str, Any]) -> Dict[str, Any]:
    base = case["baseline"]
    docs = case.get("documents") or []
    old_ids = base.get("cited_ids") or []
    new_ids = genai.cited_ids(replay.get("answer", ""), docs)
    union = set(old_ids) | set(new_ids)
    overlap = 1.0 if not union else len(set(old_ids) & set(new_ids)) / len(union)
    changed = _norm(base.get("answer", "")) != _norm(replay.get("answer", ""))
    similarity = difflib.SequenceMatcher(None, _norm(base.get("answer", "")), _norm(replay.get("answer", ""))).ratio()
    lat_old, lat_new = base.get("latency_ms"), replay.get("latency_ms")
    if replay.get("error"):
        verdict = "error"
    elif overlap < 1.0:
        verdict = "citations changed"
    elif changed:
        verdict = "reworded"
    else:
        verdict = "unchanged"
    return {
        "verdict": verdict,
        "cited_overlap": round(overlap, 3),
        "cited_added": [i for i in new_ids if i not in old_ids],
        "cited_removed": [i for i in old_ids if i not in new_ids],
        "cited_ids": new_ids,
        "answer_changed": changed,
        "answer_similarity": round(similarity, 3),
        "latency_delta_ms": None if lat_old is None or lat_new is None else round(lat_new - lat_old, 1),
        "output_tokens_delta": (
            None
            if base.get("output_tokens") is None or replay.get("output_tokens") is None
            else replay["output_tokens"] - base["output_tokens"]
        ),
    }


def replay_case(
    case: Dict[str, Any], model_name: str, model: Optional[ModelFn] = None, seed: int = DEFAULT_SEED
) -> Dict[str, Any]:
    model = model or resolve_model(model_name)
    options = {"temperature": 0, "seed": seed}
    start = time.perf_counter()
    try:
        out = model(case["request"]["messages"], options)
        error = None
    except ReplayError as e:
        out, error = {"text": ""}, str(e)
    result = {
        "model": model_name,
        "options": options,
        "answer": (out.get("text") or "").strip(),
        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
        "input_tokens": out.get("input_tokens"),
        "output_tokens": out.get("output_tokens"),
        "error": error,
    }
    return {"case": case, "replay": result, "diff": diff(case, result)}


def replay_all(
    cases: List[Dict[str, Any]], model_name: str, model: Optional[ModelFn] = None, seed: int = DEFAULT_SEED
) -> Dict[str, Any]:
    model = model or resolve_model(model_name)
    results = [replay_case(c, model_name, model, seed) for c in cases]
    counts: Dict[str, int] = {}
    for r in results:
        counts[r["diff"]["verdict"]] = counts.get(r["diff"]["verdict"], 0) + 1
    return {"model": model_name, "seed": seed, "temperature": 0, "summary": counts, "results": results}

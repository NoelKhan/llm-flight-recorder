"""Map span attributes onto the OpenTelemetry GenAI semantic conventions.

The recorder stores GenAI traces only. A span is a GenAI span when it carries
any `gen_ai.*` attribute, or the older `llm.*` names that some tools
(llm-gateway among them) still emit; a trace is kept when it has one. Retrieved chunks have no
settled convention yet, so the SDK uses `gen_ai.retrieval.documents` (a JSON list of {id, score, text})
and `gen_ai.retrieval.query.text`; see docs/conventions.md.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

CITE = re.compile(r"\[(\d+)\]")


def is_genai(attrs: Dict[str, Any]) -> bool:
    return any(k.startswith(("gen_ai.", "llm.")) for k in attrs)


def _first(attrs: Dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if attrs.get(k) not in (None, ""):
            return attrs[k]
    return None


def _int(v: Any) -> Optional[int]:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _load(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def simple_messages(raw: Any) -> List[Dict[str, str]]:
    """Accept semconv `parts` messages, plain {role, content} messages, or bare text."""
    raw = _load(raw)
    if raw is None:
        return []
    if isinstance(raw, str):
        return [{"role": "user", "content": raw}]
    out = []
    for m in raw if isinstance(raw, list) else [raw]:
        if not isinstance(m, dict):
            out.append({"role": "user", "content": str(m)})
            continue
        content = m.get("content")
        if content is None and isinstance(m.get("parts"), list):
            content = "".join(
                str(p.get("content", "")) for p in m["parts"] if isinstance(p, dict) and p.get("type", "text") == "text"
            )
        out.append({"role": str(m.get("role", "user")), "content": str(content or "")})
    return out


def documents(raw: Any) -> List[Dict[str, Any]]:
    raw = _load(raw)
    if not isinstance(raw, list):
        return []
    docs = []
    for n, d in enumerate(raw, 1):
        if isinstance(d, dict):
            docs.append({"id": str(d.get("id", n)), "score": d.get("score"), "text": d.get("text", "")})
        else:
            docs.append({"id": str(d), "score": None, "text": ""})
    return docs


def extract(attrs: Dict[str, Any]) -> Dict[str, Any]:
    """The GenAI fields the recorder indexes, from one span's attributes."""
    inp = _first(attrs, "gen_ai.input.messages", "gen_ai.prompt")
    outp = _first(attrs, "gen_ai.output.messages", "gen_ai.completion")
    in_tok = _int(_first(attrs, "gen_ai.usage.input_tokens", "gen_ai.usage.prompt_tokens"))
    out_tok = _int(_first(attrs, "gen_ai.usage.output_tokens", "gen_ai.usage.completion_tokens"))
    total = _int(_first(attrs, "gen_ai.usage.total_tokens", "llm.tokens"))
    if total is None and (in_tok is not None or out_tok is not None):
        total = (in_tok or 0) + (out_tok or 0)
    return {
        "operation": _first(attrs, "gen_ai.operation.name"),
        "provider": _first(attrs, "gen_ai.provider.name", "gen_ai.system"),
        "request_model": _first(attrs, "gen_ai.request.model", "llm.model"),
        "response_model": _first(attrs, "gen_ai.response.model"),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": total,
        "input_messages": simple_messages(inp) if inp is not None else [],
        "output_messages": simple_messages(outp) if outp is not None else [],
        "documents": documents(attrs.get("gen_ai.retrieval.documents")),
        "query": attrs.get("gen_ai.retrieval.query.text"),
    }


def output_text(messages: List[Dict[str, str]]) -> str:
    return "\n".join(m["content"] for m in messages if m.get("role") != "user").strip()


def cited_ids(answer: str, docs: List[Dict[str, Any]]) -> List[str]:
    """Map `[n]` citations in an answer to the ids of the documents in prompt order."""
    ids = []
    for m in CITE.findall(answer or ""):
        n = int(m)
        if 1 <= n <= len(docs) and docs[n - 1]["id"] not in ids:
            ids.append(docs[n - 1]["id"])
    return ids

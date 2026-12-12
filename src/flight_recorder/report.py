"""Render a replay run as one self-contained HTML page."""

from __future__ import annotations

from html import escape
from typing import Any, Dict

CSS = """
body{font:14px/1.45 system-ui,sans-serif;margin:24px auto;max-width:1100px;color:#1d2330;padding:0 16px}
h1{font-size:20px}h2{font-size:16px;margin-top:28px}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #e3e6ec;padding:6px 8px;text-align:left;
vertical-align:top}th{font-weight:600;background:#f5f6f8}
.v{padding:2px 8px;border-radius:10px;font-size:12px;white-space:nowrap}
.unchanged{background:#e3f4e8;color:#17602c}.reworded{background:#fff4d6;color:#7a5600}
.citations-changed,.error{background:#fde4e2;color:#9b1c13}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px}
pre{white-space:pre-wrap;background:#f5f6f8;padding:10px;border-radius:6px;margin:4px 0}
.muted{color:#667085}code{font-size:12px}
"""


def _fmt(v: Any, unit: str = "") -> str:
    if v is None:
        return "–"
    if isinstance(v, (int, float)) and unit:
        return "%+g%s" % (v, unit)
    return escape(str(v))


def _ids(ids) -> str:
    return escape(", ".join(ids)) if ids else '<span class="muted">none</span>'


def render(run: Dict[str, Any]) -> str:
    rows, details = [], []
    for r in run["results"]:
        c, rp, d = r["case"], r["replay"], r["diff"]
        cls = d["verdict"].replace(" ", "-")
        rows.append(
            "<tr><td><a href='#%s'>%s</a><div class='muted'>%s</div></td><td><span class='v %s'>%s</span></td>"
            "<td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (
                escape(c["case_id"]),
                escape(c["case_id"]),
                escape(c.get("note") or ""),
                cls,
                escape(d["verdict"]),
                _fmt(d["cited_overlap"]),
                "yes (similarity %s)" % d["answer_similarity"] if d["answer_changed"] else "no",
                _fmt(d["latency_delta_ms"], " ms"),
                _fmt(d["output_tokens_delta"]),
            )
        )
        details.append(
            "<h2 id='%s'>%s <span class='v %s'>%s</span></h2>"
            "<p class='muted'>trace <code>%s</code> · query: %s</p>"
            "<table><tr><th></th><th>baseline: %s</th><th>replay: %s</th></tr>"
            "<tr><td>cited</td><td>%s</td><td>%s</td></tr>"
            "<tr><td>latency</td><td>%s ms</td><td>%s ms</td></tr>"
            "<tr><td>output tokens</td><td>%s</td><td>%s</td></tr></table>"
            "%s<div class='cols'><div><b>baseline answer</b><pre>%s</pre></div>"
            "<div><b>replay answer</b><pre>%s</pre></div></div>"
            % (
                escape(c["case_id"]),
                escape(c["case_id"]),
                cls,
                escape(d["verdict"]),
                escape(c["trace_id"]),
                escape(c.get("query") or "–"),
                escape(str(c["baseline"].get("model"))),
                escape(rp["model"]),
                _ids(c["baseline"].get("cited_ids")),
                _ids(d["cited_ids"]),
                _fmt(c["baseline"].get("latency_ms")),
                _fmt(rp["latency_ms"]),
                _fmt(c["baseline"].get("output_tokens")),
                _fmt(rp["output_tokens"]),
                "<p class='v error'>%s</p>" % escape(rp["error"]) if rp.get("error") else "",
                escape(c["baseline"].get("answer") or ""),
                escape(rp["answer"]),
            )
        )
    summary = ", ".join("%s %s" % (n, escape(k)) for k, n in sorted(run["summary"].items())) or "no cases"
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Replay: %s</title><style>%s</style>"
        "</head><body><h1>Replay against <code>%s</code></h1><p>temperature %s, seed %s · %s</p>"
        "<table><tr><th>case</th><th>verdict</th><th>cited overlap</th><th>answer changed</th>"
        "<th>latency Δ</th><th>output tokens Δ</th></tr>%s</table>%s</body></html>\n"
        % (
            escape(run["model"]),
            CSS,
            escape(run["model"]),
            run["temperature"],
            run["seed"],
            summary,
            "".join(rows),
            "".join(details),
        )
    )

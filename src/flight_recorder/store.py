"""DuckDB storage: one `spans` table of GenAI spans and a `flags` table."""

from __future__ import annotations

import json
import threading
from typing import Any, Dict, List, Optional

import duckdb

from . import genai

SCHEMA = """
CREATE TABLE IF NOT EXISTS spans (
    trace_id        VARCHAR NOT NULL,
    span_id         VARCHAR NOT NULL,
    parent_id       VARCHAR,
    name            VARCHAR,
    kind            INTEGER,
    service         VARCHAR,
    start_ns        BIGINT,
    end_ns          BIGINT,
    status_code     INTEGER,
    status_message  VARCHAR,
    operation       VARCHAR,
    provider        VARCHAR,
    request_model   VARCHAR,
    response_model  VARCHAR,
    input_tokens    BIGINT,
    output_tokens   BIGINT,
    total_tokens    BIGINT,
    input_messages  JSON,
    output_messages JSON,
    documents       JSON,
    query           VARCHAR,
    attributes      JSON,
    PRIMARY KEY (trace_id, span_id)
);
CREATE TABLE IF NOT EXISTS flags (
    trace_id   VARCHAR PRIMARY KEY,
    note       VARCHAR,
    case_id    VARCHAR,
    flagged_at TIMESTAMP DEFAULT current_timestamp
);
"""

COLUMNS = [
    "trace_id",
    "span_id",
    "parent_id",
    "name",
    "kind",
    "service",
    "start_ns",
    "end_ns",
    "status_code",
    "status_message",
    "operation",
    "provider",
    "request_model",
    "response_model",
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "input_messages",
    "output_messages",
    "documents",
    "query",
    "attributes",
]
JSON_COLUMNS = {"input_messages", "output_messages", "documents", "attributes"}


class Store:
    def __init__(self, path: str = ":memory:"):
        self.path = path
        self._db = duckdb.connect(path)
        self._lock = threading.Lock()
        self._db.execute(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def _rows(self, sql: str, params: Optional[list] = None) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self._db.cursor()
            try:
                res = cur.execute(sql, params or [])
                names = [d[0] for d in res.description]
                return [dict(zip(names, row)) for row in res.fetchall()]
            finally:
                cur.close()

    def add_spans(self, spans: List[Dict[str, Any]]) -> Dict[str, int]:
        """Store spans of GenAI traces: traces with at least one GenAI span, in this
        export or already stored. Spans of other traces are counted and dropped."""
        rows, dropped = [], 0
        keep = {s["trace_id"] for s in spans if genai.is_genai(s["attributes"])}
        others = sorted({s["trace_id"] for s in spans} - keep)
        if others:
            known = self._rows("SELECT DISTINCT trace_id FROM spans WHERE list_contains(?, trace_id)", [others])
            keep |= {r["trace_id"] for r in known}
        for s in spans:
            if not s["trace_id"] or not s["span_id"] or s["trace_id"] not in keep:
                dropped += 1
                continue
            row = dict(s, **genai.extract(s["attributes"]))
            rows.append([json.dumps(row[c]) if c in JSON_COLUMNS else row[c] for c in COLUMNS])
        if rows:
            placeholders = ", ".join("?" for _ in COLUMNS)
            with self._lock:
                cur = self._db.cursor()
                try:
                    cur.executemany(
                        "INSERT OR REPLACE INTO spans (%s) VALUES (%s)" % (", ".join(COLUMNS), placeholders), rows
                    )
                finally:
                    cur.close()
        return {"accepted": len(rows), "dropped": dropped}

    def list_traces(self, limit: int = 200, search: str = "") -> List[Dict[str, Any]]:
        sql = """
        WITH t AS (
            SELECT trace_id,
                   min(start_ns) AS start_ns,
                   max(end_ns) - min(start_ns) AS duration_ns,
                   count(*) AS spans,
                   arg_min(name, start_ns) AS root_name,
                   arg_min(service, start_ns) AS service,
                   string_agg(DISTINCT coalesce(response_model, request_model), ', ') AS models,
                   sum(coalesce(input_tokens, 0)) AS input_tokens,
                   sum(coalesce(output_tokens, 0)) AS output_tokens,
                   sum(coalesce(total_tokens, 0)) AS total_tokens,
                   max(CASE WHEN status_code = 2 THEN 1 ELSE 0 END) AS error
            FROM spans GROUP BY trace_id
        )
        SELECT t.*, f.note AS flag_note, f.case_id
        FROM t LEFT JOIN flags f USING (trace_id)
        WHERE ? = '' OR t.root_name ILIKE ? OR t.service ILIKE ? OR t.models ILIKE ? OR t.trace_id = ?
        ORDER BY t.start_ns DESC LIMIT ?
        """
        like = "%" + search + "%"
        rows = self._rows(sql, [search, like, like, like, search, limit])
        for r in rows:
            r["duration_ms"] = round((r.pop("duration_ns") or 0) / 1e6, 3)
            r["error"] = bool(r["error"])
            r["flagged"] = r["case_id"] is not None
        return rows

    def get_trace(self, trace_id: str) -> List[Dict[str, Any]]:
        rows = self._rows("SELECT * FROM spans WHERE trace_id = ? ORDER BY start_ns, span_id", [trace_id])
        for r in rows:
            for c in JSON_COLUMNS:
                r[c] = json.loads(r[c]) if r[c] is not None else None
            r["duration_ms"] = round((r["end_ns"] - r["start_ns"]) / 1e6, 3)
        return rows

    def flag(self, trace_id: str, note: str, case_id: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO flags (trace_id, note, case_id) VALUES (?, ?, ?)", [trace_id, note, case_id]
            )

    def flag_of(self, trace_id: str) -> Optional[Dict[str, Any]]:
        rows = self._rows("SELECT trace_id, note, case_id, flagged_at FROM flags WHERE trace_id = ?", [trace_id])
        return rows[0] if rows else None

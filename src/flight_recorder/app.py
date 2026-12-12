"""The HTTP side: an OTLP/HTTP trace receiver plus the small JSON API the UI reads."""

from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import cases as cases_mod
from . import otlp
from .store import Store

router = APIRouter()


class FlagBody(BaseModel):
    note: str = ""


def _store(request: Request) -> Store:
    return request.app.state.store


@router.post("/v1/traces")
async def receive(request: Request) -> Response:
    body = await request.body()
    ctype = request.headers.get("content-type", "")
    try:
        spans = otlp.decode(body, ctype, request.headers.get("content-encoding", ""))
    except Exception as e:  # malformed exports get a 400, as the OTLP spec asks
        raise HTTPException(400, "cannot decode OTLP export: %s" % e) from e
    _store(request).add_spans(spans)
    if "json" in ctype:
        return Response("{}", media_type="application/json")
    return Response(b"", media_type="application/x-protobuf")  # empty ExportTraceServiceResponse


@router.get("/api/health")
def health():
    return {"ok": True}


@router.get("/api/traces")
def traces(request: Request, limit: int = 200, q: str = ""):
    return {"traces": _store(request).list_traces(limit=min(max(limit, 1), 1000), search=q)}


@router.get("/api/traces/{trace_id}")
def trace(request: Request, trace_id: str):
    spans = _store(request).get_trace(trace_id)
    if not spans:
        raise HTTPException(404, "trace not found")
    return {"trace_id": trace_id, "spans": spans, "flag": _store(request).flag_of(trace_id)}


@router.post("/api/traces/{trace_id}/flag")
def flag(request: Request, trace_id: str, body: FlagBody):
    store, path = _store(request), request.app.state.cases_path
    try:
        case = cases_mod.build_case(trace_id, store.get_trace(trace_id), body.note)
    except cases_mod.CaseError as e:
        raise HTTPException(422, str(e)) from e
    cases_mod.append_case(path, case)
    store.flag(trace_id, body.note, case["case_id"])
    return {"case": case, "cases_file": path}


@router.get("/api/cases")
def list_cases(request: Request):
    path = request.app.state.cases_path
    return {"cases": cases_mod.load_cases(path) if os.path.exists(path) else []}


def create_app(store: Store, cases_path: str, ui_dir: Optional[str] = None) -> FastAPI:
    app = FastAPI(title="llm-flight-recorder", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.store = store
    app.state.cases_path = cases_path
    app.include_router(router)
    if ui_dir and os.path.isdir(ui_dir):
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")
    return app

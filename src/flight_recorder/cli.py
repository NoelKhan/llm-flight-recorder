"""flight-recorder: serve | ingest | traces | flag | cases | replay."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

from . import cases as cases_mod
from . import otlp, replay, report
from .store import Store

UI_DIST = Path(__file__).resolve().parents[2] / "ui" / "dist"


def home() -> Path:
    return Path(os.environ.get("FLIGHT_RECORDER_HOME", ".flight-recorder"))


def _store(args) -> Store:
    path = Path(args.db or home() / "traces.duckdb")
    path.parent.mkdir(parents=True, exist_ok=True)
    return Store(str(path))


def _cases_path(args) -> str:
    return str(args.cases or home() / "cases.jsonl")


def cmd_serve(args) -> int:
    import uvicorn

    from .app import create_app

    ui = args.ui or (str(UI_DIST) if UI_DIST.is_dir() else None)
    app = create_app(_store(args), _cases_path(args), ui)
    print("OTLP/HTTP receiver on http://%s:%d/v1/traces; UI %s" % (args.host, args.port, "on /" if ui else "not built"))
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_ingest(args) -> int:
    store = _store(args)
    total = {"accepted": 0, "dropped": 0}
    for f in args.files:
        res = store.add_spans(otlp.decode_file(f))
        print("%s: %d spans stored, %d dropped (not in a GenAI trace)" % (f, res["accepted"], res["dropped"]))
        for k in total:
            total[k] += res[k]
    return 0 if total["accepted"] else 1


def cmd_traces(args) -> int:
    rows = _store(args).list_traces(limit=args.limit, search=args.q)
    if args.json:
        print(json.dumps(rows, default=str, indent=2))
        return 0
    for r in rows:
        print(
            "%s  %-28s %-18s %8.1f ms  %5d tok  %s%s"
            % (
                r["trace_id"],
                (r["root_name"] or "")[:28],
                (r["service"] or "")[:18],
                r["duration_ms"],
                r["total_tokens"] or 0,
                r["models"] or "",
                "  [flagged]" if r["flagged"] else "",
            )
        )
    return 0


def cmd_flag(args) -> int:
    store = _store(args)
    matches = [r["trace_id"] for r in store.list_traces(limit=1000) if r["trace_id"].startswith(args.trace_id)]
    if len(matches) != 1:
        print("flag: %d traces match %r" % (len(matches), args.trace_id), file=sys.stderr)
        return 1
    try:
        case = cases_mod.build_case(matches[0], store.get_trace(matches[0]), args.note)
    except cases_mod.CaseError as e:
        print("flag: %s" % e, file=sys.stderr)
        return 1
    cases_mod.append_case(_cases_path(args), case)
    store.flag(matches[0], args.note, case["case_id"])
    print("saved %s to %s" % (case["case_id"], _cases_path(args)))
    return 0


def cmd_cases(args) -> int:
    path = _cases_path(args)
    if not os.path.exists(path):
        print("no cases yet (%s)" % path)
        return 0
    for c in cases_mod.load_cases(path):
        print("%s  %-24s %s" % (c["case_id"], c["baseline"]["model"], (c.get("note") or c.get("query") or "")[:60]))
    return 0


def cmd_replay(args) -> int:
    try:
        cases = cases_mod.load_cases(args.cases_file or _cases_path(args), args.case)
    except (OSError, cases_mod.CaseError) as e:
        print("replay: %s" % e, file=sys.stderr)
        return 1
    run = replay.replay_all(cases, args.model, seed=args.seed)
    out = Path(args.out or home() / "reports" / ("replay-%s.html" % args.model.replace("/", "_").replace(":", "_")))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report.render(run), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(run, indent=2, default=str), encoding="utf-8")
    for r in run["results"]:
        d = r["diff"]
        print(
            "%s  %-17s overlap %.2f  changed %-5s  latency %s ms"
            % (r["case"]["case_id"], d["verdict"], d["cited_overlap"], d["answer_changed"], d["latency_delta_ms"])
        )
    print("report: %s" % out)
    errors = run["summary"].get("error", 0)
    if args.fail_on_change and (errors or run["summary"].get("citations changed", 0)):
        return 2
    return 1 if errors == len(run["results"]) else 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="flight-recorder", description=__doc__)
    p.add_argument("--db", help="DuckDB file (default $FLIGHT_RECORDER_HOME/traces.duckdb)")
    p.add_argument("--cases", help="cases JSONL (default $FLIGHT_RECORDER_HOME/cases.jsonl)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the OTLP/HTTP receiver and the UI")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=4318)
    s.add_argument("--ui", help="built UI folder (default ui/dist)")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("ingest", help="load OTLP fixture files (.json, .jsonl, .pb)")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_ingest)

    s = sub.add_parser("traces", help="list recorded traces")
    s.add_argument("-q", default="", help="filter by name, service or model")
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_traces)

    s = sub.add_parser("flag", help="save a trace as a regression case")
    s.add_argument("trace_id", help="trace id or unique prefix")
    s.add_argument("--note", default="")
    s.set_defaults(fn=cmd_flag)

    s = sub.add_parser("cases", help="list saved cases")
    s.set_defaults(fn=cmd_cases)

    s = sub.add_parser("replay", help="rerun cases against a model and write an HTML diff report")
    s.add_argument("cases_file", nargs="?", help="cases JSONL (default: --cases)")
    s.add_argument("--model", required=True, help="Ollama model name, or 'stub'")
    s.add_argument("--case", help="only this case id (or trace id prefix)")
    s.add_argument("--seed", type=int, default=replay.DEFAULT_SEED)
    s.add_argument("-o", "--out", help="report path (.html; a .json is written next to it)")
    s.add_argument("--fail-on-change", action="store_true", help="exit 2 when citations change or a call fails")
    s.set_defaults(fn=cmd_replay)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())

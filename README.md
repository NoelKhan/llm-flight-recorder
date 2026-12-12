# llm-flight-recorder

Offline observability for local LLM apps. It receives OpenTelemetry traces over OTLP/HTTP,
keeps the ones that contain GenAI spans in a DuckDB file, shows them on two screens (a trace list
and a waterfall with the prompt, retrieved documents and answer of each span), and turns a bad
trace into a regression case you can replay against another local model.

Everything runs on your machine: no account, no cloud collector, no LLM judge.

## Why

When a RAG answer goes wrong you want to see what the model was actually given: which chunks
were retrieved, with what scores, the exact messages, and what came back. Hosted LLM
observability tools do this, but they need an account and send your prompts off the machine.
This is a small local tool that speaks the standard wire format (OTLP) and the
[OpenTelemetry GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/),
so any app that already emits those spans works without changes.

## Quick start

Needs Python 3.10+ and, for the UI, Node 22.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
(cd ui && npm ci && npm run build)
bin/flight-recorder ingest tests/fixtures/lra_traces.jsonl   # three recorded RAG asks
bin/flight-recorder serve                                    # http://127.0.0.1:4318
```

Open <http://127.0.0.1:4318>, pick a trace, select spans in the waterfall, and press
**Flag as case**. Then replay the saved cases:

```bash
bin/flight-recorder cases
bin/flight-recorder replay --model stub                # no model needed
bin/flight-recorder replay --model mistral:7b-instruct # any pulled Ollama model
```

Replay sends each case's recorded messages to the model at temperature 0 and seed 42, then
writes an HTML report (and JSON next to it) with a verdict per case: `unchanged`, `reworded`,
`citations changed` (the `[n]` sources it cites differ) or `error`. `--fail-on-change` exits 2
on citation changes or errors, so replay can gate a model swap in CI.

### Sending traces from your app

Point any OTLP/HTTP exporter at `http://127.0.0.1:4318` (`/v1/traces`, JSON or protobuf, gzip
optional). Or use the one-file standard-library SDK in `src/flight_recorder/sdk.py`:

```python
from flight_recorder.sdk import Recorder

rec = Recorder("my-app", endpoint="http://127.0.0.1:4318")

@rec.retrieval()
def search(query): ...            # returns [{"id", "score", "text"}, ...]

@rec.chat(model="qwen2.5:1.5b", provider="ollama")
def ask_model(messages): ...      # returns text, or {"text", "input_tokens", "output_tokens"}

with rec.span("ask", question=q):
    answer = ask_model(build_messages(q, search(q)))
```

`examples/lra_instrumented.py` wraps [local-repo-assistant](https://github.com/NoelKhan/local-repo-assistant) this
way without editing it; it recorded the test fixture. It needs that project checked out next to
this one (`../local-repo-assistant`) or installed; tests and CI use the recorded fixture and do
not need it. [docs/llm-gateway.md](docs/llm-gateway.md)
shows the Go [llm-gateway](https://github.com/NoelKhan/llm-gateway) exporting straight into the recorder.

## Architecture

```
app (OTLP/HTTP)  ──►  POST /v1/traces  ──►  otlp.py (JSON / protobuf / gzip)
                                              │
                                    genai.py (gen_ai.* and llm.* → columns)
                                              │
                                    store.py (DuckDB: spans, flags)
                                       │                  │
                     /api/traces ◄─────┘                  └──► cases.py (flag → cases.jsonl)
                         │                                              │
                 ui/ (React, two screens)                  replay.py (Ollama / stub, diff)
                                                                        │
                                                              report.py (HTML + JSON)
```

| Path                         | What                                                           |
| ---------------------------- | -------------------------------------------------------------- |
| `src/flight_recorder/app.py` | FastAPI: OTLP receiver, JSON API, serves `ui/dist`             |
| `src/flight_recorder/cli.py` | `serve`, `ingest`, `traces`, `flag`, `cases`, `replay`         |
| `ui/`                        | Vite + React + TypeScript, hash routes `#/` and `#/trace/<id>` |
| `docs/conventions.md`        | Attributes read, the retrieval extension, `[n]` citations      |

Data lives in `$FLIGHT_RECORDER_HOME` (default `./.flight-recorder/`): `traces.duckdb`,
`cases.jsonl` and `reports/`.

## Checks

```bash
ci/run.sh --fast   # preflight, static (ruff), unit (pytest), ui (tsc, eslint, prettier, build), e2e
ci/run.sh          # + live: replays a fixture case against local Ollama models, skips if Ollama is off
```

Reports go to `.data/ci/<run-id>/report.md`.

## Honest limits

- **Single user, localhost.** No auth, no retention policy, no sampling. Bind it to 127.0.0.1.
- **GenAI traces only.** A trace is kept when at least one span carries `gen_ai.*` or `llm.*`
  attributes; everything else is dropped on arrival.
- **Replay needs prompts.** Spans without recorded input messages (the llm-gateway exports, for
  example) are visible but can't be flagged as cases.
- **The diff is lexical.** Verdicts compare normalised text and cited source ids; there is no
  semantic judge, so a correct answer phrased differently is `reworded`, not "same".
- **Retrieval attributes are an extension.** The GenAI conventions don't define retrieved
  documents yet; see `docs/conventions.md`.
- **Two screens.** No dashboards, metrics or alerting.

## Contributing

Issues and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Planned work is in [ROADMAP.md](ROADMAP.md).

## Licence

MIT. See [LICENSE](LICENSE).

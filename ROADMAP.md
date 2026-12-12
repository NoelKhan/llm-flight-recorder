# Roadmap

Each item is meant to be one pull request.

## Now (v1, done)

- OTLP/HTTP receiver (JSON, protobuf, gzip) that keeps traces with GenAI spans in DuckDB
- `gen_ai.*` semantic conventions plus older `llm.*` names; retrieval documents extension
- Two-screen UI: trace list with search, waterfall with span detail and "Flag as case"
- Regression cases as JSONL; replay against Ollama or a stub, temperature 0, fixed seed
- HTML + JSON replay report with verdicts and `--fail-on-change` for CI
- One-file stdlib SDK; local-repo-assistant and llm-gateway examples
- Local-first CI: preflight, static, unit, ui, e2e, live (Ollama)

## Next

1. **Browser tests**: Playwright smoke test of both screens against the fixture traces
   (left out of v1 to keep CI fast and offline).
2. **Cases screen**: list saved cases and replay reports in the UI (today: `cases` and `replay`
   on the CLI).
3. **Replay several models in one report**: `--model a --model b` side by side.
4. **Retention**: `flight-recorder prune --older-than 7d`.
5. **OTLP/gRPC** on :4317 for exporters that only speak gRPC.

## Later

- Token-cost estimates per model from a local price table
- Import traces from Langfuse / Phoenix exports
- Diff retrieved documents between the case and replay (needs replaying retrieval, not just the model)

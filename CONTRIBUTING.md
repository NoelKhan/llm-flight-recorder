# Contributing to llm-flight-recorder

Thanks for your interest! Issues, ideas and pull requests are welcome, from first-time
contributors too.

## Getting started

You need Python 3.10+ and Node 22. Ollama is optional (only for live replays).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
(cd ui && npm ci)
bin/flight-recorder ingest tests/fixtures/lra_traces.jsonl
bin/flight-recorder serve &      # API and receiver on :4318
(cd ui && npm run dev)           # Vite dev server, proxies /api to :4318
```

## Checks

CI runs locally, so you get the same results as the maintainer:

```bash
ci/run.sh --fast   # static, unit, ui and e2e: no network, no models, no ports
ci/run.sh          # + live replays against Ollama (skips when it isn't running)
```

Please run the quick checks before opening a pull request and add tests for behaviour you
change. Tests use recorded fixtures in `tests/fixtures/` and the `stub` model, so no model is
needed.

## Pull requests

- One change per pull request, with a short description of what and why.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/),
  e.g. `feat: add cases screen` or `fix: accept gzip json exports`.
- Keep it local: no network calls except to the configured Ollama server.
- Never commit real prompts or private documents; fixtures are synthetic.

How changes land: this repository is published from the maintainer's main workspace. Accepted
pull requests are applied there with your authorship kept, then synced back here, so your PR may
be closed as "merged upstream" instead of merged with the button. Your commits and credit stay
intact.

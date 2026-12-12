"""Ask local-repo-assistant a question and record the request as GenAI spans.

local-repo-assistant is not changed: this script imports its public modules
(Index, llm_answer, the Ollama client) from a sibling checkout (../local-repo-assistant), or from an
installed `local_repo_assistant`, and wraps the retrieval and chat calls with
the flight-recorder SDK.

    bin/flight-recorder serve &                       # receiver on :4318
    .venv/bin/python examples/lra_instrumented.py \\
        --endpoint http://127.0.0.1:4318 -m qwen \\
        "At what temperature does the roof vent open?"

With --file the trace goes to a JSONL file instead (how the test fixture was
recorded): `flight-recorder ingest that.jsonl` loads it later.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(PROJECT / "src"))
LRA = PROJECT.parent / "local-repo-assistant"
if (LRA / "src").is_dir():
    sys.path.insert(1, str(LRA / "src"))

from flight_recorder.sdk import Recorder  # noqa: E402

try:
    from local_repo_assistant.answer import llm_answer, resolve_model  # noqa: E402
    from local_repo_assistant.index import Index  # noqa: E402
    from local_repo_assistant.ollama import Client  # noqa: E402
except ImportError:  # pragma: no cover - only without the sibling project
    sys.exit(
        "local-repo-assistant not found: clone https://github.com/NoelKhan/local-repo-assistant "
        "next to this project or install it"
    )


class TracedClient:
    """The lra Ollama client with its chat call recorded as a GenAI `chat` span."""

    def __init__(self, client: Client, rec: Recorder, seed: int):
        self.client = client
        self.rec = rec
        self.seed = seed

    def chat(self, model, messages, options=None, timeout=300):
        options = dict(options or {}, seed=self.seed)

        @self.rec.chat(model=model, provider="ollama", temperature=options.get("temperature"), seed=self.seed)
        def call(msgs):
            body = {"model": model, "messages": msgs, "stream": False, "options": options}
            data = self.client.transport("POST", "/api/chat", body, False, timeout)
            return {
                "text": data.get("message", {}).get("content", ""),
                "model": data.get("model"),
                "input_tokens": data.get("prompt_eval_count"),
                "output_tokens": data.get("eval_count"),
            }

        return call(messages)["text"]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("question")
    p.add_argument("-C", "--root", default=str(LRA / "examples" / "corpus" / "greenhouse"))
    p.add_argument("-m", "--model", default="qwen")
    p.add_argument("-k", type=int, default=4)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--endpoint", default=os.environ.get("FLIGHT_RECORDER_ENDPOINT"))
    p.add_argument("--file", help="append the trace (OTLP/JSON, one request per line) here")
    p.add_argument("--index", default=str(PROJECT / ".data" / "lra-index.sqlite"))
    args = p.parse_args()

    rec = Recorder("local-repo-assistant", endpoint=args.endpoint, file=args.file)
    Path(args.index).parent.mkdir(parents=True, exist_ok=True)
    index = Index(Path(args.root).resolve(), Path(args.index))
    index.update()
    client = TracedClient(Client(os.environ.get("LRA_OLLAMA_URL", "http://127.0.0.1:11434")), rec, args.seed)
    model = resolve_model(args.model)

    @rec.retrieval("retrieve bm25")
    def retrieve(question):
        hits = index.search(question, args.k)
        retrieve.hits = hits
        return [{"id": h.chunk.cite, "score": round(h.score, 4), "text": h.chunk.text[:600]} for h in hits]

    with rec.span("lra.ask", question=args.question, k=args.k) as root:
        retrieve(args.question)
        ans = llm_answer(client, model, args.question, retrieve.hits)
        root.set("lra.cited", [ans.sources[n - 1].chunk.cite for n in ans.cited])
    print(ans.text)
    for ref in ans.references():
        print("  " + ref)
    print("trace %s" % root.trace_id, file=sys.stderr)
    for err in rec.errors:
        print("warning: could not export the trace: %s" % err, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

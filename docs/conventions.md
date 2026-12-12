# Attribute conventions

The recorder reads the [OpenTelemetry GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/)
and a few older names. A trace is kept when any span has an attribute starting with `gen_ai.`
or `llm.`; all spans of a kept trace are stored.

| Column          | Read from (first present wins)                                   |
| --------------- | ---------------------------------------------------------------- |
| operation       | `gen_ai.operation.name` (`chat`, `text_completion`, `retrieval`) |
| provider        | `gen_ai.provider.name`, `gen_ai.system`                          |
| request model   | `gen_ai.request.model`, `llm.model`                              |
| response model  | `gen_ai.response.model`                                          |
| input tokens    | `gen_ai.usage.input_tokens`, `gen_ai.usage.prompt_tokens`        |
| output tokens   | `gen_ai.usage.output_tokens`, `gen_ai.usage.completion_tokens`   |
| total tokens    | `gen_ai.usage.total_tokens`, `llm.tokens`, else input + output   |
| input messages  | `gen_ai.input.messages`, `gen_ai.prompt`                         |
| output messages | `gen_ai.output.messages`, `gen_ai.completion`                    |
| documents       | `gen_ai.retrieval.documents` (extension, below)                  |
| query           | `gen_ai.retrieval.query.text` (extension, below)                 |

Messages may be the semconv `parts` shape (`[{"role", "parts": [{"type": "text", "content"}]}]`),
plain `[{"role", "content"}]`, or a bare string. They are stored as `{role, content}`.

## Retrieval extension

The GenAI conventions have no attributes for retrieved documents yet, so the SDK uses:

- `gen_ai.operation.name = "retrieval"`
- `gen_ai.retrieval.query.text`: the query string
- `gen_ai.retrieval.documents`: a JSON string of `[{"id": str, "score": float, "text": str}]`
  in rank order

If the conventions add official names, the recorder will read both.

## `[n]` citations

Replay compares which sources an answer cites. The convention (used by local-repo-assistant)
is that the prompt numbers the retrieved documents `[1]`, `[2]`, … in rank order and the model
cites them as `[n]`. The recorder maps each `[n]` in an answer to the id of the n-th document of
the trace's retrieval span; the replay verdict is `citations changed` when that set of ids
differs from the recorded answer's.

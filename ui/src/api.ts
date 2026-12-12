export type Message = { role: string; content: string };
export type Doc = { id: string; score: number | null; text: string };

export type TraceRow = {
  trace_id: string;
  start_ns: number;
  duration_ms: number;
  spans: number;
  root_name: string | null;
  service: string | null;
  models: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  error: boolean;
  flagged: boolean;
  flag_note: string | null;
  case_id: string | null;
};

export type Span = {
  trace_id: string;
  span_id: string;
  parent_id: string | null;
  name: string | null;
  service: string | null;
  start_ns: number;
  end_ns: number;
  duration_ms: number;
  status_code: number | null;
  status_message: string | null;
  operation: string | null;
  provider: string | null;
  request_model: string | null;
  response_model: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  input_messages: Message[] | null;
  output_messages: Message[] | null;
  documents: Doc[] | null;
  query: string | null;
  attributes: Record<string, unknown> | null;
};

export type Flag = { trace_id: string; note: string; case_id: string; flagged_at: string };
export type TraceDetail = { trace_id: string; spans: Span[]; flag: Flag | null };

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // not JSON; keep the status text
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return (await res.json()) as T;
}

export async function listTraces(q: string): Promise<TraceRow[]> {
  const res = await fetch(`/api/traces?q=${encodeURIComponent(q)}`);
  return (await json<{ traces: TraceRow[] }>(res)).traces;
}

export async function getTrace(id: string): Promise<TraceDetail> {
  return json<TraceDetail>(await fetch(`/api/traces/${encodeURIComponent(id)}`));
}

export async function flagTrace(id: string, note: string): Promise<{ case: { case_id: string } }> {
  const res = await fetch(`/api/traces/${encodeURIComponent(id)}/flag`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ note }),
  });
  return json(res);
}

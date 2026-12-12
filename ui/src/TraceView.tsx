import { useEffect, useMemo, useState } from "react";
import { flagTrace, getTrace, type Span, type TraceDetail } from "./api";
import { fmtMs, layout } from "./waterfall";

function Messages({ title, items }: { title: string; items: Span["input_messages"] }) {
  if (!items || items.length === 0) return null;
  return (
    <section>
      <h3>{title}</h3>
      {items.map((m, i) => (
        <div key={i} className="msg">
          <span className="role">{m.role}</span>
          <pre>{m.content}</pre>
        </div>
      ))}
    </section>
  );
}

function SpanDetail({ span }: { span: Span }) {
  const model = span.response_model ?? span.request_model;
  return (
    <aside className="detail">
      <h2>{span.name}</h2>
      <dl>
        <dt>Duration</dt>
        <dd>{fmtMs(span.duration_ms)}</dd>
        {span.operation && (
          <>
            <dt>Operation</dt>
            <dd>{span.operation}</dd>
          </>
        )}
        {model && (
          <>
            <dt>Model</dt>
            <dd>{model}</dd>
          </>
        )}
        {span.total_tokens != null && (
          <>
            <dt>Tokens</dt>
            <dd>
              {span.input_tokens ?? "?"} in / {span.output_tokens ?? "?"} out ({span.total_tokens})
            </dd>
          </>
        )}
        {span.status_code === 2 && (
          <>
            <dt>Error</dt>
            <dd className="error">{span.status_message || "error"}</dd>
          </>
        )}
      </dl>
      {span.query && (
        <section>
          <h3>Query</h3>
          <pre>{span.query}</pre>
        </section>
      )}
      {span.documents && span.documents.length > 0 && (
        <section>
          <h3>Documents</h3>
          {span.documents.map((d, i) => (
            <details key={d.id + i}>
              <summary>
                [{i + 1}] {d.id}
                {d.score != null && <span className="muted"> score {d.score}</span>}
              </summary>
              <pre>{d.text}</pre>
            </details>
          ))}
        </section>
      )}
      <Messages title="Input messages" items={span.input_messages} />
      <Messages title="Output" items={span.output_messages} />
      <section>
        <h3>Attributes</h3>
        <pre className="attrs">{JSON.stringify(span.attributes ?? {}, null, 2)}</pre>
      </section>
    </aside>
  );
}

function FlagForm({ detail, onFlagged }: { detail: TraceDetail; onFlagged: () => void }) {
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (detail.flag) {
    return (
      <p className="flagged">
        Flagged as case <code>{detail.flag.case_id}</code>
        {detail.flag.note && <>: {detail.flag.note}</>}
      </p>
    );
  }
  const submit = async () => {
    setBusy(true);
    try {
      const res = await flagTrace(detail.trace_id, note);
      setMsg(`Saved case ${res.case.case_id}`);
      onFlagged();
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flagform">
      <input
        placeholder="What went wrong? (optional)"
        value={note}
        onChange={(e) => setNote(e.target.value)}
        aria-label="Case note"
      />
      <button onClick={submit} disabled={busy}>
        Flag as case
      </button>
      {msg && <span className="muted">{msg}</span>}
    </div>
  );
}

export function TraceView({ id }: { id: string }) {
  const [detail, setDetail] = useState<TraceDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let live = true;
    getTrace(id)
      .then((d) => live && setDetail(d))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [id, reload]);

  const bars = useMemo(() => layout(detail?.spans ?? []), [detail]);
  const current =
    bars.find((b) => b.span.span_id === selected)?.span ??
    bars.find((b) => b.span.operation === "chat")?.span ??
    bars[0]?.span;

  return (
    <main>
      <header className="bar">
        <a href="#/">← Traces</a>
        <h1>
          Trace <code>{id.slice(0, 16)}</code>
        </h1>
      </header>
      {error && <p className="error">{error}</p>}
      {detail && (
        <>
          <FlagForm detail={detail} onFlagged={() => setReload((n) => n + 1)} />
          <div className="split">
            <div className="waterfall" role="list">
              {bars.map(({ span, depth, left, width }) => (
                <button
                  key={span.span_id}
                  role="listitem"
                  className={`row${span === current ? " sel" : ""}`}
                  onClick={() => setSelected(span.span_id)}
                >
                  <span className="label" style={{ paddingLeft: depth * 14 }}>
                    {span.name}
                  </span>
                  <span className="track">
                    <span
                      className={`span op-${span.operation ?? "other"}${span.status_code === 2 ? " err" : ""}`}
                      style={{ left: `${left}%`, width: `${width}%` }}
                    />
                  </span>
                  <span className="dur">{fmtMs(span.duration_ms)}</span>
                </button>
              ))}
            </div>
            {current && <SpanDetail span={current} />}
          </div>
        </>
      )}
    </main>
  );
}

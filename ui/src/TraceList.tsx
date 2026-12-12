import { useEffect, useState } from "react";
import { listTraces, type TraceRow } from "./api";
import { fmtMs, fmtTime } from "./waterfall";

export function TraceList() {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<TraceRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      listTraces(q)
        .then((r) => {
          if (live) {
            setRows(r);
            setError(null);
          }
        })
        .catch((e: Error) => live && setError(e.message));
    }, 200);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [q]);

  return (
    <main>
      <header className="bar">
        <h1>Traces</h1>
        <input
          type="search"
          placeholder="Filter by name, service, model or trace id"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label="Filter traces"
        />
      </header>
      {error && <p className="error">{error}</p>}
      {rows && rows.length === 0 && (
        <p className="muted">
          No traces yet. Send OTLP/HTTP to <code>/v1/traces</code> or run{" "}
          <code>flight-recorder ingest</code>.
        </p>
      )}
      {rows && rows.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Time</th>
              <th>Root</th>
              <th>Service</th>
              <th>Models</th>
              <th className="num">Tokens</th>
              <th className="num">Duration</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.trace_id} onClick={() => (location.hash = `#/trace/${r.trace_id}`)}>
                <td>{fmtTime(r.start_ns)}</td>
                <td>
                  <a href={`#/trace/${r.trace_id}`}>{r.root_name ?? r.trace_id.slice(0, 12)}</a>
                </td>
                <td>{r.service}</td>
                <td>{r.models}</td>
                <td className="num">{r.total_tokens || ""}</td>
                <td className="num">{fmtMs(r.duration_ms)}</td>
                <td>
                  {r.error && <span className="tag err">error</span>}
                  {r.flagged && (
                    <span className="tag flag" title={r.flag_note ?? ""}>
                      flagged
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}

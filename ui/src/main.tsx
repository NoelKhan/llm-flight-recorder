import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { TraceList } from "./TraceList";
import { TraceView } from "./TraceView";
import "./styles.css";

function useHash(): string {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const on = () => setHash(location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

function App() {
  const hash = useHash();
  const m = /^#\/trace\/([^/]+)$/.exec(hash);
  return m ? <TraceView id={decodeURIComponent(m[1])} /> : <TraceList />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

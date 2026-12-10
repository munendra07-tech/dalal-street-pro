// Dashboard panel: the 3D skyline of the holdings, with a flat bar version on
// phones and browsers without WebGL. The readout below always shows the numbers.
import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { canUse3D } from "./three/support";

const Skyline3D = lazy(() => import("./three/Skyline3D"));
const inr = n => "₹" + Math.round(n).toLocaleString("en-IN");

export default function PortfolioSkyline({ holdings: raw = [] }) {
  const [sel, setSel] = useState(0);
  const [wide, setWide] = useState(() => canUse3D());
  useEffect(() => {
    const on = () => setWide(canUse3D());
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);

  const holdings = useMemo(() => {
    const list = raw.map(h => ({ ticker: h.ticker, value: parseFloat(h.current_value || 0), pnl: parseFloat(h.unrealized_pnl || 0), pct: h.pnl_pct }))
      .filter(h => h.value > 0).sort((a, b) => b.value - a.value).slice(0, 12);
    const total = list.reduce((a, h) => a + h.value, 0) || 1;
    return list.map(h => ({ ...h, share: (h.value / total) * 100 }));
  }, [raw]);

  if (!holdings.length) return null;
  const cur = holdings[Math.min(sel, holdings.length - 1)];
  const max = holdings[0].value;

  return (
    <section style={{ background: "rgba(15,23,42,.55)", border: "1px solid rgba(148,163,184,.15)", borderRadius: 18, padding: 16, marginBottom: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <h2 style={{ margin: 0, fontSize: 17, fontFamily: "'Space Grotesk',Inter,sans-serif", color: "#f8fafc" }}>Portfolio skyline</h2>
        <span style={{ fontSize: 12, color: "#8fa1b8" }}>Height = value · green = profit, red = loss</span>
      </div>
      <div style={{ height: wide ? 260 : "auto", marginTop: 8 }}>
        {wide ? (
          <Suspense fallback={<div style={{ height: 260 }} />}>
            <Skyline3D holdings={holdings} selected={sel} onSelect={setSel} />
          </Suspense>
        ) : (
          <div role="list" style={{ display: "flex", alignItems: "flex-end", gap: 6, height: 140, padding: "8px 0" }}>
            {holdings.map((h, i) => (
              <button key={h.ticker} role="listitem" onClick={() => setSel(i)} aria-label={`${h.ticker}, ${inr(h.value)}`}
                style={{ flex: 1, minWidth: 0, height: `${20 + (h.value / max) * 80}%`, border: "none", borderRadius: "6px 6px 0 0", cursor: "pointer",
                  background: h.pnl >= 0 ? "linear-gradient(#2af5b0,#0b8a66)" : "linear-gradient(#ff7a92,#a82d48)", outline: sel === i ? "2px solid #fff" : "none" }} />
            ))}
          </div>
        )}
      </div>
      <div aria-live="polite" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "10px 14px", borderRadius: 12, background: "rgba(2,6,15,.65)", border: "1px solid rgba(148,163,184,.15)", marginTop: 8 }}>
        <div><div style={{ fontFamily: "'Space Grotesk',sans-serif", color: "#f8fafc" }}>{cur.ticker}</div><div style={{ fontSize: 11, color: "#8fa1b8" }}>{cur.share.toFixed(1)}% of portfolio</div></div>
        <div style={{ textAlign: "right", fontFamily: "'JetBrains Mono',monospace", fontSize: 13 }}>
          <div style={{ color: "#f8fafc" }}>{inr(cur.value)}</div>
          <div style={{ color: cur.pnl >= 0 ? "#2af5b0" : "#ff8fa3" }}>{cur.pnl >= 0 ? "▲ +" : "▼ −"}{inr(Math.abs(cur.pnl))} ({cur.pct}%)</div>
        </div>
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
        {holdings.map((h, i) => (
          <button key={h.ticker} onClick={() => setSel(i)} aria-pressed={sel === i}
            style={{ minHeight: 32, padding: "0 10px", borderRadius: 8, border: `1px solid ${sel === i ? "#67e8f9" : "rgba(148,163,184,.25)"}`, background: "rgba(2,6,15,.6)", color: "#e5edf7", fontSize: 11, cursor: "pointer", fontFamily: "'JetBrains Mono',monospace" }}>{h.ticker}</button>
        ))}
      </div>
    </section>
  );
}

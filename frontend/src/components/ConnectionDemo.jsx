import { useState } from "react";
import { api } from "../services/api";

const newId = () => (globalThis.crypto?.randomUUID?.() ??
  `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`);

// "Cut the connection": buy 1 share, throw the reply away as if the connection dropped,
// send the same order again, then ask the database how many trades were really placed.
export default function ConnectionDemo({ pid, onTraded }) {
  const [ticker, setTicker] = useState("ITC");
  const [runs, setRuns] = useState([]);
  const [busy, setBusy] = useState(false);

  const run = async protectedRun => {
    setBusy(true);
    const runId = newId().replace(/[^A-Za-z0-9_-]/g, "");
    const orderId = protectedRun ? newId().replace(/[^A-Za-z0-9_-]/g, "") : undefined;
    const order = { ticker, trade_type: "BUY", quantity: 1, product_type: "CNC", order_type: "MARKET",
                    notes: `connection-demo:${runId}`, ...(orderId ? { client_order_id: orderId } : {}) };
    const steps = [];
    try {
      await api.executeTrade(pid, order);
      steps.push("1. Sent the order. The server placed it, but we threw its reply away (the “cut” connection).");
      const again = await api.executeTrade(pid, order);
      steps.push(protectedRun
        ? `2. Sent it again with the same order id. The server answered: ${again.replayed ? "“already placed, returning the first result”" : "placed"}.`
        : "2. Sent it again. With no order id, the server can't tell it's a repeat.");
      const count = await api.connectionDemoCount(pid, runId);
      setRuns(r => [{ protectedRun, ticker, steps, trades: count.trades, at: new Date() }, ...r].slice(0, 6));
      onTraded?.();
    } catch (e) {
      setRuns(r => [{ protectedRun, ticker, steps, error: e.message, at: new Date() }, ...r].slice(0, 6));
    } finally { setBusy(false); }
  };

  const btn = bg => ({ padding:"9px 14px", border:"none", borderRadius:8, background: busy ? "#374151" : bg,
                       color:"#fff", fontWeight:600, cursor: busy ? "wait" : "pointer", fontSize:13 });
  return (
    <div>
      <p style={{fontSize:13,color:"#d1d5db",margin:"0 0 6px"}}>
        What happens if your connection drops after you press Buy? The order may have gone through, but you never see the answer, so the app (or you) sends it again.
      </p>
      <p style={{fontSize:12,color:"#9ca3af",margin:"0 0 12px"}}>
        Each run buys <strong>1 share</strong> with practice money, drops the first reply, sends the same order again, then counts the trades <strong>in the database</strong>.
      </p>
      <div style={{display:"flex",gap:8,flexWrap:"wrap",alignItems:"center",marginBottom:12}}>
        <label style={{fontSize:12,color:"#9ca3af"}}>Stock{" "}
          <select value={ticker} onChange={e => setTicker(e.target.value)} disabled={busy}
            style={{padding:"7px 9px",background:"#1f2937",border:"1px solid #374151",borderRadius:8,color:"#f9fafb"}}>
            {["ITC","ONGC","COALINDIA","TATASTEEL","NTPC"].map(t => <option key={t}>{t}</option>)}
          </select>
        </label>
        <button style={btn("#059669")} disabled={busy} onClick={() => run(true)}>✂️ Cut the connection (with order id)</button>
        <button style={btn("#b45309")} disabled={busy} onClick={() => run(false)}>Same, without an order id (the old way)</button>
      </div>
      <div aria-live="polite" style={{display:"flex",flexDirection:"column",gap:8}}>
        {runs.map((r, i) => (
          <div key={i} style={{background:"#0b1220",border:`1px solid ${r.error ? "#7f1d1d" : r.trades === 1 ? "#065f46" : "#92400e"}`,borderRadius:10,padding:12}}>
            <div style={{fontWeight:700,fontSize:14,marginBottom:6}}>
              {r.error ? "❌ The run stopped"
                : r.trades === 1 ? `✅ 1 order placed: sent twice, bought once`
                : `⚠️ ${r.trades} orders placed: you meant to buy 1 ${r.ticker}, you bought ${r.trades}`}
              <span style={{fontWeight:400,fontSize:11,color:"#6b7280"}}> · {r.protectedRun ? "with order id" : "without order id"} · {r.at.toLocaleTimeString("en-IN")}</span>
            </div>
            {r.steps.map((s, j) => <div key={j} style={{fontSize:12,color:"#9ca3af"}}>{s}</div>)}
            {!r.error && <div style={{fontSize:12,color:"#9ca3af"}}>3. Database count for this run: <strong style={{color:"#f9fafb"}}>{r.trades} trade{r.trades === 1 ? "" : "s"}</strong>.</div>}
            {r.error && <div role="alert" style={{fontSize:12,color:"#f87171",marginTop:4}}>{r.error}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}

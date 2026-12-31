import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";

const rupees = n => "₹" + Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Chat assistant for practice orders. The AI only proposes; the order is placed when you press Confirm.
export default function AgentChat({ pid, onTraded, onUseResearch }) {
  const [status, setStatus] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [cid, setCid] = useState(null);
  const [cards, setCards] = useState({});
  const end = useRef(null);

  useEffect(() => { api.agentStatus().then(setStatus).catch(() => setStatus({ enabled: false })); }, []);
  useEffect(() => { setMsgs([]); setCid(null); setCards({}); }, [pid]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [msgs, cards]);

  const send = async e => {
    e.preventDefault();
    const q = text.trim();
    if (!q || busy) return;
    setText(""); setBusy(true);
    setMsgs(m => [...m, { who: "you", text: q }]);
    try {
      const r = await api.agentChat({ portfolio_id: pid, message: q, conversation_id: cid });
      setCid(r.conversation_id);
      setMsgs(m => [...m, { who: "bot", text: r.reply, proposals: r.proposals.map(p => p.proposal_id) }]);
      setCards(c => Object.fromEntries([...Object.entries(c), ...r.proposals.map(p => [p.proposal_id, { ...p, state: "pending" }])]));
      if (r.mode === "off") setStatus(s => ({ ...s, enabled: false }));
    } catch (err) {
      setMsgs(m => [...m, { who: "bot", text: "❌ " + err.message }]);
    } finally { setBusy(false); }
  };

  const decide = async (p, action) => {
    setCards(c => ({ ...c, [p.proposal_id]: { ...c[p.proposal_id], state: "working" } }));
    try {
      if (action === "confirm") {
        const fill = await api.agentConfirm(p.proposal_id);
        setCards(c => ({ ...c, [p.proposal_id]: { ...c[p.proposal_id], state: "placed", fill } }));
        onTraded?.();
      } else {
        await api.agentCancel(p.proposal_id);
        setCards(c => ({ ...c, [p.proposal_id]: { ...c[p.proposal_id], state: "cancelled" } }));
      }
    } catch (err) {
      // No answer or a server error: the order may have gone through. Confirm again is safe
      // (it reuses the proposal's order id), so keep the buttons.
      const clear = err.status >= 400 && err.status < 500;
      setCards(c => ({ ...c, [p.proposal_id]: { ...c[p.proposal_id], state: clear ? "failed" : "pending", error: err.message } }));
    }
  };

  const box = { background:"#0b1220", border:"1px solid #1f2937", borderRadius:10, padding:12 };
  const btn = (bg) => ({ padding:"7px 14px", border:"none", borderRadius:8, background:bg, color:"#fff", fontWeight:600, cursor:"pointer", fontSize:12 });

  return (
    <div>
      <p style={{fontSize:12,color:"#9ca3af",margin:"0 0 10px"}}>
        Practice money and simulated prices only. The assistant prepares orders; nothing is placed until you press <strong>Confirm</strong>.
        It doesn't give tips or predictions, and it can't change your spending limits.
      </p>
      {status && !status.enabled && <div role="status" style={{...box,fontSize:12,color:"#fcd34d",marginBottom:10}}>
        The chat assistant is switched off right now. <button onClick={onUseResearch} style={{background:"none",border:"none",color:"#a5b4fc",cursor:"pointer",padding:0,fontSize:12,textDecoration:"underline"}}>Use the Research Assistant</button> or place orders in the Trade tab.
      </div>}
      <div aria-live="polite" style={{...box,minHeight:180,maxHeight:420,overflowY:"auto",display:"flex",flexDirection:"column",gap:8}}>
        {msgs.length === 0 && <div style={{fontSize:12,color:"#6b7280"}}>Try “buy 5 TCS”, “what's my cash?” or “how much would selling 10 ITC bring in?”</div>}
        {msgs.map((m, i) => (
          <div key={i} style={{alignSelf: m.who === "you" ? "flex-end" : "flex-start", maxWidth:"85%"}}>
            <div style={{fontSize:13,whiteSpace:"pre-wrap",padding:"8px 11px",borderRadius:10,background: m.who === "you" ? "#4f46e5" : "#1f2937",color:"#f9fafb"}}>{m.text}</div>
            {(m.proposals || []).map(id => { const p = cards[id]; if (!p) return null; return (
              <div key={id} style={{...box,marginTop:6,fontSize:12}}>
                <div style={{fontWeight:700,fontSize:13}}>{p.side === "BUY" ? "🟢 Buy" : "🔴 Sell"} {p.quantity} {p.ticker} · {p.product === "MIS" ? "intraday" : "delivery"}</div>
                <div style={{color:"#9ca3af",marginTop:4}}>About {rupees(p.price)} a share · charges {rupees(p.total_charges)} · {p.side === "BUY" ? "total" : "you receive"} about {rupees(p.net_amount)}</div>
                <div style={{color:"#6b7280",marginTop:2}}>The final price is the market price when you confirm. Expires in {p.expires_in_minutes} minutes.</div>
                {p.state === "pending" && <div style={{display:"flex",gap:8,marginTop:8}}>
                  <button style={btn("#059669")} onClick={() => decide(p, "confirm")}>Confirm</button>
                  <button style={btn("#374151")} onClick={() => decide(p, "cancel")}>Cancel</button>
                </div>}
                {p.state === "working" && <div style={{marginTop:8,color:"#9ca3af"}}>Working…</div>}
                {p.state === "placed" && <div role="status" style={{marginTop:8,color:"#34d399"}}>✅ {p.fill.message} · charges {rupees(p.fill.total_charges)}{p.fill.replayed ? " (already placed earlier, not placed again)" : ""}</div>}
                {p.state === "cancelled" && <div style={{marginTop:8,color:"#9ca3af"}}>Cancelled. Nothing was placed.</div>}
                {p.error && <div role="alert" style={{marginTop:6,color:"#f87171"}}>{p.error}</div>}
              </div>); })}
          </div>
        ))}
        {busy && <div style={{fontSize:12,color:"#6b7280"}}>Thinking…</div>}
        <div ref={end} />
      </div>
      <form onSubmit={send} style={{display:"flex",gap:8,marginTop:10}}>
        <label htmlFor="agent-input" style={{position:"absolute",left:-9999}}>Message the assistant</label>
        <input id="agent-input" value={text} onChange={e => setText(e.target.value)} maxLength={500} placeholder="e.g. buy 5 TCS"
          style={{flex:1,padding:"9px 11px",background:"#1f2937",border:"1px solid #374151",borderRadius:8,color:"#f9fafb",fontSize:13}} />
        <button type="submit" disabled={busy || !text.trim()} style={{...btn(busy || !text.trim() ? "#374151" : "#6366f1"),cursor: busy ? "wait" : "pointer"}}>Send</button>
      </form>
    </div>
  );
}

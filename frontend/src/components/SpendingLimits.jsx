import { useEffect, useState } from "react";
import { api } from "../services/api";

const rupees = n => "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });

// Your limits on practice buys. The server enforces them; this box only shows and changes them.
export default function SpendingLimits({ demo, inp, label }) {
  const [s, setS] = useState(null);
  const [f, setF] = useState({ per_order: "", per_day: "", password: "" });
  const [msg, setMsg] = useState({ kind: "", text: "" });
  const [busy, setBusy] = useState(false);

  const load = () => api.getLimits().then(v => {
    setS(v); setF(p => ({ ...p, per_order: String(v.per_order), per_day: String(v.per_day) }));
  }).catch(e => setMsg({ kind: "bad", text: e.message }));
  useEffect(() => { load(); }, []);

  const set = k => e => setF(p => ({ ...p, [k]: e.target.value }));
  const o = Number(f.per_order), d = Number(f.per_day);
  const valid = o > 0 && d > 0 && o <= d;
  const canSave = valid && f.password && !busy;

  const save = async e => {
    e.preventDefault();
    if (!canSave) return;
    setBusy(true); setMsg({ kind: "", text: "" });
    try {
      const v = await api.setLimits({ per_order: o, per_day: d, password: f.password });
      setS(v); setF({ per_order: String(v.per_order), per_day: String(v.per_day), password: "" });
      setMsg({ kind: "ok", text: v.pending ? `Saved. Lower limits apply now; higher ones start on ${v.pending.starts_on}.` : "Saved. The new limits apply now." });
    } catch (err) { setMsg({ kind: "bad", text: err.message }); }
    finally { setBusy(false); }
  };

  return (
    <div style={{borderTop:"1px solid #1f2937",marginTop:18,paddingTop:14}}>
      <h3 style={{fontSize:13,margin:0}}>Spending limits</h3>
      {s && <p style={{fontSize:12,color:"#9ca3af",margin:"6px 0 0"}}>
        Up to <strong style={{color:"#f9fafb"}}>{rupees(s.per_order)}</strong> per buy and <strong style={{color:"#f9fafb"}}>{rupees(s.per_day)}</strong> a day, charges included.
        Spent today: {rupees(s.spent_today)}, left: {rupees(s.left_today)}. Sells and SIP instalments don't count.
        {s.pending && <> Raised limits start on {s.pending.starts_on}.</>}
      </p>}
      {demo ? (
        <p style={{fontSize:12,color:"#9ca3af",margin:"6px 0 0"}}>The demo account keeps the standard limits.</p>
      ) : (
        <form onSubmit={save} noValidate>
          <label htmlFor="lim-order" style={label}>Per buy (₹)</label>
          <input id="lim-order" type="number" min="1" step="0.01" inputMode="decimal" style={inp} value={f.per_order} onChange={set("per_order")} />
          <label htmlFor="lim-day" style={label}>Per day (₹)</label>
          <input id="lim-day" type="number" min="1" step="0.01" inputMode="decimal" style={inp} value={f.per_day} onChange={set("per_day")} />
          {f.per_order && f.per_day && !valid && <div role="alert" style={{fontSize:11,color:"#f87171",marginTop:4}}>The per-buy limit can't be higher than the daily limit.</div>}
          <label htmlFor="lim-pw" style={label}>Your password</label>
          <input id="lim-pw" type="password" style={inp} value={f.password} onChange={set("password")} autoComplete="current-password" maxLength={128} />
          <div style={{fontSize:11,color:"#6b7280",marginTop:4}}>Lowering a limit works at once. Raising one starts tomorrow.</div>
          <button type="submit" disabled={!canSave}
            style={{marginTop:12,width:"100%",padding:10,background:canSave?"#6366f1":"#374151",border:"none",borderRadius:8,color:"#fff",fontWeight:600,cursor:canSave?"pointer":"not-allowed"}}>
            {busy ? "Saving..." : "Save limits"}
          </button>
        </form>
      )}
      <div aria-live="polite">
        {msg.text && <div role={msg.kind === "bad" ? "alert" : "status"} style={{marginTop:10,fontSize:12,color:msg.kind === "ok" ? "#34d399" : "#f87171"}}>{msg.text}</div>}
      </div>
    </div>
  );
}

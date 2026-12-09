// SIP vs lump sum: what the same money would have become, on past prices.
import { useEffect, useState } from "react";
import { LineChart, Line, XAxis, YAxis, Tooltip, Legend, ResponsiveContainer } from "recharts";
import { api } from "../services/api";

const inr = n => "₹" + Math.round(n || 0).toLocaleString("en-IN");
const pct = v => (v == null ? "—" : `${v >= 0 ? "+" : ""}${v}%`);
const colour = v => ({ color: (v || 0) >= 0 ? "#10b981" : "#ef4444" });
const short = n => (n >= 1e7 ? `${(n / 1e7).toFixed(1)}Cr` : n >= 1e5 ? `${(n / 1e5).toFixed(1)}L` : `${Math.round(n / 1e3)}k`);

const box = { background: "#111827", border: "1px solid #1f2937", borderRadius: 12, padding: 14, marginTop: 12 };
const title = { fontSize: 11, fontWeight: 500, color: "#6b7280", textTransform: "uppercase", letterSpacing: ".05em", marginBottom: 10 };
const field = { padding: "8px 10px", background: "#1f2937", border: "1px solid #374151", borderRadius: 8, color: "#f9fafb", fontSize: 12, boxSizing: "border-box", outline: "none" };
const label = { fontSize: 11, color: "#9ca3af", marginBottom: 4 };
const th = { color: "#6b7280", fontWeight: 400, padding: "5px 8px", textAlign: "left", borderBottom: "1px solid #1f2937" };
const td = { padding: "7px 8px", borderBottom: "1px solid #0a0d14" };

export default function SipVsLumpSum() {
  const [ticker, setTicker] = useState("RELIANCE");
  const [amount, setAmount] = useState("5000");
  const [years, setYears] = useState(5);
  const [stocks, setStocks] = useState([]);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    api.getStocks().then(s => setStocks((s || []).map(x => x.ticker))).catch(() => {});
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run(e) {
    e?.preventDefault();
    setLoading(true); setError("");
    try {
      setData(await api.sipVsLumpSum(ticker.trim().toUpperCase(), Number(amount), years));
    } catch (err) {
      setError(err.message); setData(null);
    } finally { setLoading(false); }
  }

  const rows = data && [
    ["Monthly SIP", data.sip, data.nifty50?.sip],
    ["Lump sum on day one", data.lump_sum, data.nifty50?.lump_sum],
  ];

  return (
    <div style={box}>
      <div style={title}>SIP vs lump sum: what if?</div>
      <form onSubmit={run} style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "flex-end" }}>
        <div><div style={label}>Stock</div>
          <input style={{ ...field, width: 130 }} list="svl-stocks" value={ticker} onChange={e => setTicker(e.target.value)} aria-label="Stock"/>
          <datalist id="svl-stocks">{stocks.map(t => <option key={t} value={t}/>)}</datalist>
        </div>
        <div><div style={label}>Every month (₹)</div>
          <input style={{ ...field, width: 120 }} type="number" min="500" max="1000000" step="500" value={amount} onChange={e => setAmount(e.target.value)} aria-label="Amount every month"/>
        </div>
        <div><div style={label}>Over the last</div>
          <div style={{ display: "flex", gap: 4 }}>
            {[1, 3, 5].map(y => (
              <button type="button" key={y} onClick={() => setYears(y)} aria-pressed={years === y}
                style={{ ...field, cursor: "pointer", background: years === y ? "#4338ca" : "#1f2937", color: years === y ? "#e0e7ff" : "#9ca3af" }}>
                {y} yr{y > 1 ? "s" : ""}
              </button>
            ))}
          </div>
        </div>
        <button type="submit" disabled={loading}
          style={{ padding: "8px 18px", background: "#4338ca", border: "none", borderRadius: 8, color: "#c7d2fe", fontWeight: 500, fontSize: 13, cursor: "pointer" }}>
          {loading ? "Working…" : "Compare"}
        </button>
      </form>

      {error && <div style={{ color: "#f87171", fontSize: 12, marginTop: 10 }}>{error}</div>}

      {data && <>
        <div style={{ fontSize: 13, margin: "14px 0 6px" }}>
          {inr(data.sip.invested)} into <b>{data.ticker}</b> from {data.start} ({data.instalments} months).{" "}
          {data.ahead
            ? <><b style={{ color: "#a5b4fc" }}>{data.ahead}</b> ends {inr(data.difference)} ahead.</>
            : <>Both end level.</>}
          <span style={{ color: "#6b7280" }}> Price then ₹{data.start_price}, now ₹{data.end_price}.</span>
        </div>

        <div style={{ width: "100%", height: 260 }}>
          <ResponsiveContainer>
            <LineChart data={data.series} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <XAxis dataKey="date" tick={{ fill: "#6b7280", fontSize: 10 }} tickFormatter={d => d.slice(0, 7)} minTickGap={40}/>
              <YAxis tick={{ fill: "#6b7280", fontSize: 10 }} tickFormatter={short} width={48}/>
              <Tooltip contentStyle={{ background: "#111827", border: "1px solid #374151", fontSize: 12 }} formatter={v => inr(v)}/>
              <Legend wrapperStyle={{ fontSize: 12 }}/>
              <Line type="monotone" dataKey="sip_value" name="SIP value" stroke="#10b981" dot={false} strokeWidth={2}/>
              <Line type="monotone" dataKey="lump_value" name="Lump sum value" stroke="#6366f1" dot={false} strokeWidth={2}/>
              <Line type="stepAfter" dataKey="invested_sip" name="SIP money put in so far" stroke="#6b7280" strokeDasharray="4 4" dot={false}/>
            </LineChart>
          </ResponsiveContainer>
        </div>

        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12, marginTop: 8 }}>
            <thead><tr>{["", "Put in", "Worth now", "Gain", "XIRR", "Charges", "Shares", "Same money in NIFTY 50"].map(h => <th key={h} style={th}>{h}</th>)}</tr></thead>
            <tbody>{rows.map(([name, s, n]) => (
              <tr key={name}>
                <td style={td}>{name}</td>
                <td style={td}>{inr(s.invested)}</td>
                <td style={td}>{inr(s.final_value)}</td>
                <td style={{ ...td, ...colour(s.gain) }}>{inr(s.gain)} ({pct(s.gain_pct)})</td>
                <td style={{ ...td, ...colour(s.xirr_pct) }}>{pct(s.xirr_pct)}</td>
                <td style={td}>{inr(s.charges)}</td>
                <td style={td}>{s.units}</td>
                <td style={td}>{n ? <>{inr(n.final_value)} <span style={colour(n.xirr_pct)}>({pct(n.xirr_pct)} XIRR)</span></> : "—"}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <div style={{ fontSize: 11, color: "#6b7280", marginTop: 8 }}>
          {data.explanation} Whole shares only; spare cash waits for the next buy and is counted in the value.
          Prices: {data.data_source}.
        </div>
      </>}
    </div>
  );
}

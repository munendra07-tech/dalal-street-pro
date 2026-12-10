// The page a signed-out visitor sees first: the 3D market city, what the demo
// does, and a one-click way in as a demo investor.
import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../services/api";
import CityFlat from "../components/three/CityFlat";
import { canUse3D, changePct, prefersReducedMotion, MIN_3D_WIDTH } from "../components/three/support";
import "../landing.css";

const City3D = lazy(() => import("../components/three/City3D"));
const REPO = "https://github.com/munendra07-tech/dalal-street-pro";

const inr = n => "₹" + parseFloat(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function useWide() {
  const [wide, setWide] = useState(() => canUse3D());
  useEffect(() => {
    const on = () => setWide(canUse3D());
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  return wide;
}

export default function Landing({ onSignIn, onLogin }) {
  const [stocks, setStocks] = useState([]);
  const [waking, setWaking] = useState(false);
  const [loadErr, setLoadErr] = useState(false);
  const [sel, setSel] = useState(null);
  const [still, setStill] = useState(prefersReducedMotion());
  const [flat, setFlat] = useState(false);
  const [paused, setPaused] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [profiles, setProfiles] = useState([]);
  const wide = useWide();
  const control = useRef({ angle: 0.6, target: 0.6, paused: false, still, flat: false, dragging: false });
  control.current.paused = paused;
  control.current.still = still;
  control.current.flat = flat;

  // The free API server sleeps when idle, so keep asking until it answers.
  useEffect(() => {
    let alive = true, timer;
    const load = () => api.getStocks()
      .then(list => { if (!alive) return; setWaking(false); setStocks(list.filter(s => s.current_price).slice(0, 60)); })
      .catch(e => {
        if (!alive) return;
        // Only a sleeping or overloaded server is worth waiting for; a 4xx will not fix itself.
        if (e.status > 0 && e.status < 500) { setLoadErr(true); return; }
        setWaking(true); timer = setTimeout(load, 5000);
      });
    load();
    api.guestProfiles().then(g => alive && setProfiles(g.enabled ? g.profiles : [])).catch(() => {});
    return () => { alive = false; clearTimeout(timer); };
  }, []);

  const movers = useMemo(() => stocks.map((s, i) => [i, Math.abs(changePct(s))]).sort((a, b) => b[1] - a[1]).slice(0, 4).map(m => m[0]), [stocks]);
  const pick = sel ?? movers[0];
  const cur = stocks[pick];
  const curPct = cur ? changePct(cur) : 0;

  const enter = async profile => {
    setBusy(true); setErr("");
    try {
      const data = await api.guestLogin(profile);
      onLogin({ ...data.user, portfolios: data.portfolios, demo: data.user?.demo || data.demo });
    } catch (e) {
      setErr(e.message); setBusy(false);
    }
  };
  const firstProfile = profiles[0]?.key || "investor";

  return (
    <div className="lp">
      <header className="lp-nav">
        <a className="brand" href="#top" aria-label="Dalal Street Pro, top of page">
          <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true"><rect x="1" y="1" width="30" height="30" rx="9" fill="rgba(56,189,248,.1)" stroke="#38bdf8" strokeWidth="1.5" /><path d="M8 22V16M13 22V12M18 22V15M23 22V8" stroke="#22e3a0" strokeWidth="2.4" strokeLinecap="round" /></svg>
          <span>Dalal Street Pro</span>
        </a>
        <nav aria-label="Page" className="lp-links">
          <a href="#features">Features</a><a href="#built">How it's built</a><a href={REPO}>GitHub</a>
          <button className="btn ghost" onClick={onSignIn}>Sign in</button>
        </nav>
      </header>

      {stocks.length > 0 && (
        <div className="tape" aria-label="Today's prices">
          <div className="tape-run" style={{ animationPlayState: still ? "paused" : "running" }}>
            {[0, 1].map(k => stocks.slice(0, 24).map(s => {
              const c = changePct(s);
              return <span key={k + s.ticker} aria-hidden={k === 1} className="mono">{s.ticker} <b style={{ color: c >= 0 ? "#2af5b0" : "#ff8fa3" }}>{c >= 0 ? "▲ +" : "▼ "}{c.toFixed(2)}%</b></span>;
            }))}
          </div>
        </div>
      )}

      <main id="top">
        <section className="hero">
          <div className="hero-copy">
            <span className="eyebrow"><i />Simulated NSE prices, updating live</span>
            <h1>Dalal Street,<br />rebuilt in <em>3D</em>.</h1>
            <p className="lead">
              {stocks.length || 50} NSE stocks rise as towers: the taller, the bigger today's move. Practise trading with real NSE charges,
              run SIPs and measure yourself against the NIFTY 50. No sign-up, no real money.
            </p>
            <div className="ctas">
              <button className="btn primary" disabled={busy} onClick={() => enter(firstProfile)}>{busy ? "Opening your demo…" : "Enter as a demo investor →"}</button>
              <a className="btn ghost" href="#features">See what's inside</a>
            </div>
            {err && <p role="alert" className="err">{err}</p>}
            <dl className="stats">
              <div><dt className="mono">{stocks.length || 50}</dt><dd>NSE stocks</dd></div>
              <div><dt className="mono">7</dt><dd>charges on every order</dd></div>
              <div><dt className="mono">197</dt><dd>automated tests</dd></div>
            </dl>
          </div>

          <div className="stage" onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}>
            {stocks.length === 0 ? (
              <div className="stage-wait" role="status">{loadErr ? "The market could not be loaded. You can still enter the demo." : waking ? "Waking up the market… the free server takes up to a minute." : "Loading the market…"}</div>
            ) : wide ? (
              <Suspense fallback={<div className="stage-wait" role="status">Building the city…</div>}>
                <City3D stocks={stocks} selected={pick} onSelect={setSel} control={control} />
              </Suspense>
            ) : (
              <CityFlat stocks={stocks} selected={pick} onSelect={setSel} />
            )}

            {cur && (
              <div className="readout" aria-live="polite">
                <div className="sector">{cur.sector}</div>
                <div className="readout-row">
                  <strong>{cur.ticker}</strong>
                  <span className="mono" style={{ color: curPct >= 0 ? "#2af5b0" : "#ff8fa3" }}>{curPct >= 0 ? "▲ +" : "▼ "}{curPct.toFixed(2)}%</span>
                </div>
                <div className="mono price">{inr(cur.current_price)} <span>· {cur.company}</span></div>
                <div className="hint">{wide ? "Point at a tower, drag to turn, or pick a top mover:" : "Tap a tile, or pick a top mover:"}</div>
                <div className="chips">
                  {movers.map(i => (
                    <button key={i} className="chip mono" aria-pressed={pick === i} onClick={() => setSel(i)}>{stocks[i].ticker}</button>
                  ))}
                </div>
              </div>
            )}

            {wide && stocks.length > 0 && (
              <div className="ctrl">
                <span className="legend"><i style={{ background: "#2af5b0" }} />up <i style={{ background: "#ff5c7a" }} />down</span>
                <button className="icon" aria-label="Turn left" onClick={() => { control.current.target -= 0.5; }}>‹</button>
                <button className="icon" aria-label="Turn right" onClick={() => { control.current.target += 0.5; }}>›</button>
                <button className="icon" aria-label={still ? "Play motion" : "Pause motion"} onClick={() => setStill(s => !s)}>{still ? "▶" : "❚❚"}</button>
                <button className="btn small" aria-pressed={flat} onClick={() => setFlat(f => !f)}>{flat ? "3D view" : "Flat view"}</button>
              </div>
            )}
          </div>
        </section>

        <section id="features" className="section">
          <span className="kicker">Inside the demo</span>
          <h2>The maths real investors care about, shown before you click.</h2>
          <div className="cards">
            <article className="card">
              <div className="viz receipt mono">
                <div><span>Example: buy 10 shares</span><span>₹39,067.50</span></div>
                <div><span>STT</span><span>₹39.07</span></div>
                <div><span>Stamp duty</span><span>₹5.86</span></div>
                <div><span>Exchange · SEBI · GST</span><span>₹1.46</span></div>
                <div className="total"><span>You pay</span><span>₹39,113.89</span></div>
              </div>
              <h3>Every charge, before you confirm</h3>
              <p>STT, exchange fee, SEBI fee, stamp duty, GST and DP charge, worked out as you type.</p>
            </article>
            <article className="card">
              <svg className="viz" viewBox="0 0 320 120" aria-hidden="true">
                <path d="M10 70 C60 50 90 40 130 52 S200 36 240 24 S290 12 310 10" fill="none" stroke="#818cf8" strokeWidth="2.5" />
                <path d="M10 112 C70 104 110 92 160 80 S250 56 310 44" fill="none" stroke="#2af5b0" strokeWidth="2.5" />
                <path d="M10 112 L310 78" fill="none" stroke="#64748b" strokeDasharray="4 5" />
                <text x="150" y="34" fill="#c7d2fe" fontSize="12">Lump sum</text><text x="250" y="68" fill="#a7f3d0" fontSize="12">SIP</text>
              </svg>
              <h3>SIP vs lump sum, side by side</h3>
              <p>Same money, two strategies, 1 to 5 years of prices, with XIRR and the NIFTY 50 for comparison.</p>
            </article>
            <article className="card">
              <div className="viz bars">
                <div><span>STCG · 20%</span><i style={{ width: "42%", background: "#fbbf24" }} /></div>
                <div><span>LTCG · 12.5% above ₹1.25L</span><i style={{ width: "78%", background: "#2af5b0" }} /></div>
              </div>
              <h3>A tax report that matches lots</h3>
              <p>FIFO lot matching, STCG and LTCG under the current rules, loss set-off and a CSV for each financial year.</p>
            </article>
          </div>
        </section>

        <section id="built" className="section">
          <span className="kicker">Under the hood</span>
          <h2>Built like a real trading back end.</h2>
          <ol className="flow">
            {[["React + three.js", "This site, the 3D city and charts"], ["FastAPI + scheduler", "Prices, orders, SIPs, alerts"], ["PostgreSQL 16", "Locked transactions, no double spend"], ["197 tests in CI", "Charges, tax lots, XIRR, security"]].map(([t, d]) => (
              <li key={t}><strong>{t}</strong><span>{d}</span></li>
            ))}
          </ol>
        </section>

        <section className="band">
          <div>
            <h2>Take a demo portfolio for a spin.</h2>
            <p>Three demo investors, ready to trade. Everything resets every night.</p>
          </div>
          <div className="ctas">
            {(profiles.length ? profiles : [{ key: "investor", label: "Long-term investor" }]).map(p => (
              <button key={p.key} className="btn primary" disabled={busy} onClick={() => enter(p.key)}>{p.label}</button>
            ))}
          </div>
        </section>
        <p className="disclaimer">Simulated prices for learning. Not investment advice. {!wide && window.innerWidth < MIN_3D_WIDTH ? "Open on a larger screen for the 3D city." : ""}</p>
      </main>
    </div>
  );
}

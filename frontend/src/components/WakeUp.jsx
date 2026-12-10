// Shown while the free API server wakes up (it sleeps after 15 minutes idle,
// and the first request can take up to a minute), and if it does not wake.
import { useEffect, useState } from "react";
import "../landing.css";

export const GIVE_UP_SECONDS = 90;

export default function WakeUp({ failed, onRetry }) {
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    if (failed) return;
    const t = setInterval(() => setSecs(s => s + 1), 1000);
    return () => clearInterval(t);
  }, [failed]);

  return (
    <main className="lp wake">
      <div className="wake-box">
        <div className="wake-city" aria-hidden="true">
          {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map(i => <i key={i} style={{ animationDelay: `${i * 0.16}s`, height: 30 + ((i * 37) % 60) }} />)}
        </div>
        {failed ? <>
          <h1>The server is taking longer than usual</h1>
          <p>It has been more than {GIVE_UP_SECONDS} seconds. Nothing is lost. Try again, or come back in a few minutes.</p>
          <div className="ctas" style={{ justifyContent: "center" }}>
            <button className="btn primary" onClick={onRetry}>Try again</button>
            <a className="btn ghost" href="https://github.com/munendra07-tech/dalal-street-pro">See the code on GitHub</a>
          </div>
        </> : <>
          <h1>Waking up the market…</h1>
          <p>The demo runs on a free server that sleeps when nobody is visiting. The first visit takes up to a minute; after that it's instant.</p>
          <ol className="wake-steps">
            <li className="done"><span aria-hidden="true">✓</span>Site loaded</li>
            <li className="now"><span className="spin" aria-hidden="true" />Starting the API server <span className="mono">{Math.floor(secs / 60)}:{String(secs % 60).padStart(2, "0")}</span></li>
            <li><span className="dot" aria-hidden="true" />Opening the market</li>
          </ol>
        </>}
      </div>
    </main>
  );
}

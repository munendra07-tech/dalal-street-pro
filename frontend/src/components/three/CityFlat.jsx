// The 2D version of the market city, for phones and browsers without WebGL:
// a heatmap where a brighter tile means a bigger move today.
import { changePct } from "./support";

export default function CityFlat({ stocks, selected, onSelect }) {
  return (
    <div className="flatcity" role="list" aria-label="Today's moves">
      {stocks.map((s, i) => {
        const c = changePct(s);
        const k = Math.min(1, Math.abs(c) / 4);
        const bg = c >= 0 ? `hsl(160 85% ${18 + k * 16}%)` : `hsl(348 70% ${28 + k * 12}%)`;
        return (
          <button key={s.ticker} role="listitem" onClick={() => onSelect(i)} aria-pressed={selected === i}
            className="flattile" style={{ background: bg, outline: selected === i ? "2px solid #fff" : "none" }}>
            <span className="flatname">{s.ticker}</span>
            <span className="mono">{c >= 0 ? "+" : ""}{c.toFixed(1)}%</span>
          </button>
        );
      })}
    </div>
  );
}

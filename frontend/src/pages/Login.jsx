import { useEffect, useMemo, useState } from "react";
import { api } from "../services/api";

// Same rules as the server (app/security.py password_problems). The server has the
// final say; these give instant feedback while typing.
const PASSWORD_MIN = 10;
function passwordChecks(pw, username, email) {
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter(r => r.test(pw)).length;
  const lower = pw.toLowerCase();
  const local = (email || "").split("@")[0];
  const containsName = [username, local].some(p => p && p.length >= 3 && lower.includes(p.toLowerCase()));
  return [
    { ok: pw.length >= PASSWORD_MIN, text: `At least ${PASSWORD_MIN} characters` },
    { ok: classes >= 3, text: "Three of: lowercase, uppercase, number, symbol" },
    { ok: pw.length > 0 && !containsName, text: "Doesn't contain your username or email" },
    { ok: pw.length > 0 && !/(.)\1{3,}/.test(pw), text: "No character repeated 4+ times in a row" },
  ];
}

const USERNAME_RE = /^[A-Za-z0-9][A-Za-z0-9_.]{2,29}$/;
const EMAIL_RE = /^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$/;

const colors = { bg:"#04060d", card:"rgba(17,24,39,.82)", line:"#1f2937", field:"#1f2937", fieldLine:"#374151",
  text:"#f9fafb", muted:"#9ca3af", faint:"#6b7280", accent:"#6366f1", bad:"#f87171", good:"#34d399" };

export default function Login({ onLogin, notice, onBack }) {
  const [mode, setMode] = useState("login");
  const [f, setF] = useState({ username:"", email:"", password:"", confirm:"", phone:"", risk_profile:"MODERATE" });
  const [touched, setTouched] = useState({});
  const [err, setErr] = useState("");
  const [problems, setProblems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [showPw, setShowPw] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const [guest, setGuest] = useState({ enabled: false, profiles: [] });

  useEffect(() => { api.guestProfiles().then(setGuest).catch(() => {}); }, []);

  const set = k => e => { setF(p => ({ ...p, [k]: e.target.value })); setErr(""); setProblems([]); };
  const blur = k => () => setTouched(t => ({ ...t, [k]: true }));
  const isRegister = mode === "register";

  const checks = useMemo(() => passwordChecks(f.password, f.username, f.email), [f.password, f.username, f.email]);
  const fieldErrors = {
    username: !f.username.trim() ? "Enter your username."
      : isRegister && !USERNAME_RE.test(f.username.trim()) ? "3-30 characters: letters, numbers, dots, underscores." : "",
    email: isRegister && !EMAIL_RE.test(f.email.trim()) ? "Enter a valid email address." : "",
    phone: isRegister && f.phone && !/^\+?\d{10,14}$/.test(f.phone.replace(/[\s-]/g, "")) ? "Enter a valid phone number, or leave it empty." : "",
    password: !f.password ? "Enter your password."
      : isRegister && !checks.every(c => c.ok) ? "Your password doesn't meet the rules below." : "",
    confirm: isRegister && f.confirm !== f.password ? "Passwords don't match." : "",
  };
  const activeFields = isRegister ? ["username", "email", "phone", "password", "confirm"] : ["username", "password"];
  const formValid = activeFields.every(k => !fieldErrors[k]);

  const switchMode = () => {
    setMode(m => (m === "login" ? "register" : "login"));
    setErr(""); setProblems([]); setTouched({}); setF(p => ({ ...p, password: "", confirm: "" }));
  };

  const finish = data => onLogin({ ...data.user, portfolios: data.portfolios, demo: data.user?.demo || data.demo });

  const submit = async e => {
    e.preventDefault();
    setTouched(Object.fromEntries(activeFields.map(k => [k, true])));
    if (!formValid || loading) return;
    setErr(""); setProblems([]); setLoading(true);
    try {
      const data = isRegister
        ? await api.register({ username: f.username.trim(), email: f.email.trim(), password: f.password,
                               phone: f.phone.replace(/[\s-]/g, ""), risk_profile: f.risk_profile })
        : await api.login(f.username.trim(), f.password);
      finish(data);
    } catch (e2) {
      setErr(e2.problems ? "Choose a stronger password:" : e2.message);
      setProblems(e2.problems || []);
      setF(p => ({ ...p, password: isRegister ? p.password : "" }));
      if (!isRegister) setTouched(t => ({ ...t, password: false }));  // show the server's message, not "enter your password"
    } finally {
      setLoading(false);
    }
  };

  const tryDemo = async profile => {
    setErr(""); setProblems([]); setLoading(true);
    try { finish(await api.guestLogin(profile)); }
    catch (e2) { setErr(e2.message); }
    finally { setLoading(false); }
  };

  const capsCheck = e => setCapsLock(e.getModifierState?.("CapsLock") || false);

  const inp = bad => ({ width:"100%", padding:"10px 12px", background:colors.field, border:`1px solid ${bad ? colors.bad : colors.fieldLine}`,
    borderRadius:8, color:colors.text, fontSize:13, outline:"none", boxSizing:"border-box" });
  const label = { display:"block", fontSize:12, color:colors.muted, marginBottom:5, marginTop:12 };
  const hint = { fontSize:11, color:colors.bad, marginTop:4 };

  // A plain function, not a component: a component defined in here would be recreated
  // on every render and the input would lose focus after each keystroke.
  const field = (id, text, children) => (
    <div key={id}>
      <label htmlFor={id} style={label}>{text}</label>
      {children}
      {touched[id] && fieldErrors[id] && <div id={`${id}-error`} role="alert" style={hint}>{fieldErrors[id]}</div>}
    </div>
  );

  return (
    <main style={{minHeight:"100vh",background:"radial-gradient(900px 500px at 80% 0%,rgba(34,211,238,.12),transparent 60%),radial-gradient(800px 500px at 0% 80%,rgba(129,140,248,.12),transparent 60%),"+colors.bg,display:"flex",flexDirection:"column",alignItems:"center",justifyContent:"center",fontFamily:"Inter,system-ui,sans-serif",padding:16}}>
      {onBack && <button type="button" onClick={onBack} style={{alignSelf:"center",width:"100%",maxWidth:380,minHeight:44,marginBottom:8,background:"none",border:"none",color:"#93c5fd",fontSize:13,cursor:"pointer",textAlign:"left",padding:0}}>← Back to the 3D market</button>}
      <div style={{background:colors.card,border:"1px solid rgba(148,163,184,.18)",borderRadius:20,padding:32,width:"100%",maxWidth:380,boxShadow:"0 30px 80px rgba(0,0,0,.6)",backdropFilter:"blur(14px)"}}>
        <div aria-hidden="true" style={{fontSize:32,marginBottom:8}}>📈</div>
        <h1 style={{fontSize:24,fontWeight:700,fontFamily:"'Space Grotesk',Inter,sans-serif",color:colors.text,margin:"0 0 4px"}}>Dalal Street Pro</h1>
        <div style={{fontSize:13,color:colors.faint,marginBottom:20}}>Portfolio tracker for Indian stocks · demo</div>

        {notice && <div role="status" style={{marginBottom:16,padding:"8px 12px",borderRadius:8,background:"rgba(99,102,241,.12)",color:"#c7d2fe",fontSize:12}}>{notice}</div>}

        {guest.enabled && !isRegister && (
          <section aria-label="Try the demo" style={{marginBottom:20,padding:12,border:"1px solid #312e81",borderRadius:10,background:"rgba(99,102,241,.08)"}}>
            <div style={{fontSize:12,color:"#c7d2fe",fontWeight:600,marginBottom:8}}>Try the demo, no sign-up</div>
            <div style={{display:"flex",gap:6,flexWrap:"wrap"}}>
              {guest.profiles.map(p => (
                <button key={p.key} type="button" disabled={loading} onClick={() => tryDemo(p.key)}
                  style={{flex:"1 1 auto",padding:"8px 10px",background:colors.field,border:"1px solid #4f46e5",borderRadius:8,color:"#e0e7ff",fontSize:12,cursor:"pointer"}}>
                  {p.label}
                </button>
              ))}
            </div>
            <div style={{fontSize:11,color:"#818cf8",marginTop:8}}>Simulated prices · demo data resets every night</div>
          </section>
        )}

        <h2 style={{fontSize:14,color:colors.text,margin:"0 0 4px",fontWeight:600}}>{isRegister ? "Create your account" : "Sign in"}</h2>

        <form onSubmit={submit} noValidate>
          {field("username", "Username", <>
            <input id="username" name="username" style={inp(touched.username && fieldErrors.username)} value={f.username}
              onChange={set("username")} onBlur={blur("username")} autoComplete="username" autoCapitalize="none"
              spellCheck={false} maxLength={30} aria-invalid={!!(touched.username && fieldErrors.username)}
              aria-describedby="username-error" />
          </>)}

          {isRegister && <>
            {field("email", "Email", <>
              <input id="email" name="email" type="email" style={inp(touched.email && fieldErrors.email)} value={f.email}
                onChange={set("email")} onBlur={blur("email")} autoComplete="email" maxLength={100}
                aria-invalid={!!(touched.email && fieldErrors.email)} aria-describedby="email-error" />
            </>)}
            {field("phone", "Phone (optional)", <>
              <input id="phone" name="phone" type="tel" style={inp(touched.phone && fieldErrors.phone)} value={f.phone}
                onChange={set("phone")} onBlur={blur("phone")} autoComplete="tel" maxLength={15}
                aria-invalid={!!(touched.phone && fieldErrors.phone)} aria-describedby="phone-error" />
            </>)}
            <div>
              <label htmlFor="risk" style={label}>Risk profile</label>
              <select id="risk" style={{...inp(false),appearance:"none"}} value={f.risk_profile} onChange={set("risk_profile")}>
                <option value="CONSERVATIVE">Conservative</option><option value="MODERATE">Moderate</option><option value="AGGRESSIVE">Aggressive</option>
              </select>
            </div>
          </>}

          {field("password", "Password", <>
            <div style={{position:"relative"}}>
              <input id="password" name="password" type={showPw ? "text" : "password"} style={{...inp(touched.password && fieldErrors.password), paddingRight:60}}
                value={f.password} onChange={set("password")} onBlur={blur("password")} onKeyUp={capsCheck} onKeyDown={capsCheck}
                autoComplete={isRegister ? "new-password" : "current-password"} maxLength={128}
                aria-invalid={!!(touched.password && fieldErrors.password)} aria-describedby="password-error password-rules" />
              <button type="button" onClick={() => setShowPw(s => !s)} aria-label={showPw ? "Hide password" : "Show password"}
                style={{position:"absolute",right:6,top:"50%",transform:"translateY(-50%)",background:"none",border:"none",color:colors.muted,fontSize:11,cursor:"pointer",padding:"4px 6px"}}>
                {showPw ? "Hide" : "Show"}
              </button>
            </div>
            {capsLock && <div role="status" style={{fontSize:11,color:"#fbbf24",marginTop:4}}>Caps Lock is on.</div>}
          </>)}

          {isRegister && <>
            <ul id="password-rules" aria-label="Password rules" style={{listStyle:"none",padding:0,margin:"8px 0 0",fontSize:11}}>
              {checks.map(c => (
                <li key={c.text} style={{color: c.ok ? colors.good : colors.faint, marginBottom:2}}>
                  <span aria-hidden="true">{c.ok ? "✓" : "○"}</span> {c.text}
                  <span style={{position:"absolute",left:-9999}}>{c.ok ? " (met)" : " (not met)"}</span>
                </li>
              ))}
            </ul>
            {field("confirm", "Confirm password", <>
              <input id="confirm" name="confirm" type={showPw ? "text" : "password"} style={inp(touched.confirm && fieldErrors.confirm)}
                value={f.confirm} onChange={set("confirm")} onBlur={blur("confirm")} autoComplete="new-password" maxLength={128}
                aria-invalid={!!(touched.confirm && fieldErrors.confirm)} aria-describedby="confirm-error" />
            </>)}
          </>}

          <div aria-live="assertive">
            {err && <div role="alert" style={{color:colors.bad,fontSize:12,marginTop:12}}>
              {err}
              {problems.length > 0 && <ul style={{margin:"4px 0 0",paddingLeft:18}}>{problems.map(p => <li key={p}>{p}</li>)}</ul>}
            </div>}
          </div>

          <button type="submit" disabled={loading}
            style={{width:"100%",padding:12,marginTop:16,background:"linear-gradient(135deg,#22d3ee,#818cf8)",border:"none",borderRadius:10,color:"#04060d",fontWeight:600,fontSize:14,cursor:loading?"wait":"pointer",opacity:loading?.7:1}}>
            {loading ? "Please wait..." : isRegister ? "Create account" : "Sign in"}
          </button>
        </form>

        <div style={{textAlign:"center",marginTop:12,fontSize:12,color:colors.faint}}>
          {isRegister ? "Already have an account? " : "New here? "}
          <button type="button" style={{color:colors.accent,background:"none",border:"none",cursor:"pointer",fontSize:12,padding:0}} onClick={switchMode}>
            {isRegister ? "Sign in" : "Create an account"}
          </button>
        </div>

        <div style={{display:"flex",gap:6,marginTop:14,flexWrap:"wrap"}}>
          {["Simulated prices","FIFO tax engine","Secure sessions","SIP tracker"].map(t => (
            <span key={t} style={{fontSize:10,padding:"2px 8px",borderRadius:99,background:colors.field,color:colors.faint}}>{t}</span>
          ))}
        </div>
      </div>
    </main>
  );
}

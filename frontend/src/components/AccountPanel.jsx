import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import SpendingLimits from "./SpendingLimits";

const PASSWORD_MIN = 10;
const meetsRules = (pw, username) => {
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter(r => r.test(pw)).length;
  return pw.length >= PASSWORD_MIN && classes >= 3 && !/(.)\1{3,}/.test(pw)
    && !(username && pw.toLowerCase().includes(username.toLowerCase()));
};

export default function AccountPanel({ user, onClose, onSignedOut }) {
  const [f, setF] = useState({ current: "", next: "", confirm: "" });
  const [msg, setMsg] = useState({ kind: "", text: "", problems: [] });
  const [busy, setBusy] = useState(false);
  const first = useRef(null);

  useEffect(() => {
    first.current?.focus();
    const onKey = e => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const set = k => e => setF(p => ({ ...p, [k]: e.target.value }));
  const canSubmit = f.current && meetsRules(f.next, user.username) && f.next === f.confirm && !busy;

  const change = async e => {
    e.preventDefault();
    if (!canSubmit) return;
    setBusy(true); setMsg({ kind: "", text: "", problems: [] });
    try {
      await api.changePassword(f.current, f.next);
      setF({ current: "", next: "", confirm: "" });
      setMsg({ kind: "ok", text: "Password changed. Other devices have been signed out.", problems: [] });
    } catch (err) {
      setMsg({ kind: "bad", text: err.problems ? "Choose a stronger password:" : err.message, problems: err.problems || [] });
    } finally { setBusy(false); }
  };

  const signOutEverywhere = async () => {
    if (!window.confirm("Sign out on every device, including this one?")) return;
    setBusy(true);
    try { await api.logoutAll(); onSignedOut("You've been signed out on all devices."); }
    catch (err) { setMsg({ kind: "bad", text: err.message, problems: [] }); setBusy(false); }
  };

  const inp = { width:"100%", padding:"9px 11px", background:"#1f2937", border:"1px solid #374151", borderRadius:8, color:"#f9fafb", fontSize:13, boxSizing:"border-box" };
  const label = { display:"block", fontSize:12, color:"#9ca3af", margin:"10px 0 4px" };
  const lastLogin = user.last_login_at ? new Date(user.last_login_at).toLocaleString("en-IN") : "—";

  return (
    <div role="presentation" onClick={onClose}
      style={{position:"fixed",inset:0,background:"rgba(0,0,0,.6)",display:"flex",alignItems:"center",justifyContent:"center",zIndex:50,padding:16}}>
      <div role="dialog" aria-modal="true" aria-labelledby="account-title" onClick={e => e.stopPropagation()}
        style={{background:"#111827",border:"1px solid #1f2937",borderRadius:14,padding:24,width:"100%",maxWidth:400,maxHeight:"90vh",overflowY:"auto",color:"#f9fafb",fontFamily:"system-ui"}}>
        <div style={{display:"flex",justifyContent:"space-between",alignItems:"center"}}>
          <h2 id="account-title" style={{fontSize:16,margin:0}}>Account & security</h2>
          <button onClick={onClose} aria-label="Close" style={{background:"none",border:"none",color:"#9ca3af",fontSize:18,cursor:"pointer"}}>×</button>
        </div>
        <div style={{fontSize:12,color:"#9ca3af",marginTop:8}}>
          Signed in as <strong style={{color:"#f9fafb"}}>{user.username}</strong>
          {user.email && !user.demo && <> · {user.email}</>}
          {!user.demo && <div style={{marginTop:2}}>Last sign-in: {lastLogin}</div>}
        </div>

        {user.demo ? (
          <p style={{fontSize:12,color:"#c7d2fe",background:"rgba(99,102,241,.12)",padding:10,borderRadius:8,marginTop:16}}>
            This is a shared demo account, so its password and sessions can't be changed. Create your own account to use these settings.
          </p>
        ) : <>
          <form onSubmit={change} noValidate style={{marginTop:12}}>
            <h3 style={{fontSize:13,margin:"8px 0 0"}}>Change password</h3>
            <input type="text" name="username" autoComplete="username" value={user.username} readOnly hidden />
            <label htmlFor="pw-current" style={label}>Current password</label>
            <input id="pw-current" ref={first} type="password" style={inp} value={f.current} onChange={set("current")} autoComplete="current-password" maxLength={128} />
            <label htmlFor="pw-new" style={label}>New password</label>
            <input id="pw-new" type="password" style={inp} value={f.next} onChange={set("next")} autoComplete="new-password" maxLength={128} aria-describedby="pw-new-help" />
            <div id="pw-new-help" style={{fontSize:11,color: f.next && !meetsRules(f.next, user.username) ? "#f87171" : "#6b7280",marginTop:4}}>
              At least {PASSWORD_MIN} characters, with three of: lowercase, uppercase, number, symbol.
            </div>
            <label htmlFor="pw-confirm" style={label}>Confirm new password</label>
            <input id="pw-confirm" type="password" style={inp} value={f.confirm} onChange={set("confirm")} autoComplete="new-password" maxLength={128} />
            {f.confirm && f.confirm !== f.next && <div role="alert" style={{fontSize:11,color:"#f87171",marginTop:4}}>Passwords don't match.</div>}
            <button type="submit" disabled={!canSubmit}
              style={{marginTop:14,width:"100%",padding:10,background:canSubmit?"#6366f1":"#374151",border:"none",borderRadius:8,color:"#fff",fontWeight:600,cursor:canSubmit?"pointer":"not-allowed"}}>
              {busy ? "Saving..." : "Change password"}
            </button>
          </form>

          <div style={{borderTop:"1px solid #1f2937",marginTop:18,paddingTop:14}}>
            <h3 style={{fontSize:13,margin:0}}>Sessions</h3>
            <p style={{fontSize:12,color:"#9ca3af",margin:"6px 0 10px"}}>Lost a device, or signed in on a shared computer? End every session at once.</p>
            <button onClick={signOutEverywhere} disabled={busy}
              style={{padding:"8px 12px",background:"none",border:"1px solid #7f1d1d",borderRadius:8,color:"#fca5a5",fontSize:12,cursor:"pointer"}}>
              Sign out of all devices
            </button>
          </div>
        </>}

        <SpendingLimits demo={user.demo} inp={inp} label={label} />

        <div aria-live="polite">
          {msg.text && <div role={msg.kind === "bad" ? "alert" : "status"} style={{marginTop:14,fontSize:12,color:msg.kind === "ok" ? "#34d399" : "#f87171"}}>
            {msg.text}
            {msg.problems.length > 0 && <ul style={{margin:"4px 0 0",paddingLeft:18}}>{msg.problems.map(p => <li key={p}>{p}</li>)}</ul>}
          </div>}
        </div>
      </div>
    </div>
  );
}

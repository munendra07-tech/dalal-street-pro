import { useState, useEffect, useRef, useCallback } from "react";
import { api, onSessionExpired } from "./services/api";
import Login from "./pages/Login";
import Landing from "./pages/Landing";
import Dashboard from "./pages/Dashboard";
import WakeUp, { GIVE_UP_SECONDS } from "./components/WakeUp";

// Show the wake-up screen only when the server is slow, so a fast answer never flashes it.
const SHOW_WAKE_AFTER_MS = 1500;
const RETRY_MS = 4000;

export default function App() {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [slow, setSlow] = useState(false);
  const [failed, setFailed] = useState(false);
  const [view, setView] = useState("landing");
  const [notice, setNotice] = useState("");
  const started = useRef(0);

  // The session is an httpOnly cookie: ask the API who we are, waiting for a sleeping server.
  const check = useCallback(() => {
    let alive = true, timer;
    started.current = Date.now();
    setLoading(true); setFailed(false); setSlow(false);
    const slowTimer = setTimeout(() => alive && setSlow(true), SHOW_WAKE_AFTER_MS);
    const ask = () => api.me()
      .then(u => { if (alive) { setUser(u); setLoading(false); } })
      .catch(e => {
        if (!alive) return;
        // 401/403 means the server is up and the visitor is simply signed out.
        if (e.status === 401 || e.status === 403) { setUser(null); setLoading(false); return; }
        // No answer, or 502/503/504, means it is still waking up.
        if (Date.now() - started.current > GIVE_UP_SECONDS * 1000) { setFailed(true); return; }
        timer = setTimeout(ask, RETRY_MS);
      });
    ask();
    return () => { alive = false; clearTimeout(timer); clearTimeout(slowTimer); };
  }, []);

  useEffect(() => {
    // Older versions kept the token in localStorage; remove it so it can't be read by any script.
    localStorage.removeItem("token");
    return check();
  }, [check]);

  // Only someone who was signed in can have their session end. A first visit is just signed out.
  useEffect(() => {
    onSessionExpired(user ? () => { setUser(null); setView("login"); setNotice("Your session ended. Please sign in again."); } : () => {});
  }, [user]);

  const logout = async () => {
    await api.logout();
    setUser(null);
    setView("login");
    setNotice("You've signed out.");
  };

  if (loading) {
    if (failed) return <WakeUp failed onRetry={check} />;
    return slow ? <WakeUp /> : <div style={{ minHeight: "100vh", background: "#04060d" }} aria-busy="true" />;
  }
  if (user) return <Dashboard user={user} onLogout={logout} onSignedOut={m => { setUser(null); setView("login"); setNotice(m); }} />;
  if (view === "login") return <Login notice={notice} onBack={() => { setNotice(""); setView("landing"); }} onLogin={u => { setNotice(""); setUser(u); }} />;
  return <Landing onSignIn={() => setView("login")} onLogin={setUser} />;
}

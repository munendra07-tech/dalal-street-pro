import { useState, useEffect } from "react";
import { api, onSessionExpired } from "./services/api";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";

export default function App() {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    // Older versions kept the token in localStorage; remove it so it can't be read by any script.
    localStorage.removeItem("token");
    // The session is an httpOnly cookie: ask the API who we are.
    api.me().then(setUser).catch(() => setUser(null)).finally(() => setLoading(false));
  }, []);

  // Only someone who was signed in can have their session end. A first visit is just signed out.
  useEffect(() => {
    onSessionExpired(user ? () => { setUser(null); setNotice("Your session ended. Please sign in again."); } : () => {});
  }, [user]);

  const logout = async () => {
    await api.logout();
    setUser(null);
    setNotice("You've signed out.");
  };

  if (loading) {
    return <div style={{display:"flex",alignItems:"center",justifyContent:"center",height:"100vh",background:"#0a0d14",color:"#fff"}}>Loading...</div>;
  }
  return user
    ? <Dashboard user={user} onLogout={logout} onSignedOut={m => { setUser(null); setNotice(m); }} />
    : <Login notice={notice} onLogin={u => { setNotice(""); setUser(u); }} />;
}

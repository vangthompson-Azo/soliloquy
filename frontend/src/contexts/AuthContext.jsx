import React, { createContext, useContext, useEffect, useState } from "react";
import api from "../lib/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  // pf_user is a non-sensitive UI cache (display name + email + avatar). Auth state
  // is the httpOnly cookie. The cache prevents a 1-frame "logged out" flicker on
  // page load while /auth/me is in flight.
  const [user, setUser] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("pf_user")) || null;
    } catch {
      return null;
    }
  });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .get("/auth/me")
      .then((r) => {
        setUser(r.data);
        try { localStorage.setItem("pf_user", JSON.stringify(r.data)); } catch { /* ignore */ }
      })
      .catch(() => {
        try { localStorage.removeItem("pf_user"); } catch { /* ignore */ }
        setUser(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const login = async (email, password, remember = true) => {
    const { data } = await api.post("/auth/login", { email, password, remember });
    // Sync barrier: round-trip /auth/me with the new cookie so the browser
    // has fully committed Set-Cookie before any subsequent page-level fetch
    // (e.g. Library /personas) fires. Fixes the "empty library on first login"
    // race where the cookie hadn't propagated by the time the next request flew.
    try { await api.get("/auth/me"); } catch { /* tolerate; data.user already trusted */ }
    try { localStorage.setItem("pf_user", JSON.stringify(data.user)); } catch { /* ignore */ }
    setUser(data.user);
  };

  const register = async (email, password, display_name, referral_code, remember = true) => {
    const payload = { email, password, display_name, remember };
    if (referral_code) payload.referral_code = referral_code;
    const { data } = await api.post("/auth/register", payload);
    try { await api.get("/auth/me"); } catch { /* tolerate */ }
    try { localStorage.setItem("pf_user", JSON.stringify(data.user)); } catch { /* ignore */ }
    setUser(data.user);
  };

  const logout = async () => {
    try { await api.post("/auth/logout"); } catch { /* ignore */ }
    try { localStorage.removeItem("pf_user"); } catch { /* ignore */ }
    setUser(null);
  };

  // Allow other components (e.g. Settings avatar upload) to refresh local user state
  const refresh = async () => {
    try {
      const r = await api.get("/auth/me");
      setUser(r.data);
      try { localStorage.setItem("pf_user", JSON.stringify(r.data)); } catch { /* ignore */ }
      return r.data;
    } catch {
      return null;
    }
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, refresh, setUser }}>
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);

import React, { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { toast } from "sonner";
import { ArrowRight, Gift } from "@phosphor-icons/react";

export default function Auth() {
  const [params] = useSearchParams();
  const initialMode = params.get("mode") === "login" ? "login" : "register";
  const [mode, setMode] = useState(initialMode);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [referralCode, setReferralCode] = useState("");
  // "Remember me" — when checked, the cookie persists for 7 days. When
  // unchecked, the browser drops it on window close. Default ON to match
  // the existing UX; users opt OUT on shared / public devices.
  const [remember, setRemember] = useState(true);
  const { user, login, register } = useAuth();
  const navigate = useNavigate();

  // Pick up ?ref=CODE on first render and persist for the duration of the session
  // so users can still come back via /auth without the query param.
  useEffect(() => {
    const fromUrl = (params.get("ref") || "").trim().toUpperCase();
    if (fromUrl) {
      setReferralCode(fromUrl);
      try { sessionStorage.setItem("sl_ref_code", fromUrl); } catch { /* ignore */ }
      return;
    }
    try {
      const cached = sessionStorage.getItem("sl_ref_code");
      if (cached) setReferralCode(cached);
    } catch { /* ignore */ }
  }, [params]);

  useEffect(() => {
    if (user) navigate("/app/library", { replace: true });
  }, [user, navigate]);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      if (mode === "login") {
        await login(email, password, remember);
        toast.success("Welcome back");
      } else {
        await register(email, password, displayName || email.split("@")[0], referralCode || undefined, remember);
        // Flag this user so the SpamWarningModal fires once when they hit /app/*.
        // Stored locally; modal clears the flag on dismiss.
        try {
          const pending = JSON.parse(localStorage.getItem("pf_user") || "null");
          if (pending?.id) {
            localStorage.setItem(`sl_spam_notice_pending_${pending.id}`, "1");
          }
        } catch { /* ignore */ }
        toast.success(referralCode ? `Account created — +30 bonus turns from ${referralCode}` : "Account created");
        try { sessionStorage.removeItem("sl_ref_code"); } catch { /* ignore */ }
      }
      navigate("/app/library", { replace: true });
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen grid grid-cols-1 md:grid-cols-12 bg-[#050505] text-[#f0f0f0]">
      <aside className="hidden md:flex md:col-span-5 border-r border-[#222] p-12 flex-col justify-between relative-z">
        <Link to="/" data-testid="auth-brand" className="flex items-center gap-3">
          <img src="/logo-full.png" alt="Soliloquy" className="h-20 w-auto" />
        </Link>
        <div>
          <p className="overline mb-6">// Cockpit Access</p>
          <h2 className="font-display font-black tracking-tighter text-5xl leading-[0.9]">
            Speak. Be<br /> answered.<br />
            <span className="text-[#555]">Out loud.</span>
          </h2>
          <p className="mt-8 text-[#a0a0a0] max-w-md">
            Soliloquy gives every operator a private voice-to-voice sandbox. Build personas,
            run sessions, log every word.
          </p>
        </div>
        <p className="overline text-[#555]">v 026.2 · secured channel</p>
      </aside>

      <main className="md:col-span-7 flex items-center justify-center p-6 md:p-12 relative-z">
        <div className="w-full max-w-md cockpit-card p-8 md:p-10" data-testid="auth-card">
          <div className="flex items-center justify-between mb-8">
            <p className="overline">// {mode === "login" ? "Sign in" : "Create account"}</p>
            <button
              data-testid="auth-mode-toggle"
              onClick={() => setMode(mode === "login" ? "register" : "login")}
              className="overline text-[#a0a0a0] hover:text-white"
            >
              {mode === "login" ? "Need access?" : "Have access?"}
            </button>
          </div>

          <h1 className="font-display font-black tracking-tighter text-4xl mb-8">
            {mode === "login" ? "Authenticate." : "Forge identity."}
          </h1>

          {mode === "register" && referralCode && (
            <div
              className="mb-6 border border-[#FFCC0066] bg-[#FFCC000d] px-4 py-3 flex items-start gap-3"
              data-testid="referral-banner"
            >
              <Gift size={18} weight="duotone" className="text-[#FFCC00] mt-[2px] shrink-0" />
              <div className="min-w-0">
                <p className="overline text-[#FFCC00] mb-1">// Friend code attached</p>
                <p className="text-[#f0f0f0] text-sm leading-snug">
                  Signing up with code <code className="text-[#FFCC00]" data-testid="referral-code-value">{referralCode}</code> &mdash; you and your friend each earn <strong>+30 bonus voice turns</strong> when you forge your account.
                </p>
              </div>
            </div>
          )}

          <form onSubmit={submit} className="flex flex-col gap-4">
            {mode === "register" && (
              <div>
                <label className="overline block mb-2">Display name</label>
                <input
                  data-testid="auth-displayname-input"
                  className="cockpit-input"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Operator-7"
                  required
                />
              </div>
            )}
            <div>
              <label className="overline block mb-2">Email</label>
              <input
                data-testid="auth-email-input"
                className="cockpit-input"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@signal.io"
                required
              />
            </div>
            <div>
              <label className="overline block mb-2">Passphrase</label>
              <input
                data-testid="auth-password-input"
                className="cockpit-input"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                required
                minLength={6}
              />
            </div>

            {/* Remember-me toggle. Default ON. Unchecking flips the backend to
                a session-scope cookie that the browser purges on window close.
                Surfaced on both login and register so brand-new signups on a
                public computer can also opt out. */}
            <label
              className="flex items-center gap-3 cursor-pointer select-none group"
              data-testid="auth-remember-label"
            >
              <input
                type="checkbox"
                data-testid="auth-remember-checkbox"
                checked={remember}
                onChange={(e) => setRemember(e.target.checked)}
                className="h-4 w-4 accent-[#00E5FF] border border-[#222] bg-[#0a0a0a] cursor-pointer"
              />
              <span className="text-sm text-[#a0a0a0] group-hover:text-white transition-colors">
                Keep me signed in for 7 days
                <span className="block text-[10px] text-[#555] tracking-wider uppercase mt-0.5">
                  {remember
                    ? "// stays signed in across browser restarts"
                    : "// signs out when you close the window"}
                </span>
              </span>
            </label>

            <button data-testid="auth-submit-btn" disabled={busy} type="submit" className="btn-primary mt-4 inline-flex items-center justify-center gap-3">
              {busy ? "Connecting…" : mode === "login" ? "Sign in" : "Forge account"}
              {!busy && <ArrowRight size={14} weight="bold" />}
            </button>
          </form>

          <Link to="/" data-testid="auth-back-link" className="overline text-[#555] hover:text-white mt-8 inline-block">
            ← Back to surface
          </Link>
          {mode === "login" && (
            <Link to="/forgot" data-testid="auth-forgot-link" className="overline text-[#555] hover:text-white mt-2 inline-block md:ml-6">
              Forgot passphrase?
            </Link>
          )}
        </div>
      </main>
    </div>
  );
}

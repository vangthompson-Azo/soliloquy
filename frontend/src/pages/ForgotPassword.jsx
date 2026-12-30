import React, { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import api from "../lib/api";
import { toast } from "sonner";
import { ArrowRight, Copy } from "@phosphor-icons/react";

/**
 * Two stages:
 *  - stage=request: enter email → POST /api/auth/forgot-password → display dev_token
 *  - stage=reset: enter token + new password → POST /api/auth/reset-password
 */
export default function ForgotPassword() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [stage, setStage] = useState("request");
  const [email, setEmail] = useState("");
  const [token, setToken] = useState(params.get("token") || "");
  const [devToken, setDevToken] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (params.get("token")) setStage("reset");
  }, [params]);

  const request = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const { data } = await api.post("/auth/forgot-password", { email });
      if (data.dev_token) {
        setDevToken(data.dev_token);
        setToken(data.dev_token);
        toast.success("Reset token generated. Copy it to reset your password.");
      } else {
        toast.info("If that email exists, a reset link was generated.");
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Request failed");
    } finally {
      setBusy(false);
    }
  };

  const reset = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post("/auth/reset-password", { token, new_password: newPassword });
      toast.success("Password reset. Please sign in.");
      navigate("/auth?mode=login");
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Reset failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center px-6 py-12" data-testid="forgot-password-page">
      <div className="w-full max-w-lg cockpit-card p-8 md:p-10">
        <p className="overline mb-6">// Recover access</p>
        <h1 className="font-display font-black tracking-tighter text-4xl mb-6">Reset passphrase.</h1>
        <p className="text-[#a0a0a0] text-sm mb-8">
          Email is not yet wired up to send reset links from this build — the engine returns a dev-mode
          token on screen so you can complete the flow.
        </p>

        <div className="flex gap-1 mb-6 border-b border-[#222]">
          <button data-testid="forgot-tab-request" onClick={() => setStage("request")} className={`overline px-4 py-3 border-b-2 -mb-px ${stage === "request" ? "border-[#00E5FF] text-white" : "border-transparent text-[#a0a0a0]"}`}>1. Request token</button>
          <button data-testid="forgot-tab-reset" onClick={() => setStage("reset")} className={`overline px-4 py-3 border-b-2 -mb-px ${stage === "reset" ? "border-[#00E5FF] text-white" : "border-transparent text-[#a0a0a0]"}`}>2. Reset</button>
        </div>

        {stage === "request" ? (
          <form onSubmit={request} className="flex flex-col gap-4">
            <div>
              <label className="overline block mb-2">Account email</label>
              <input data-testid="forgot-email-input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="cockpit-input" placeholder="you@signal.io" />
            </div>
            <button data-testid="forgot-request-btn" disabled={busy} type="submit" className="btn-primary inline-flex items-center justify-center gap-2">
              {busy ? "Generating…" : "Generate reset token"} {!busy && <ArrowRight size={14} weight="bold" />}
            </button>
            {devToken && (
              <div className="cockpit-card p-4 bg-[#0f0f0f]" data-testid="forgot-dev-token-box">
                <p className="overline text-[#FFCC00] mb-2">// Dev-mode token</p>
                <div className="flex items-center gap-2">
                  <code className="text-[#00E5FF] break-all text-xs">{devToken}</code>
                  <button type="button" onClick={() => { navigator.clipboard.writeText(devToken); toast.success("Token copied"); }} className="btn-secondary px-2 py-1">
                    <Copy size={12} />
                  </button>
                </div>
                <button type="button" data-testid="forgot-proceed-to-reset" onClick={() => setStage("reset")} className="overline text-[#a0a0a0] hover:text-white mt-3">→ Proceed to reset</button>
              </div>
            )}
          </form>
        ) : (
          <form onSubmit={reset} className="flex flex-col gap-4">
            <div>
              <label className="overline block mb-2">Reset token</label>
              <input data-testid="forgot-token-input" required value={token} onChange={(e) => setToken(e.target.value)} className="cockpit-input" placeholder="paste token here" />
            </div>
            <div>
              <label className="overline block mb-2">New passphrase</label>
              <input data-testid="forgot-newpass-input" type="password" required minLength={6} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} className="cockpit-input" placeholder="••••••••" />
            </div>
            <button data-testid="forgot-reset-btn" disabled={busy} type="submit" className="btn-primary">
              {busy ? "Updating…" : "Reset passphrase"}
            </button>
          </form>
        )}

        <Link to="/auth?mode=login" data-testid="forgot-back-link" className="overline text-[#555] hover:text-white mt-8 inline-block">← Back to sign in</Link>
      </div>
    </div>
  );
}

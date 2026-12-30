import React, { useEffect, useState } from "react";
import { useSearchParams, useNavigate, Link } from "react-router-dom";
import axios from "axios";
import { CheckCircle, XCircle, ArrowRight } from "@phosphor-icons/react";

/**
 * /verify-email?token=... — single-purpose page hit from the verification email.
 * Calls POST /api/auth/verify-email and shows success / failure UI.
 */
export default function VerifyEmail() {
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const navigate = useNavigate();
  const [state, setState] = useState({ status: "checking", message: "" });

  useEffect(() => {
    if (!token) {
      setState({ status: "error", message: "Missing token in URL." });
      return;
    }
    const host = typeof window !== "undefined" ? window.location.hostname : "";
    const isPreview = host.includes("preview.emergentagent.com");
    const isLocal = host === "localhost" || host === "127.0.0.1";
    const base = (!isPreview && !isLocal && typeof window !== "undefined")
      ? window.location.origin
      : (process.env.REACT_APP_BACKEND_URL || "");
    axios
      .post(`${base}/api/auth/verify-email`, { token }, { withCredentials: true })
      .then(() => setState({ status: "ok", message: "Email confirmed. You're all set." }))
      .catch((err) => {
        const detail = err?.response?.data?.detail;
        setState({
          status: "error",
          message: typeof detail === "string" ? detail : "Invalid or expired verification link.",
        });
      });
  }, [token]);

  return (
    <div
      className="min-h-screen bg-[#050505] text-[#f0f0f0] flex items-center justify-center px-6"
      data-testid="verify-email-page"
    >
      <div className="w-full max-w-md cockpit-card p-10 text-center">
        <p className="overline text-[#00E5FF] mb-6">// Channel handshake</p>

        {state.status === "checking" && (
          <>
            <h1 className="font-display font-black tracking-tighter text-3xl mb-3">
              Confirming…
            </h1>
            <p className="text-[#a0a0a0] text-sm">Holding the line.</p>
          </>
        )}

        {state.status === "ok" && (
          <>
            <CheckCircle size={56} weight="duotone" className="mx-auto text-[#00E5FF] mb-4" />
            <h1
              className="font-display font-black tracking-tighter text-3xl mb-3"
              data-testid="verify-email-success-title"
            >
              You&rsquo;re verified.
            </h1>
            <p className="text-[#a0a0a0] text-sm mb-8">{state.message}</p>
            <button
              type="button"
              data-testid="verify-email-cta"
              onClick={() => navigate("/app/library")}
              className="btn-primary inline-flex items-center justify-center gap-2 w-full"
            >
              Open the cockpit <ArrowRight size={14} weight="bold" />
            </button>
          </>
        )}

        {state.status === "error" && (
          <>
            <XCircle size={56} weight="duotone" className="mx-auto text-[#FF3B30] mb-4" />
            <h1
              className="font-display font-black tracking-tighter text-3xl mb-3"
              data-testid="verify-email-error-title"
            >
              Something&rsquo;s off.
            </h1>
            <p className="text-[#a0a0a0] text-sm mb-8" data-testid="verify-email-error-message">
              {state.message}
            </p>
            <Link
              to="/app/settings"
              data-testid="verify-email-resend-link"
              className="btn-secondary inline-flex items-center justify-center gap-2 w-full"
            >
              Resend from Settings
            </Link>
          </>
        )}
      </div>
    </div>
  );
}

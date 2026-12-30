import React, { useEffect, useState } from "react";
import { useAuth } from "../contexts/AuthContext";
import { X, EnvelopeSimple, ArrowRight } from "@phosphor-icons/react";
import api from "../lib/api";
import { toast } from "sonner";

/**
 * Hannah's "check your spam folder" warning.
 *
 * Fires once, the first time an authed user lands inside /app/* after registering
 * (we trigger it by storing a `pending_spam_notice_for:{user.id}` flag in
 * localStorage at signup time). It's also a friendly apology UX in case the
 * verification email took a detour.
 *
 * Dismissable → flag is cleared. Never re-shown for the same user.
 */
export default function SpamWarningModal() {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [resending, setResending] = useState(false);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;

    const tryShow = () => {
      if (cancelled) return;
      try {
        const pending = localStorage.getItem(`sl_spam_notice_pending_${user.id}`);
        if (pending !== "1") return;
        // Wait for the WelcomeModal to be dismissed first so we don't stack on
        // top of it and block its close button (z-110 vs z-100).
        const welcomeDone = sessionStorage.getItem(`sl_welcome_session_${user.id}`);
        if (!welcomeDone) return;
        setOpen(true);
      } catch { /* ignore */ }
    };

    // Try immediately (welcome modal may already have been dismissed earlier in the session)
    tryShow();

    // …and listen for the welcome-dismissed event so we open the moment it's safe.
    const onWelcomeDismissed = (e) => {
      if (e?.detail?.userId && e.detail.userId !== user.id) return;
      tryShow();
    };
    window.addEventListener("sl-welcome-dismissed", onWelcomeDismissed);

    return () => {
      cancelled = true;
      window.removeEventListener("sl-welcome-dismissed", onWelcomeDismissed);
    };
  }, [user?.id]);

  const dismiss = () => {
    if (user?.id) {
      try { localStorage.setItem(`sl_spam_notice_pending_${user.id}`, "0"); } catch { /* ignore */ }
      try { localStorage.removeItem(`sl_spam_notice_pending_${user.id}`); } catch { /* ignore */ }
    }
    setOpen(false);
  };

  const resend = async () => {
    setResending(true);
    try {
      const { data } = await api.post("/auth/resend-verification");
      if (data?.already_verified) {
        toast.success("You're already verified — no email needed.");
      } else if (data?.ok) {
        toast.success("Fresh verification email on its way.");
      } else {
        toast.error(data?.message || "Couldn't resend right now.");
      }
    } catch (e) {
      const detail = e?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Couldn't resend right now.");
    } finally {
      setResending(false);
    }
  };

  if (!open || !user) return null;

  // Gmail-only deep-link: opens the "from:soliloquy" search so the user can
  // right-click → Move to Primary in a single hop. Boosts inbox placement and
  // helps Resend's sender reputation across the board.
  const isGmail = /@gmail\.com$/i.test(user.email || "");
  const gmailSearchUrl = "https://mail.google.com/mail/u/0/#advanced-search/from=support%40trysoliloquy.com";

  return (
    <div
      className="fixed inset-0 z-[110] flex items-center justify-center px-4 py-8"
      data-testid="spam-warning-modal"
      role="dialog"
      aria-modal="true"
    >
      <div
        className="absolute inset-0 bg-black/85 backdrop-blur-md"
        onClick={dismiss}
        aria-hidden="true"
      />

      <div className="relative z-10 w-full max-w-2xl bg-[#0a0a0a] border border-[#FFCC0044] grid grid-cols-1 md:grid-cols-[200px_1fr] overflow-hidden">
        {/* Hannah avatar side */}
        <div className="relative bg-[#050505] hidden md:block">
          <img
            src="/char-hannah.png"
            alt="Hannah"
            className="absolute inset-0 w-full h-full object-cover"
            data-testid="spam-warning-hannah-image"
          />
          <span aria-hidden className="absolute top-2 left-2 w-4 h-4 border-l border-t border-[#FFCC0088]" />
          <span aria-hidden className="absolute bottom-2 right-2 w-4 h-4 border-r border-b border-[#FFCC0088]" />
          <div className="absolute bottom-3 left-3 right-3">
            <span className="overline text-[#FFCC00] bg-black/70 px-2 py-1 border border-[#FFCC0055]">
              // HANNAH
            </span>
          </div>
        </div>

        {/* Body */}
        <div className="relative p-7 md:p-9">
          <button
            type="button"
            onClick={dismiss}
            data-testid="spam-warning-close"
            aria-label="Close"
            className="absolute top-3 right-3 text-[#555] hover:text-white transition-colors"
          >
            <X size={18} weight="bold" />
          </button>

          <p className="overline text-[#FFCC00] mb-3 inline-flex items-center gap-2">
            <EnvelopeSimple size={12} weight="bold" /> Friendly heads-up
          </p>
          <h2
            className="font-display font-black tracking-tighter text-2xl md:text-3xl leading-[0.98] mb-4"
            data-testid="spam-warning-title"
          >
            Sorry in advance &mdash; the verification email sometimes lands in spam.
          </h2>
          <p className="text-[#a0a0a0] text-sm leading-relaxed mb-3">
            Hey, it&rsquo;s Hannah. I sent your confirmation link to <strong className="text-white" data-testid="spam-warning-email">{user.email}</strong>, but Soliloquy is still a small operation, so some inboxes route us straight to <strong className="text-white">Spam</strong> or <strong className="text-white">Promotions</strong>.
          </p>
          <p className="text-[#a0a0a0] text-sm leading-relaxed mb-5">
            If you don&rsquo;t see it in the next minute, peek in those folders &mdash; marking it &ldquo;Not spam&rdquo; helps future emails land where they should. Apologies for the inconvenience.
          </p>

          {isGmail && (
            <a
              href={gmailSearchUrl}
              target="_blank"
              rel="noreferrer"
              data-testid="spam-warning-gmail-link"
              className="block border border-[#00E5FF55] bg-[#00E5FF0d] hover:bg-[#00E5FF1a] transition-colors px-4 py-3 mb-5"
            >
              <p className="overline text-[#00E5FF] mb-1">// Gmail shortcut</p>
              <p className="text-[#f0f0f0] text-xs leading-snug">
                Open Gmail filtered to our address. Right-click any message we sent and pick{" "}
                <strong>Move to Primary</strong> &mdash; you&rsquo;ll never lose another one.
              </p>
            </a>
          )}

          <div className="flex flex-col sm:flex-row gap-2">
            <button
              type="button"
              onClick={resend}
              disabled={resending}
              data-testid="spam-warning-resend-btn"
              className="btn-secondary inline-flex items-center justify-center gap-2"
            >
              <EnvelopeSimple size={12} weight="bold" />
              {resending ? "Sending…" : "Resend verification"}
            </button>
            <button
              type="button"
              onClick={dismiss}
              data-testid="spam-warning-dismiss-btn"
              className="btn-primary inline-flex items-center justify-center gap-2 flex-1 whitespace-nowrap"
            >
              Got it, Hannah <ArrowRight size={14} weight="bold" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

import React, { useEffect, useState } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { X, ArrowRight, Sparkle } from "@phosphor-icons/react";

/**
 * Welcome / channel-opened modal.
 *
 * Behavior (per user request, Feb 2026):
 *  - Shows EVERY time an authed user lands on /app/* (per-session, once per
 *    page-load; not gated by a server flag).
 *  - The on-screen guide is named Hannah.
 *  - Dismissable; persists "seen for this session" via sessionStorage so it
 *    doesn't reappear on every internal navigation within the same tab.
 */
export default function WelcomeModal() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!user) return;
    // sessionStorage stores only a literal "1" flag keyed by user.id, used to
    // suppress the modal on internal navigation within the same tab. No
    // tokens, no PII; safe per XSS-storage policy. (Auth tokens live in
    // HttpOnly cookies; see /lib/api.js + sl_routers/auth.py.)
    const key = `sl_welcome_session_${user.id}`;
    if (sessionStorage.getItem(key)) return;
    // Yield to route-specific modals. The persona editor surfaces the AI
    // disclaimer (z-120) on first visit; the daily-reward modal pops on /app
    // dashboards. We don't want to triple-stack — skip the welcome flow on
    // those routes and let the contextual modal take the stage.
    const path = location.pathname || "";
    const isRouteWithOwnModal = (
      path.startsWith("/app/personas/") ||
      path === "/app/library"
    );
    if (isRouteWithOwnModal) {
      try { sessionStorage.setItem(key, "1"); } catch { /* ignore */ }
      return;
    }
    setOpen(true);
  }, [user?.id, location.pathname]);

  // Re-hide on full route changes if it somehow leaked open without being dismissed
  useEffect(() => {
    if (!open) return;
    return () => {};
  }, [location.pathname, open]);

  const dismiss = () => {
    if (!user) return;
    try { sessionStorage.setItem(`sl_welcome_session_${user.id}`, "1"); } catch { /* ignore */ }
    setOpen(false);
    // Tell same-tab listeners (e.g. SpamWarningModal) the welcome flow is done
    // so they can take the stage. `storage` events only fire across tabs, so we
    // dispatch a custom event instead.
    try { window.dispatchEvent(new CustomEvent("sl-welcome-dismissed", { detail: { userId: user.id } })); } catch { /* ignore */ }
  };

  const goToLibrary = () => {
    dismiss();
    navigate("/app/library");
  };

  if (!open || !user) return null;

  const first = (user.display_name || "operator").trim().split(/\s+/)[0];

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center px-4 py-8"
      data-testid="welcome-modal"
      role="dialog"
      aria-modal="true"
    >
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/85 backdrop-blur-md"
        onClick={dismiss}
        aria-hidden="true"
      />

      {/* Modal */}
      <div className="relative z-10 w-full max-w-4xl bg-[#0a0a0a] border border-[#222] grid grid-cols-1 md:grid-cols-2 overflow-hidden">
        {/* Image side */}
        <div className="relative bg-[#050505] aspect-square md:aspect-auto md:min-h-[480px]">
          <img
            src="/welcome-art.png"
            alt="Hannah — Soliloquy guide"
            className="absolute inset-0 w-full h-full object-cover"
            data-testid="welcome-modal-image"
          />
          {/* Cyan stripe overlay for theme cohesion */}
          <div className="absolute top-6 left-0 w-full h-[2px] bg-[#00E5FF66]" />
          <div className="absolute bottom-6 left-0 w-full h-[2px] bg-[#FFCC0066]" />
          {/* Corner brackets — cinematic */}
          <span aria-hidden className="absolute top-3 left-3 w-5 h-5 border-l border-t border-[#00E5FF88]" />
          <span aria-hidden className="absolute top-3 right-3 w-5 h-5 border-r border-t border-[#00E5FF88]" />
          <span aria-hidden className="absolute bottom-3 left-3 w-5 h-5 border-l border-b border-[#00E5FF88]" />
          <span aria-hidden className="absolute bottom-3 right-3 w-5 h-5 border-r border-b border-[#00E5FF88]" />
          {/* Name plate */}
          <div className="absolute bottom-6 left-6 right-6 flex items-center gap-2" data-testid="welcome-modal-host-name">
            <span className="overline text-[#00E5FF] bg-black/60 backdrop-blur-sm px-2 py-1 border border-[#00E5FF55]">
              // HANNAH
            </span>
            <span className="overline text-[#a0a0a0] bg-black/60 backdrop-blur-sm px-2 py-1 border border-[#222]">
              Your guide
            </span>
          </div>
        </div>

        {/* Copy side */}
        <div className="relative p-8 md:p-10 flex flex-col justify-between min-h-[480px]">
          <button
            type="button"
            onClick={dismiss}
            data-testid="welcome-modal-close"
            aria-label="Close"
            className="absolute top-4 right-4 text-[#555] hover:text-white transition-colors"
          >
            <X size={20} weight="bold" />
          </button>

          <div>
            <p className="overline text-[#00E5FF] mb-3 inline-flex items-center gap-2">
              <Sparkle size={12} weight="fill" /> Channel opened
            </p>
            <h2
              className="font-display font-black tracking-tighter text-4xl md:text-5xl mb-2 leading-[0.95]"
              data-testid="welcome-modal-title"
            >
              Welcome, {first}.
            </h2>
            <h3 className="font-display font-black tracking-tighter text-3xl md:text-4xl text-[#555] leading-[0.95] mb-6">
              Your stage is open.
            </h3>

            <p className="text-[#a0a0a0] text-sm leading-relaxed mb-4">
              I&rsquo;m Hannah &mdash; Soliloquy&rsquo;s in-house operator. This is voice-to-voice roleplay for the people who actually like talking out loud: voice actors, DMs, ops trainers, anyone who finds their character through their breath.
            </p>
            <p className="text-[#a0a0a0] text-sm leading-relaxed mb-6">
              Six starter personas are already waiting. Push to talk. Hold the mic. Hear them think.
            </p>

            <div className="border-t border-b border-[#1a1a1a] py-3 mb-6">
              <p className="overline text-[#FFCC00] mb-1">// Note from the maker</p>
              <p className="text-[#a0a0a0] text-xs leading-relaxed">
                I&rsquo;m a solo creator and I built every part of this. Reply to any email and I&rsquo;ll hear it.
              </p>
            </div>
          </div>

          <div className="flex flex-col-reverse sm:flex-row gap-2">
            <button
              type="button"
              onClick={dismiss}
              data-testid="welcome-modal-skip"
              className="btn-secondary"
            >
              Skip for now
            </button>
            <button
              type="button"
              onClick={goToLibrary}
              data-testid="welcome-modal-cta"
              className="btn-primary inline-flex items-center justify-center gap-2 flex-1"
            >
              Open the cockpit
              <ArrowRight size={14} weight="bold" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

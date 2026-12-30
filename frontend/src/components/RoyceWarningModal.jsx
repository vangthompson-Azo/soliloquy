import React, { useEffect, useState } from "react";
import { ShieldWarning, Warning, Heart, X } from "@phosphor-icons/react";


/**
 * Mr. Royce — Soliloquy's in-house enforcer.
 *
 * Listens for the global `sl-royce-warning` CustomEvent (dispatched by axios on
 * either a 451 hard-block OR a soft-flag attached to a successful turn). Pops
 * a cinematic modal with the in-character warning copy + (when relevant) crisis
 * resources. Strike counter is always shown so operators understand the cost.
 *
 * Also accepts a `warning` prop so callers (e.g. Sandbox) can drive it directly
 * with the SSE `royce` event payload, bypassing the global listener.
 */
export default function RoyceWarningModal({ warning: forcedWarning, onDismiss }) {
  const [warning, setWarning] = useState(forcedWarning || null);

  useEffect(() => {
    if (forcedWarning) setWarning(forcedWarning);
  }, [forcedWarning]);

  useEffect(() => {
    const handler = (e) => {
      const w = e?.detail;
      if (w && typeof w === "object") setWarning(w);
    };
    window.addEventListener("sl-royce-warning", handler);
    return () => window.removeEventListener("sl-royce-warning", handler);
  }, []);

  if (!warning) return null;

  const sev = warning.severity || "soft";
  const banned = !!warning.auto_banned;
  const crisis = !!warning.crisis_resources;
  const accent = banned ? "#FF3B30" : sev === "hard" ? "#FF3B30" : "#FFCC00";
  const accentBg = banned ? "#FF3B3014" : sev === "hard" ? "#FF3B3014" : "#FFCC0014";

  const close = () => {
    setWarning(null);
    onDismiss?.();
  };

  return (
    <div
      data-testid="royce-modal-backdrop"
      onClick={(e) => { if (e.target === e.currentTarget && !banned) close(); }}
      className="fixed inset-0 z-[120] flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm"
    >
      <div
        data-testid="royce-modal"
        className="cockpit-card max-w-lg w-full relative z-10 border-2"
        style={{ borderColor: accent, background: "#070707" }}
      >
        <div className="grid grid-cols-[auto_1fr] gap-4 p-6">
          <div
            className="w-14 h-14 flex items-center justify-center border"
            style={{ borderColor: accent, background: accentBg }}
          >
            {banned ? (
              <ShieldWarning size={28} weight="fill" color={accent} />
            ) : sev === "hard" ? (
              <Warning size={28} weight="fill" color={accent} />
            ) : (
              <ShieldWarning size={28} weight="bold" color={accent} />
            )}
          </div>
          <div className="min-w-0">
            <p
              className="overline mb-2 inline-flex items-center gap-2"
              style={{ color: accent }}
              data-testid="royce-overline"
            >
              // {banned ? "ACCOUNT SUSPENDED" : sev === "hard" ? "HARD BLOCK" : "SOFT WARNING"}
              <span className="text-[#555]">·</span>
              <span className="text-[#a0a0a0]">strike {warning.strike_count}/{warning.strike_limit}</span>
            </p>
            <h2
              className="font-display font-black tracking-tighter text-2xl mb-3"
              data-testid="royce-title"
            >
              {warning.title || "Royce here."}
            </h2>
            <p className="text-[#cccccc] text-sm leading-relaxed" data-testid="royce-body">
              {warning.body}
            </p>

            {crisis && (
              <div
                className="mt-4 border p-3"
                style={{ borderColor: "#00E5FF55", background: "#00E5FF0a" }}
                data-testid="royce-crisis-block"
              >
                <p className="overline text-[#00E5FF] mb-2 inline-flex items-center gap-2">
                  <Heart size={12} weight="fill" /> // CRISIS RESOURCES
                </p>
                <ul className="text-xs text-[#cccccc] leading-relaxed space-y-1">
                  <li>
                    <strong className="text-white">US:</strong> dial / text{" "}
                    <a className="underline" href="tel:988" data-testid="royce-crisis-988">988</a> — Suicide & Crisis Lifeline
                  </li>
                  <li>
                    <strong className="text-white">UK / IE:</strong>{" "}
                    <a className="underline" href="tel:116123" data-testid="royce-crisis-samaritans">Samaritans 116 123</a>
                  </li>
                  <li>
                    <strong className="text-white">EU:</strong>{" "}
                    <a className="underline" href="tel:112" data-testid="royce-crisis-112">112</a> — emergency
                  </li>
                </ul>
              </div>
            )}

            {banned ? (
              <div className="mt-5 flex gap-2 flex-wrap">
                <a
                  href="mailto:support@trysoliloquy.com?subject=Account%20review%20request"
                  className="btn-primary text-xs"
                  data-testid="royce-mail-support"
                >
                  Email support@trysoliloquy.com
                </a>
              </div>
            ) : (
              <div className="mt-5 flex gap-2 flex-wrap items-center">
                <button
                  type="button"
                  onClick={close}
                  className="btn-primary text-xs inline-flex items-center gap-2"
                  data-testid="royce-dismiss"
                >
                  <X size={12} weight="bold" /> Understood
                </button>
                <span className="text-[10px] text-[#555] uppercase tracking-wider">
                  policy · {warning.category || "unspecified"}
                </span>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

import React, { useEffect, useState } from "react";
import axios from "axios";
import { Sparkle, CaretRight } from "@phosphor-icons/react";

/**
 * Hannah's "What's new" card on the landing page.
 *
 * Renders the latest customer-facing updates straight from /api/public/updates.
 * Curated by admins through /app/admin → "Customer updates". Hannah is the
 * face/voice; the cards are short, plain-English deltas the operator should
 * actually care about (new voices, new features) — never internal stuff.
 */
export default function HannahUpdatesPanel() {
  const [updates, setUpdates] = useState([]);
  const [expanded, setExpanded] = useState(null);

  useEffect(() => {
    const host = typeof window !== "undefined" ? window.location.hostname : "";
    const isPreview = host.includes("preview.emergentagent.com");
    const isLocal = host === "localhost" || host === "127.0.0.1";
    const base = (!isPreview && !isLocal && typeof window !== "undefined")
      ? window.location.origin
      : (process.env.REACT_APP_BACKEND_URL || "");
    axios.get(`${base}/api/public/updates?limit=4`)
      .then((r) => setUpdates(r.data?.updates || []))
      .catch(() => {});
  }, []);

  if (updates.length === 0) return null;

  return (
    <section
      data-testid="landing-hannah-updates"
      className="px-6 md:px-12 pb-12 relative-z"
    >
      <div className="cockpit-card border-[#FFCC0044] bg-gradient-to-r from-[#FFCC0008] via-[#0a0a0a] to-[#00E5FF08] p-5 md:p-7">
        <div className="grid grid-cols-1 md:grid-cols-[88px_1fr] gap-4 md:gap-6 items-start">
          {/* Hannah portrait */}
          <div className="flex md:block items-center gap-3">
            <div className="relative w-[72px] h-[72px] md:w-[88px] md:h-[88px] border border-[#FFCC0055] overflow-hidden shrink-0">
              <img
                src="/char-hannah.png"
                alt="Hannah — Soliloquy's host"
                className="w-full h-full object-cover"
                data-testid="hannah-updates-avatar"
              />
              <span aria-hidden className="absolute top-1 left-1 w-3 h-3 border-l border-t border-[#FFCC0099]" />
              <span aria-hidden className="absolute bottom-1 right-1 w-3 h-3 border-r border-b border-[#FFCC0099]" />
            </div>
            <div className="md:hidden">
              <p className="overline text-[#FFCC00]">// Channel update</p>
              <p className="font-display text-lg tracking-tighter leading-none">Hi, it&rsquo;s Hannah.</p>
            </div>
          </div>

          {/* Updates */}
          <div className="min-w-0">
            <div className="hidden md:flex items-center gap-2 mb-3">
              <p className="overline text-[#FFCC00] inline-flex items-center gap-2">
                <Sparkle size={12} weight="fill" /> // Channel update · from Hannah
              </p>
            </div>
            <p className="text-[#a0a0a0] text-sm leading-relaxed mb-4 md:max-w-xl">
              Quick heads-up on what shipped this week. Tap any line for the full note.
            </p>

            <ul className="space-y-1" data-testid="hannah-updates-list">
              {updates.map((u) => {
                const open = expanded === u.id;
                return (
                  <li key={u.id} data-testid={`hannah-update-row-${u.id}`}>
                    <button
                      type="button"
                      onClick={() => setExpanded(open ? null : u.id)}
                      className="w-full text-left grid grid-cols-[auto_1fr_auto] gap-3 items-center px-3 py-3 border-b border-[#1a1a1a] hover:bg-[#0a0a0a] transition-colors"
                    >
                      <span className="overline text-[#FFCC00] border border-[#FFCC0055] px-2 py-0.5 whitespace-nowrap">
                        {u.badge || "NEW"}
                      </span>
                      <span className="font-display text-base md:text-lg tracking-tight truncate">{u.title}</span>
                      <CaretRight
                        size={12}
                        weight="bold"
                        className={`text-[#555] transition-transform ${open ? "rotate-90" : ""}`}
                      />
                    </button>
                    {open && (
                      <p
                        data-testid={`hannah-update-body-${u.id}`}
                        className="text-[#a0a0a0] text-sm leading-relaxed px-3 pb-4 pt-1"
                      >
                        {u.body}
                      </p>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}

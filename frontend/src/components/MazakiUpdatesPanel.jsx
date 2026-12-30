import React, { useEffect, useState } from "react";
import axios from "axios";
import { Rocket, CaretRight } from "@phosphor-icons/react";

/**
 * Mazaki-san — "potential future updates" channel.
 *
 * Sits directly below Hannah's panel on the landing page. Same shape and
 * interaction model as `HannahUpdatesPanel`, but pulls from a different
 * channel (`mazaki`) and uses a cyan accent so visitors can tell the two
 * apart at a glance.
 *
 * Mazaki-san is the "what *might* ship" face — roadmap teasers, experiments,
 * early ideas. Cards stay short. Admins curate from /app/admin.
 */
export default function MazakiUpdatesPanel() {
  const [updates, setUpdates] = useState([]);
  const [expanded, setExpanded] = useState(null);

  useEffect(() => {
    const host = typeof window !== "undefined" ? window.location.hostname : "";
    const isPreview = host.includes("preview.emergentagent.com");
    const isLocal = host === "localhost" || host === "127.0.0.1";
    const base = (!isPreview && !isLocal && typeof window !== "undefined")
      ? window.location.origin
      : (process.env.REACT_APP_BACKEND_URL || "");
    axios.get(`${base}/api/public/updates?channel=mazaki&limit=4`)
      .then((r) => setUpdates(r.data?.updates || []))
      .catch(() => {});
  }, []);

  if (updates.length === 0) return null;

  return (
    <section
      data-testid="landing-mazaki-updates"
      className="px-6 md:px-12 pb-12 relative-z"
    >
      <div className="cockpit-card border-[#00E5FF44] bg-gradient-to-r from-[#00E5FF08] via-[#0a0a0a] to-[#00E5FF08] p-5 md:p-7">
        <div className="grid grid-cols-1 md:grid-cols-[88px_1fr] gap-4 md:gap-6 items-start">
          {/* Mazaki-san portrait — half-cyan / half-white geisha mark.
              Distinct from the Soliloquy hero mask so visitors don't confuse
              the roadmap voice with the brand itself. */}
          <div className="flex md:block items-center gap-3">
            <div className="relative w-[72px] h-[72px] md:w-[88px] md:h-[88px] border border-[#00E5FF55] overflow-hidden shrink-0 bg-[#001218]">
              <img
                src="/mazaki-san.png"
                alt="Mazaki-san — Soliloquy's roadmap voice"
                className="w-full h-full object-cover"
                data-testid="mazaki-updates-avatar"
              />
              <span aria-hidden className="absolute top-1 left-1 w-3 h-3 border-l border-t border-[#00E5FF99]" />
              <span aria-hidden className="absolute bottom-1 right-1 w-3 h-3 border-r border-b border-[#00E5FF99]" />
            </div>
            <div className="md:hidden">
              <p className="overline text-[#00E5FF]">// Roadmap channel</p>
              <p className="font-display text-lg tracking-tighter leading-none">Mazaki-san reporting.</p>
            </div>
          </div>

          {/* Updates */}
          <div className="min-w-0">
            <div className="hidden md:flex items-center gap-2 mb-3">
              <p className="overline text-[#00E5FF] inline-flex items-center gap-2">
                <Rocket size={12} weight="fill" /> // Roadmap channel · from Mazaki-san
              </p>
            </div>
            <p className="text-[#a0a0a0] text-sm leading-relaxed mb-4 md:max-w-xl">
              Future drops — what we&rsquo;re testing, planning, or daring ourselves to ship. Nothing&rsquo;s promised, but you&rsquo;ll see it here first.
            </p>

            <ul className="space-y-1" data-testid="mazaki-updates-list">
              {updates.map((u) => {
                const open = expanded === u.id;
                return (
                  <li key={u.id} data-testid={`mazaki-update-row-${u.id}`}>
                    <button
                      type="button"
                      onClick={() => setExpanded(open ? null : u.id)}
                      className="w-full text-left grid grid-cols-[auto_1fr_auto] gap-3 items-center px-3 py-3 border-b border-[#1a1a1a] hover:bg-[#0a0a0a] transition-colors"
                    >
                      <span className="overline text-[#00E5FF] border border-[#00E5FF55] px-2 py-0.5 whitespace-nowrap">
                        {u.badge || "SOON"}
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
                        data-testid={`mazaki-update-body-${u.id}`}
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

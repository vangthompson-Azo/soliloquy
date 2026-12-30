import React from "react";
import { Link } from "react-router-dom";
import { ArrowLeft } from "@phosphor-icons/react";

/**
 * Shared chrome for all /legal/* pages. Mirrors the cockpit aesthetic so the
 * docs don't feel like a third-party template, while keeping reading width
 * tight enough for legal copy (max-w-3xl).
 *
 * Props:
 *   - title:    page heading
 *   - kicker:   small overline above the title (e.g. "// Soliloquy · Legal")
 *   - effective: human-readable date string for the "Effective" line
 *   - children: the policy body. Use the styled .legal-prose wrapper inside.
 */
export default function LegalLayout({ title, kicker = "// Soliloquy · Legal", effective, children }) {
  return (
    <div className="min-h-screen bg-[#050505] text-[#f0f0f0]" data-testid="legal-layout">
      <header className="px-6 md:px-12 py-6 border-b border-[#222] flex items-center justify-between flex-wrap gap-3">
        <Link to="/" className="flex items-center gap-3" data-testid="legal-home-link">
          <img src="/logo-full.png" alt="Soliloquy" className="h-10" />
        </Link>
        <Link
          to="/"
          className="overline text-[#a0a0a0] hover:text-white inline-flex items-center gap-2"
          data-testid="legal-back-link"
        >
          <ArrowLeft size={12} weight="bold" /> Back to site
        </Link>
      </header>

      <main className="px-6 md:px-12 py-12 md:py-20 relative-z">
        <div className="max-w-3xl mx-auto">
          <p className="overline text-[#00E5FF] mb-4" data-testid="legal-kicker">{kicker}</p>
          <h1 className="font-display font-black tracking-tighter text-4xl md:text-5xl leading-[0.95] mb-4" data-testid="legal-title">
            {title}
          </h1>
          {effective && (
            <p className="overline text-[#555] mb-10" data-testid="legal-effective">
              Effective {effective}
            </p>
          )}

          <div
            className="cockpit-card p-4 md:p-6 mb-10 border-[#FFCC0044] bg-[#FFCC000d]"
            data-testid="legal-self-service-banner"
          >
            <p className="overline text-[#FFCC00] mb-1">// Self-service legal · plain English</p>
            <p className="text-[#a0a0a0] text-sm leading-relaxed">
              These pages are written for a solo-operated AI SaaS by the maker, not by a law firm.
              They are reasonable defaults and should be reviewed by an attorney before any
              high-revenue inflection (acquisition, funding, enterprise contracts, payment-card
              storage). Last refreshed {effective || "today"}.
            </p>
          </div>

          <article className="legal-prose">{children}</article>

          <footer className="mt-16 pt-8 border-t border-[#222] text-[#555] text-xs space-y-2">
            <p>
              Questions about these docs?{" "}
              <a
                href="mailto:support@trysoliloquy.com?subject=Legal%20question"
                className="text-[#00E5FF] hover:underline"
                data-testid="legal-footer-contact"
              >
                support@trysoliloquy.com
              </a>{" "}
              · Discord <span className="text-[#FFCC00]">Azodan</span>
            </p>
            <p data-testid="legal-footer-copyright">
              © 2026 TrySoliloquy / Soliloquy. All rights reserved.
            </p>
          </footer>
        </div>
      </main>
    </div>
  );
}

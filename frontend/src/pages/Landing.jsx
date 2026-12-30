import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import axios from "axios";
import { Microphone, GameController, Buildings, ArrowRight, WaveSine, Pulse, Circuitry, TrendUp } from "@phosphor-icons/react";
import CharacterDiamond from "../components/CharacterDiamond";
import HannahUpdatesPanel from "../components/HannahUpdatesPanel";
import MazakiUpdatesPanel from "../components/MazakiUpdatesPanel";

export default function Landing() {
  const [trending, setTrending] = useState([]);
  const [params] = useSearchParams();
  const ref = (params.get("ref") || "").trim().toUpperCase();
  const refSuffix = ref ? `&ref=${encodeURIComponent(ref)}` : "";
  // Persist incoming referral code immediately so it survives a click to /auth.
  useEffect(() => {
    if (ref) {
      try { sessionStorage.setItem("sl_ref_code", ref); } catch { /* ignore */ }
    }
  }, [ref]);

  useEffect(() => {
    const host = typeof window !== "undefined" ? window.location.hostname : "";
    const isPreview = host.includes("preview.emergentagent.com");
    const isLocal = host === "localhost" || host === "127.0.0.1";
    const base = (!isPreview && !isLocal && typeof window !== "undefined")
      ? window.location.origin
      : (process.env.REACT_APP_BACKEND_URL || "");
    axios.get(`${base}/api/public/trending?limit=5`)
      .then((r) => setTrending(r.data?.personas || []))
      .catch(() => {});
  }, []);

  return (
    <div className="min-h-screen bg-[#050505] text-[#f0f0f0] overflow-x-hidden">
      {/* Top bar */}
      <header className="border-b border-[#222] px-6 md:px-12 py-4 flex items-center justify-between relative-z">
        <Link to="/" className="flex items-center gap-3" data-testid="brand-logo">
          <img src="/logo-full.png" alt="Soliloquy" className="h-14 w-auto" />
        </Link>
        <nav className="hidden md:flex items-center gap-8 overline">
          <a href="#why" className="hover:text-white text-[#a0a0a0]">Why</a>
          <a href="#audiences" className="hover:text-white text-[#a0a0a0]">Audiences</a>
          <a href="#how" className="hover:text-white text-[#a0a0a0]">Engine</a>
          <Link to="/discover" data-testid="nav-discover" className="hover:text-white text-[#a0a0a0]">Marketplace</Link>
          <Link to="/try" data-testid="nav-try" className="hover:text-white text-[#a0a0a0]">Try free</Link>
        </nav>
        <div className="flex items-center gap-3">
          <Link to={`/auth?mode=login${refSuffix}`} data-testid="nav-login-link" className="btn-primary">
            Sign in
          </Link>
          <Link to={`/auth?mode=register${refSuffix}`} data-testid="nav-register-link" className="btn-secondary">
            Enter Sandbox
          </Link>
        </div>
      </header>

      {/* Marquee status strip */}
      <div className="border-b border-[#222] overflow-hidden py-3 relative-z">
        <div className="marquee overline text-[#555]">
          {Array.from({ length: 2 }).map((_, k) => (
            <div key={k} className="flex gap-12">
              <span>● LIVE VOICE ENGINE ONLINE</span>
              <span>● 9 SYNTHETIC VOICES LOADED</span>
              <span>● CLAUDE SONNET 4.5 INFERENCE</span>
              <span>● WHISPER-1 TRANSCRIPTION</span>
              <span>● COCKPIT MODE: ENGAGED</span>
              <span>● TURN LATENCY ~ 2.1S</span>
            </div>
          ))}
        </div>
      </div>

      {/* Hero — copy on the left, character diamond on the right */}
      <section className="px-6 md:px-12 py-16 md:py-24 grid grid-cols-1 md:grid-cols-2 gap-12 items-center relative-z">
        <div>
          <p className="overline text-[#00E5FF] mb-6" data-testid="hero-overline">
            // Voice-to-Voice Simulation Engine — Build 026.2
          </p>
          <h1 className="font-display font-black tracking-tighter text-5xl md:text-7xl lg:text-8xl leading-[0.88]">
            Practice speaking<br />
            <span className="text-[#555]">to characters that</span><br />
            <span className="text-[#00E5FF]">talk back.</span>
          </h1>
          <p className="mt-10 max-w-2xl text-[#a0a0a0] text-base md:text-lg leading-relaxed">
            Soliloquy is a real-time roleplay cockpit. Speak into your mic, and an emotionally
            responsive AI entity answers in its own voice — shifting tone, strategy, and objective
            based on what you say. Built for voice actors, dungeon masters, and trainers who need
            their next reply <span className="text-white">out loud</span>.
          </p>
          <div className="mt-12 flex flex-wrap items-center gap-4">
            <Link to={`/auth?mode=register${refSuffix}`} data-testid="landing-cta-btn" className="btn-primary inline-flex items-center gap-3">
              Open the cockpit <ArrowRight size={16} weight="bold" />
            </Link>
            <Link to="/try" data-testid="landing-try-btn" className="btn-secondary inline-flex items-center gap-2">
              Try free — no signup
            </Link>
            <Link to={`/auth?mode=login${refSuffix}`} data-testid="hero-cta-secondary" className="overline text-[#a0a0a0] hover:text-white">
              I already have an account
            </Link>
          </div>
          <div className="mt-6 inline-flex items-center gap-2 text-[11px] tracking-wider uppercase text-[#a0a0a0]">
            <span className="text-[#FFCC00]">★</span>
            <span>
              <Link
                to={`/auth?mode=login&redirect=${encodeURIComponent("/app/gift")}`}
                data-testid="landing-gift-cta"
                className="text-[#FFCC00] hover:text-white border-b border-[#FFCC0044] hover:border-white"
              >
                Gift Soliloquy
              </Link>
              <span className="text-[#555]"> &middot; wrap a month of Pro for someone who'd love this</span>
            </span>
          </div>
        </div>

        <div className="flex items-center justify-center">
          <CharacterDiamond />
        </div>
      </section>

      <HannahUpdatesPanel />
      <MazakiUpdatesPanel />

      {/* Trending strip */}
      {trending.length > 0 && (
        <section className="border-t border-[#222] px-6 md:px-12 py-12 relative-z" data-testid="trending-strip">
          <div className="flex items-end justify-between mb-6 flex-wrap gap-2">
            <div>
              <p className="overline mb-2 text-[#00E5FF]"><TrendUp size={11} weight="bold" className="inline mr-1" /> Recently cloned by community</p>
              <h2 className="font-display font-black tracking-tighter text-2xl md:text-3xl">What everyone&apos;s rehearsing this week.</h2>
            </div>
            <Link to="/discover" className="overline text-[#a0a0a0] hover:text-white">Browse all →</Link>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-5 gap-1">
            {trending.map((p, i) => (
              <Link key={p.id} to={`/p/${p.id}`} data-testid={`trending-card-${p.id}`} className="cockpit-card p-4 hover:border-[#00E5FF] transition-colors">
                <p className="overline text-[#555] mb-2">/ {String(i + 1).padStart(2, "0")}</p>
                <p className="font-display text-lg tracking-tight truncate">{p.name}</p>
                <p className="text-[#a0a0a0] text-xs truncate mb-2">{p.archetype}</p>
                <p className="overline text-[#555]">{p.clone_count} clone{p.clone_count === 1 ? "" : "s"}</p>
              </Link>
            ))}
          </div>
        </section>
      )}

      {/* Audiences */}
      <section id="audiences" className="px-6 md:px-12 py-16 md:py-24 border-t border-[#222] relative-z">
        <p className="overline mb-6">// Built for three rooms</p>
        <h2 className="font-display font-black tracking-tighter text-4xl md:text-6xl mb-16">
          Whoever is on the other side<br /><span className="text-[#555]">of the microphone.</span>
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-12 gap-1">
          {[
            {
              icon: <Microphone size={28} weight="duotone" />,
              code: "01",
              title: "Voice Actors",
              copy:
                "Cycle through brutal character transitions on demand — noir detective, alien diplomat, panicked civilian — without booking a coach.",
              span: "md:col-span-5",
            },
            {
              icon: <GameController size={28} weight="duotone" />,
              code: "02",
              title: "TTRPG / NPCs",
              copy:
                "Auto-generate non-player characters with consistent voice and motivation. Run a tavern of five distinct personalities solo.",
              span: "md:col-span-4",
            },
            {
              icon: <Buildings size={28} weight="duotone" />,
              code: "03",
              title: "Corporate Training",
              copy:
                "Validate front-line employees against difficult customers, hostile media, or skeptical CFOs — measured, repeatable, voice-first.",
              span: "md:col-span-3",
            },
          ].map((a) => (
            <div key={a.code} className={`cockpit-card p-10 ${a.span}`}>
              <div className="flex items-center justify-between mb-8 text-[#555]">
                <span className="overline">/ {a.code}</span>
                {a.icon}
              </div>
              <h3 className="font-display text-3xl tracking-tighter mb-4">{a.title}</h3>
              <p className="text-[#a0a0a0] leading-relaxed">{a.copy}</p>
            </div>
          ))}
        </div>
      </section>

      {/* How — engine */}
      <section id="how" className="px-6 md:px-12 py-16 md:py-24 border-t border-[#222] grid grid-cols-1 md:grid-cols-12 gap-8 relative-z">
        <div className="md:col-span-5">
          <p className="overline mb-6">// The engine</p>
          <h2 className="font-display font-black tracking-tighter text-4xl md:text-6xl">
            Four channels.<br />One conversation.
          </h2>
        </div>
        <div className="md:col-span-7 grid grid-cols-1 md:grid-cols-2 gap-1">
          {[
            { icon: <Microphone size={22} />, label: "Mic capture", text: "Push-to-talk in browser. Webm streamed to engine." },
            { icon: <WaveSine size={22} />, label: "Whisper-1 STT", text: "Your speech is transcribed in milliseconds." },
            { icon: <Circuitry size={22} />, label: "Claude Sonnet 4.5", text: "Persona-aware reply with vocal direction, in 1–3 sentences." },
            { icon: <Pulse size={22} />, label: "OpenAI TTS", text: "Synth voice plays back — visualized in real time on the cockpit." },
          ].map((s, i) => (
            <div key={i} className="cockpit-card p-8">
              <div className="flex items-center justify-between text-[#555] mb-4">
                <span className="overline">CH 0{i + 1}</span>
                {s.icon}
              </div>
              <p className="font-display text-xl tracking-tight">{s.label}</p>
              <p className="text-[#a0a0a0] text-sm mt-2">{s.text}</p>
            </div>
          ))}
        </div>
      </section>

      {/* CTA */}
      <section className="px-6 md:px-12 py-24 border-t border-[#222] relative-z">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-8 items-end">
          <div className="md:col-span-8">
            <h2 className="font-display font-black tracking-tighter text-5xl md:text-7xl">
              The next line<br />is yours.<span className="text-[#00E5FF]">_</span>
            </h2>
          </div>
          <div className="md:col-span-4 flex md:justify-end">
            <Link to={`/auth?mode=register${refSuffix}`} data-testid="footer-cta" className="btn-primary inline-flex items-center gap-3">
              Open the cockpit <ArrowRight size={16} weight="bold" />
            </Link>
          </div>
        </div>
      </section>

      <footer
        className="border-t border-[#222] px-6 md:px-12 py-10 flex flex-col gap-6 relative-z"
        data-testid="landing-footer"
      >
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4 flex-wrap">
          <p className="overline text-[#555]">Soliloquy AI · build 026.2 · trysoliloquy.com</p>
          <nav className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <Link to="/legal/privacy" data-testid="footer-link-privacy" className="overline text-[#a0a0a0] hover:text-white">Privacy</Link>
            <Link to="/legal/terms" data-testid="footer-link-terms" className="overline text-[#a0a0a0] hover:text-white">Terms</Link>
            <Link to="/legal/cookies" data-testid="footer-link-cookies" className="overline text-[#a0a0a0] hover:text-white">Cookies</Link>
            <Link to="/legal/ai-disclaimer" data-testid="footer-link-ai" className="overline text-[#a0a0a0] hover:text-white">AI Disclaimer</Link>
            <a
              href="mailto:support@trysoliloquy.com"
              data-testid="footer-link-contact"
              className="overline text-[#a0a0a0] hover:text-white"
            >
              Contact
            </a>
          </nav>
        </div>
        <p className="overline text-[#555]">© 2026 TrySoliloquy / Soliloquy. All rights reserved. · Operated as a sole-proprietor service from California, USA · All transmissions logged</p>
      </footer>
    </div>
  );
}

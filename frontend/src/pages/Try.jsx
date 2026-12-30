import React, { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import axios from "axios";
import { toast } from "sonner";
import AudioVisualizer from "../components/AudioVisualizer";
import { PaperPlaneTilt, Lock, ArrowRight } from "@phosphor-icons/react";

// Standalone axios instance for /try — sends + receives cookies, no auth header
const trialBase = (() => {
  if (typeof window !== "undefined") {
    const host = window.location.hostname;
    if (!host.includes("preview.emergentagent.com") && host !== "localhost" && host !== "127.0.0.1") {
      return window.location.origin;
    }
  }
  return process.env.REACT_APP_BACKEND_URL || "";
})();
const trialApi = axios.create({ baseURL: `${trialBase}/api`, withCredentials: true });

export default function Try() {
  const navigate = useNavigate();
  const [session, setSession] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [playing, setPlaying] = useState(false);
  const transcriptEndRef = useRef(null);

  useEffect(() => {
    trialApi.get("/trial/session").then((r) => {
      setSession(r.data);
      setMessages(r.data.messages || []);
    }).catch(() => toast.error("Trial sandbox unavailable"));
  }, []);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const playAudio = (b64) => {
    if (!b64) return;
    try {
      const audio = new Audio(`data:audio/mpeg;base64,${b64}`);
      setPlaying(true);
      audio.onended = () => setPlaying(false);
      audio.onerror = () => setPlaying(false);
      audio.play().catch(() => setPlaying(false));
    } catch { setPlaying(false); }
  };

  const submit = async (e) => {
    e?.preventDefault?.();
    if (!input.trim() || sending) return;
    if (session && session.turns_used >= session.max_turns) {
      navigate("/auth?mode=register&next=/app/library");
      return;
    }
    const draft = input.trim();
    setInput("");
    setSending(true);
    // Optimistic user bubble
    setMessages((m) => [...m, { id: `tmp-${Date.now()}`, role: "user", text: draft }]);
    try {
      const { data } = await trialApi.post("/trial/turn", { text: draft });
      setMessages((m) => [...m.filter((x) => !x.id.startsWith("tmp-")), data.user_message, data.assistant_message]);
      setSession((s) => ({ ...s, turns_used: data.turns_used }));
      playAudio(data.assistant_message.audio_b64);
    } catch (err) {
      if (err?.response?.status === 402) {
        toast.error("Trial limit reached. Sign up free to keep talking.");
        setSession((s) => ({ ...s, turns_used: s.max_turns }));
      } else {
        toast.error(err?.response?.data?.detail || "Something broke");
      }
    } finally { setSending(false); }
  };

  if (!session) return <p className="p-10 overline text-[#555]">Booting trial channel…</p>;

  const used = session.turns_used;
  const max = session.max_turns;
  const remaining = Math.max(0, max - used);
  const limitReached = used >= max;
  const persona = session.persona;
  const mode = playing ? "ai" : "idle";

  return (
    <div className="min-h-screen bg-[#050505] text-[#f0f0f0]" data-testid="try-page">
      <header className="border-b border-[#222] px-6 md:px-12 py-4 flex items-center justify-between">
        <Link to="/"><img src="/logo-full.png" alt="Soliloquy" className="h-12 w-auto" /></Link>
        <div className="flex items-center gap-3">
          <span className="overline text-[#a0a0a0] hidden md:inline" data-testid="try-counter">
            Turns left: <span className="text-white">{remaining} / {max}</span>
          </span>
          <Link to="/auth?mode=register&next=/app/library" data-testid="try-signup-cta" className="btn-primary">
            Sign up free
          </Link>
        </div>
      </header>

      <div className="grid grid-cols-1 lg:grid-cols-12">
        <section className="lg:col-span-8 border-r border-[#222] flex flex-col">
          <div className="px-6 md:px-10 py-6 border-b border-[#222]">
            <p className="overline text-[#00E5FF] mb-2">// Trial channel — no signup required</p>
            <h1 className="font-display font-black tracking-tighter text-4xl md:text-5xl" data-testid="try-persona-name">
              {persona.name}
            </h1>
            <p className="text-[#a0a0a0] mt-2">{persona.archetype}</p>
            <p className="overline mt-4 text-[#a0a0a0]"><span className="text-[#555]">OBJECTIVE · </span>{persona.objective}</p>
          </div>

          <div className="flex-1 flex flex-col items-center justify-center px-6 md:px-10 py-10">
            <p className="overline text-[#555] mb-6">
              // {mode === "ai" ? `${persona.name} speaking…` : "Standby — type to speak"}
            </p>
            <AudioVisualizer mode={mode} />
          </div>

          {limitReached ? (
            <div className="border-t border-[#222] px-6 md:px-10 py-6 bg-[#0a0a0a]" data-testid="try-limit-banner">
              <p className="overline text-[#FF3B30] mb-2">// Trial complete</p>
              <p className="font-display text-2xl tracking-tight mb-2">You&apos;ve used your 3 free turns.</p>
              <p className="text-[#a0a0a0] text-sm mb-4">Sign up free to keep talking with Rourke, forge your own characters, and unlock 30 voice turns per month on the Free tier.</p>
              <Link to="/auth?mode=register&next=/app/library" data-testid="try-banner-cta" className="btn-primary inline-flex items-center gap-2">
                Sign up free <ArrowRight size={14} weight="bold" />
              </Link>
            </div>
          ) : (
            <form onSubmit={submit} className="border-t border-[#222] px-6 md:px-10 py-6 flex items-center gap-1" data-testid="try-form">
              <input
                data-testid="try-input"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                className="cockpit-input"
                placeholder="Type your line…"
                autoFocus
              />
              <button type="submit" disabled={sending || !input.trim()} className="btn-primary inline-flex items-center gap-2">
                <PaperPlaneTilt size={14} weight="fill" /> {sending ? "…" : "Send"}
              </button>
            </form>
          )}
        </section>

        <aside className="lg:col-span-4 flex flex-col h-[calc(100vh)] sticky top-0">
          <div className="px-6 py-5 border-b border-[#222] flex items-center justify-between">
            <p className="overline">// Transcript</p>
            <span className="overline text-[#555]" data-testid="try-counter-side">{used}/{max}</span>
          </div>
          <div className="flex-1 overflow-y-auto scroll-stealth px-6 py-4 space-y-4">
            {messages.length === 0 && (
              <p className="overline text-[#555]">Type your first line to begin the scene.</p>
            )}
            {messages.map((m) => (
              <div key={m.id}>
                <p className="overline text-[#555] mb-1">{m.role === "user" ? "YOU" : persona.name.toUpperCase()}</p>
                <p className={`text-sm leading-relaxed ${m.role === "user" ? "text-[#FF3B30]" : "text-[#00E5FF]"}`}>{m.text}</p>
              </div>
            ))}
            {used >= 1 && !limitReached && (
              <div className="border border-[#FFCC00] p-4 mt-6 sticky bottom-0 bg-[#0a0a0a]" data-testid="try-upsell-banner">
                <p className="overline text-[#FFCC00] mb-2"><Lock size={12} weight="fill" className="inline mr-1" /> Liking this?</p>
                <p className="text-sm text-[#f0f0f0] mb-3">Sign up free to forge your own characters and unlock 10× the turns. No credit card.</p>
                <Link to="/auth?mode=register&next=/app/library" className="btn-primary inline-flex items-center gap-2 text-xs">
                  Create free account <ArrowRight size={12} weight="bold" />
                </Link>
              </div>
            )}
            <div ref={transcriptEndRef} />
          </div>
        </aside>
      </div>
    </div>
  );
}

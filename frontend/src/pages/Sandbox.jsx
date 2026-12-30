import React, { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import api, { API } from "../lib/api";
import { toast } from "sonner";
import AudioVisualizer from "../components/AudioVisualizer";
import StageDirection from "../components/StageDirection";
import MoodDriftHUD from "../components/MoodDriftHUD";
import { useAuth } from "../contexts/AuthContext";
import useAudioStream from "../hooks/useAudioStream";
import useSSE from "../hooks/useSSE";
import extractActions from "../lib/extractActions";
import { streamMp3 } from "../lib/streamingAudio";
import {
  Microphone,
  StopCircle,
  PaperPlaneTilt,
  ArrowLeft,
  Waveform,
  Keyboard,
  User,
  Translate,
  Sparkle,
  DownloadSimple,
  FilePdf,
  FileText,
  Paperclip,
  X,
  Files,
  CheckCircle,
  DiceFive,
  DiceSix,
} from "@phosphor-icons/react";

function Avatar({ src, label, size = 32, fallbackColor = "#222" }) {
  if (src) {
    return (
      <img
        src={src}
        alt={label || "avatar"}
        style={{ width: size, height: size }}
        className="object-cover border border-[#222] shrink-0"
      />
    );
  }
  return (
    <div
      style={{ width: size, height: size, background: fallbackColor }}
      className="border border-[#222] flex items-center justify-center shrink-0"
    >
      <User size={Math.floor(size * 0.55)} className="text-[#555]" />
    </div>
  );
}


/**
 * DiceCardBubble — visual card for a `kind:"dice"` message produced by
 * POST /api/sessions/{sid}/dice. Rendered inline in the chat flow next to
 * normal user/assistant bubbles so the roll pops without dominating the
 * transcript. Colour-codes outcome: critical-success = green, pass = cyan,
 * fail = amber, critical-fail = red.
 */
function DiceCardBubble({ msg }) {
  const meta = msg.dice_meta || {};
  const outcomeMeta = {
    critical_success: { label: "CRIT SUCCESS", border: "border-[#00FF7F]", accent: "text-[#00FF7F]", bg: "bg-[#00FF7F0a]" },
    pass:             { label: "SUCCESS",      border: "border-[#00E5FF]", accent: "text-[#00E5FF]", bg: "bg-[#00E5FF0a]" },
    fail:             { label: "FAILURE",      border: "border-[#FFCC00]", accent: "text-[#FFCC00]", bg: "bg-[#FFCC0008]" },
    critical_fail:    { label: "CRIT FAIL",    border: "border-[#FF3B30]", accent: "text-[#FF3B30]", bg: "bg-[#FF3B3008]" },
  }[meta.outcome] || { label: (meta.outcome || "").toUpperCase(), border: "border-[#555]", accent: "text-white", bg: "bg-[#0a0a0a]" };

  const modStr = (meta.modifier || 0) > 0
    ? `+${meta.modifier}`
    : (meta.modifier || 0) < 0
      ? `${meta.modifier}`
      : "";

  return (
    <div className="flex gap-3" data-testid={`msg-dice-${msg.id}`}>
      <div
        style={{ width: 28, height: 28 }}
        className="border border-[#222] flex items-center justify-center shrink-0 bg-[#111]"
      >
        <DiceSix size={16} weight="duotone" className="text-[#FFCC00]" />
      </div>
      <div className="min-w-0 flex-1">
        <p className="overline text-[#555] mb-1">
          OPERATOR <span className="text-[#FFCC00]">// dice roll</span>
        </p>
        <div
          data-testid={`dice-card-${msg.id}`}
          className={`inline-flex items-stretch gap-0 border ${outcomeMeta.border} ${outcomeMeta.bg} max-w-full`}
        >
          {/* d20 big number */}
          <div className="px-4 py-3 border-r border-[#222] flex flex-col items-center justify-center min-w-[70px]">
            <p className="overline text-[#555] mb-0.5">d20</p>
            <p
              data-testid={`dice-natural-${msg.id}`}
              className={`font-display text-3xl leading-none tracking-tighter ${outcomeMeta.accent}`}
            >
              {meta.natural}
            </p>
          </div>
          {/* Total vs DC */}
          <div className="px-4 py-3 border-r border-[#222] flex flex-col justify-center min-w-[120px]">
            <p className="overline text-[#555] mb-0.5">total {modStr && <span className="text-[#a0a0a0]">({meta.natural}{modStr})</span>}</p>
            <p className="font-display text-2xl leading-none tracking-tighter text-white">
              {meta.total} <span className="text-[#555] text-base">vs</span> <span className="text-[#a0a0a0]">DC {meta.dc}</span>
            </p>
          </div>
          {/* Outcome + purpose */}
          <div className="px-4 py-3 flex flex-col justify-center min-w-[130px]">
            <p className={`overline mb-0.5 ${outcomeMeta.accent}`} data-testid={`dice-outcome-${msg.id}`}>
              {outcomeMeta.label}
            </p>
            {meta.purpose && (
              <p className="text-xs text-[#a0a0a0] leading-tight truncate" title={meta.purpose}>
                {meta.purpose}
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}


function DiceRollerPanel({ sessionId, dcLadder, onRolled, disabled }) {
  const [dc, setDc] = useState(15);
  const [modifier, setModifier] = useState(0);
  const [purpose, setPurpose] = useState("");
  const [rolling, setRolling] = useState(false);

  const doRoll = async () => {
    if (rolling || disabled) return;
    setRolling(true);
    try {
      const { data } = await api.post(`/sessions/${sessionId}/dice`, {
        dc: Number(dc),
        modifier: Number(modifier),
        purpose: purpose.trim(),
      });
      onRolled(data);
      // Small UX touch: clear the purpose so the operator can queue up a
      // fresh check without deleting the last one manually. DC + modifier
      // stay put — most encounters ask for multiple rolls at the same DC.
      setPurpose("");
      toast.success(`Rolled ${data.dice_meta.natural} → ${data.dice_meta.outcome.replace("_", " ")}`);
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Roll failed");
    } finally {
      setRolling(false);
    }
  };

  return (
    <div
      data-testid="dice-roller-panel"
      className="cockpit-card p-3 mb-3 border border-[#FFCC0044] bg-[#FFCC0006]"
    >
      <div className="flex items-center gap-2 mb-2">
        <DiceSix size={14} weight="duotone" className="text-[#FFCC00]" />
        <p className="overline text-[#FFCC00]">// TTRPG · 1d20 roll</p>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col text-xs">
          <span className="overline text-[#555] mb-1">DC</span>
          <select
            value={dc}
            onChange={(e) => setDc(e.target.value)}
            data-testid="dice-dc-select"
            className="bg-[#0a0a0a] border border-[#222] text-white text-sm px-2 py-1.5 focus:border-[#FFCC00] outline-none"
          >
            {(dcLadder && dcLadder.length ? dcLadder : [
              { dc: 5, label: "Trivial" }, { dc: 10, label: "Easy" }, { dc: 15, label: "Medium" },
              { dc: 20, label: "Hard" }, { dc: 25, label: "Very Hard" }, { dc: 30, label: "Nearly Impossible" },
            ]).map((r) => (
              <option key={r.dc} value={r.dc}>DC {r.dc} · {r.label}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col text-xs">
          <span className="overline text-[#555] mb-1">Modifier</span>
          <input
            type="number"
            min={-5}
            max={10}
            value={modifier}
            onChange={(e) => setModifier(e.target.value)}
            data-testid="dice-modifier-input"
            className="w-20 bg-[#0a0a0a] border border-[#222] text-white text-sm px-2 py-1.5 focus:border-[#FFCC00] outline-none"
          />
        </label>
        <label className="flex flex-col text-xs flex-1 min-w-[160px]">
          <span className="overline text-[#555] mb-1">Purpose (optional)</span>
          <input
            type="text"
            value={purpose}
            onChange={(e) => setPurpose(e.target.value)}
            placeholder="acrobatics check, persuade guard…"
            maxLength={120}
            data-testid="dice-purpose-input"
            className="bg-[#0a0a0a] border border-[#222] text-white text-sm px-2 py-1.5 focus:border-[#FFCC00] outline-none placeholder:text-[#333]"
          />
        </label>
        <button
          type="button"
          onClick={doRoll}
          disabled={rolling || disabled}
          data-testid="dice-roll-btn"
          className="inline-flex items-center gap-2 px-4 py-2 bg-[#FFCC00] text-black text-xs uppercase tracking-[0.16em] font-medium hover:bg-white transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
        >
          <DiceFive size={14} weight="fill" />
          {rolling ? "Rolling…" : "Roll d20"}
        </button>
      </div>
    </div>
  );
}


/**
 * AmbientMusicPlayer — background ambient track that auto-ducks under the
 * assistant's TTS voice.
 *
 * Pipeline:
 *   <audio> → MediaElementSourceNode → GainNode → destination
 *
 * The GainNode target is (userVolume × 1.0) when the AI is idle, and
 * (userVolume × 0.25) while the AI is speaking. We use exponentialRamp
 * transitions (60ms attack, 300ms release) so ducking sounds musical, not
 * abrupt. Playback is opt-in — the browser will not autoplay audio without
 * a user gesture, so we render an explicit Play button on first render.
 */
function AmbientMusicPlayer({ trackId, catalog, volume, aiSpeaking, onChange, onVolumeChange, sessionId }) {
  const track = trackId ? catalog.find((t) => t.id === trackId) : null;
  const audioRef = useRef(null);
  const ctxRef = useRef(null);
  const gainRef = useRef(null);
  const srcRef = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [buffering, setBuffering] = useState(false);
  const [suggesting, setSuggesting] = useState(false);

  const ensureGraph = () => {
    if (!audioRef.current) return;
    if (!ctxRef.current) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      ctxRef.current = new AC();
    }
    if (!srcRef.current) {
      try {
        srcRef.current = ctxRef.current.createMediaElementSource(audioRef.current);
        gainRef.current = ctxRef.current.createGain();
        gainRef.current.gain.value = volume;
        srcRef.current.connect(gainRef.current).connect(ctxRef.current.destination);
      } catch (e) {
        console.warn("[music] Web Audio unavailable, falling back to element volume", e);
      }
    }
  };

  useEffect(() => {
    const g = gainRef.current;
    const ctx = ctxRef.current;
    if (!g || !ctx) {
      if (audioRef.current) audioRef.current.volume = Math.max(0.001, volume);
      return;
    }
    const target = Math.max(0.001, aiSpeaking ? volume * 0.25 : volume);
    const now = ctx.currentTime;
    const rampMs = aiSpeaking ? 0.06 : 0.3;
    try {
      g.gain.cancelScheduledValues(now);
      g.gain.setValueAtTime(g.gain.value, now);
      g.gain.exponentialRampToValueAtTime(target, now + rampMs);
    } catch {
      g.gain.value = target;
    }
  }, [aiSpeaking, volume]);

  useEffect(() => {
    setPlaying(false);
  }, [trackId]);

  useEffect(() => {
    if (!gainRef.current && audioRef.current) {
      audioRef.current.volume = Math.max(0.001, volume);
    }
  }, [volume]);

  const play = async () => {
    if (!audioRef.current || !track) return;
    ensureGraph();
    try {
      if (ctxRef.current?.state === "suspended") await ctxRef.current.resume();
    } catch { /* non-fatal */ }
    setBuffering(true);
    try {
      await audioRef.current.play();
      setPlaying(true);
    } catch (e) {
      toast.error("Music failed to play (browser blocked autoplay or track unreachable)");
    } finally {
      setBuffering(false);
    }
  };

  const pause = () => {
    if (!audioRef.current) return;
    audioRef.current.pause();
    setPlaying(false);
  };

  const suggestMood = async () => {
    if (suggesting || !sessionId) return;
    setSuggesting(true);
    try {
      const { data } = await api.post(`/sessions/${sessionId}/music/suggest`);
      if (data?.track?.id) {
        onChange(data.track.id);
        toast.success(`Suggested: ${data.track.title}${data.track.artist ? " · " + data.track.artist : ""}`);
      } else if (data?.reason === "empty_catalog") {
        toast.info("Catalog is empty — add tracks via Admin → Ambient Music");
      } else {
        toast.info("No mood match — try picking manually or add tracks with tags matching this persona");
      }
    } catch (e) {
      toast.error("Mood suggestion failed");
    } finally {
      setSuggesting(false);
    }
  };

  if (!catalog || catalog.length === 0) {
    return (
      <div
        data-testid="ambient-music-empty"
        className="cockpit-card p-3 mb-3 border border-[#22a4ff22] bg-[#22a4ff05]"
      >
        <div className="flex items-center gap-2">
          <Sparkle size={14} weight="duotone" className="text-[#22a4ff]" />
          <p className="overline text-[#22a4ff]">// ambient music</p>
          <p className="text-xs text-[#a0a0a0]">
            No tracks in the catalog yet. Ask an admin to add some at{" "}
            <span className="text-white">Admin → Ambient Music</span>.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div
      data-testid="ambient-music-player"
      className="cockpit-card p-3 mb-3 border border-[#22a4ff44] bg-[#22a4ff05]"
    >
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 shrink-0">
          <Sparkle size={14} weight="duotone" className="text-[#22a4ff]" />
          <p className="overline text-[#22a4ff]">// ambient music</p>
        </div>
        <select
          data-testid="ambient-music-picker"
          value={trackId || ""}
          onChange={(e) => {
            const v = e.target.value || null;
            if (playing) pause();
            onChange(v);
          }}
          className="flex-1 min-w-[180px] bg-[#0a0a0a] border border-[#222] text-white text-sm px-2 py-1.5 focus:border-[#22a4ff] outline-none"
        >
          <option value="">— no track —</option>
          {catalog.map((t) => (
            <option key={t.id} value={t.id}>
              {t.category ? `[${t.category}] ` : ""}
              {t.title}
              {t.artist ? ` · ${t.artist}` : ""}
            </option>
          ))}
        </select>
        {/* Mood suggest — reads persona + scene, ranks the catalog by tag
            overlap, and auto-picks the top match. Small UX win: one click
            gets the right music instead of manually scanning the picker. */}
        <button
          type="button"
          onClick={suggestMood}
          disabled={suggesting || !sessionId}
          data-testid="ambient-music-mood-suggest"
          title="Pick a track that matches this persona's mood"
          className="inline-flex items-center gap-1 px-3 py-1.5 border border-[#22a4ff] text-[#22a4ff] text-xs uppercase tracking-[0.16em] hover:bg-[#22a4ff11] transition-colors disabled:opacity-40"
        >
          <Sparkle size={12} weight="duotone" />
          {suggesting ? "…" : "mood"}
        </button>
        <label className="flex items-center gap-2 text-xs text-[#a0a0a0] min-w-[160px]">
          <span className="overline text-[#555]">vol</span>
          <input
            data-testid="ambient-music-volume"
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={volume}
            onChange={(e) => onVolumeChange(Number(e.target.value))}
            className="flex-1 accent-[#22a4ff]"
          />
          <span className="tabular-nums w-8 text-right text-[#a0a0a0]">
            {Math.round(volume * 100)}
          </span>
        </label>
        {track && (
          playing ? (
            <button
              type="button"
              onClick={pause}
              data-testid="ambient-music-pause"
              className="inline-flex items-center gap-1 px-3 py-1.5 border border-[#22a4ff] text-[#22a4ff] text-xs uppercase tracking-[0.16em] hover:bg-[#22a4ff11] transition-colors"
            >
              <StopCircle size={14} weight="fill" /> pause
            </button>
          ) : (
            <button
              type="button"
              onClick={play}
              disabled={buffering}
              data-testid="ambient-music-play"
              className="inline-flex items-center gap-1 px-3 py-1.5 bg-[#22a4ff] text-black text-xs uppercase tracking-[0.16em] hover:bg-white transition-colors disabled:opacity-40"
            >
              <Waveform size={14} weight="fill" />
              {buffering ? "…" : "play"}
            </button>
          )
        )}
        {aiSpeaking && playing && (
          <span
            data-testid="ambient-music-ducking-indicator"
            className="text-[10px] font-mono uppercase tracking-[0.16em] text-[#FFCC00]"
          >
            ducking −12dB
          </span>
        )}
      </div>
      {track && (
        <audio
          ref={audioRef}
          src={track.url}
          loop
          crossOrigin="anonymous"
          preload="none"
          onEnded={() => setPlaying(false)}
          onError={() => {
            setPlaying(false);
            toast.error("Music track unreachable — check the URL in Admin → Ambient Music");
          }}
          data-testid="ambient-music-audio-el"
        />
      )}
    </div>
  );
}


export default function Sandbox() {
  const { sessionId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [session, setSession] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(true);
  const [processing, setProcessing] = useState(false);
  const [textMode, setTextMode] = useState(false);
  const [textInput, setTextInput] = useState("");
  const [polishing, setPolishing] = useState(false);
  const [exportingMd, setExportingMd] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [showSceneModal, setShowSceneModal] = useState(false);
  const [sceneDraft, setSceneDraft] = useState("");
  const [savingScene, setSavingScene] = useState(false);
  const [showReelModal, setShowReelModal] = useState(null); // { messageId }
  const [reels, setReels] = useState([]);
  const [reelsLoaded, setReelsLoaded] = useState(false);
  const [reelNewTitle, setReelNewTitle] = useState("");

  // Translation state — { active: bool, lang: code, byMessage: {id: text}, pending: Set }
  const [translateLang, setTranslateLang] = useState("");  // "" = off
  const [translations, setTranslations] = useState({});    // {msgId: translatedText}
  const [translating, setTranslating] = useState({});      // {msgId: true} while in-flight
  const [languageRegistry, setLanguageRegistry] = useState([]);

  // TTRPG dice mode — cached DC ladder from the backend so the picker never
  // drifts out of sync with the outcome logic. Only fetched once per session.
  const [dcLadder, setDcLadder] = useState([]);

  // Ambient music (Phase 3) — catalog + selected track + volume. The
  // playback + ducking happens inside the AmbientMusicPlayer component;
  // Sandbox owns the state so refreshing the page restores the operator's
  // mood-set instantly. `musicVolume` is the pre-ducking gain (0.0-1.0).
  const [musicCatalog, setMusicCatalog] = useState([]);
  const [musicTrackId, setMusicTrackId] = useState(null);
  const [musicVolume, setMusicVolume] = useState(0.6);
  // Debounce timer for volume-slider persistence — see onVolumeChange below.
  const musicVolumeSaveTimer = useRef(null);

  // Documents capability — only enabled if the persona has can_use_documents.
  // `attachments` holds uploaded files for THIS session, `generatedDocs` holds
  // character-produced documents. The "Make me a document" modal collects
  // an instruction + a format choice and posts to /api/documents/generate.
  const [attachments, setAttachments] = useState([]);
  const [uploadingFile, setUploadingFile] = useState(false);
  const [showDocModal, setShowDocModal] = useState(false);
  const [docInstruction, setDocInstruction] = useState("");
  const [docTitle, setDocTitle] = useState("");
  const [docFormat, setDocFormat] = useState("both"); // "markdown" | "pdf" | "both"
  const [generatingDoc, setGeneratingDoc] = useState(false);
  const [generatedDocs, setGeneratedDocs] = useState([]);
  // Per-session "read" doc IDs persisted to localStorage so the
  // sidebar-panel badge accurately shows only documents the operator hasn't
  // downloaded yet. Toggled to "read" on first download.
  const [readDocIds, setReadDocIds] = useState(() => new Set());
  const fileInputRef = useRef(null);

  const canUseDocuments = !!session?.persona_snapshot?.can_use_documents;

  // Hydrate the "read docs" set from localStorage whenever the session opens.
  // Scoped per-session so distinct chats track their own attachment history.
  useEffect(() => {
    if (!sessionId) return;
    try {
      const raw = localStorage.getItem(`sl_doc_read_${sessionId}`);
      if (raw) setReadDocIds(new Set(JSON.parse(raw)));
    } catch { /* ignore parse failure */ }
  }, [sessionId]);

  // Mark a doc as read + persist. Called on first download click.
  const markDocRead = (docId) => {
    setReadDocIds((prev) => {
      if (prev.has(docId)) return prev;
      const next = new Set(prev);
      next.add(docId);
      try {
        localStorage.setItem(`sl_doc_read_${sessionId}`, JSON.stringify([...next]));
      } catch { /* ignore quota errors */ }
      return next;
    });
  };

  // Unread count for the sidebar-panel badge — driven off the canonical
  // generatedDocs list, not the synthetic inline messages.
  const unreadDocCount = generatedDocs.reduce(
    (n, d) => n + (readDocIds.has(d.id) ? 0 : 1),
    0,
  );

  // Collapsed state for the sticky doc tray at the top of the transcript.
  // Auto-expands the first time a new (unread) doc lands so the user sees
  // it without an extra click; subsequent visits respect the user's choice.
  const [docTrayOpen, setDocTrayOpen] = useState(false);
  useEffect(() => {
    if (unreadDocCount > 0) setDocTrayOpen(true);
  }, [unreadDocCount]);

  const transcriptEndRef = useRef(null);

  // Push-to-talk audio + playback
  const audioStream = useAudioStream(async (blob) => {
    await submitAudio(blob);
  });
  const {
    recording,
    playing,
    level: micLevel,
    startRecording,
    stopRecording,
    playB64: playAssistantAudio,
    getAudioContext,
  } = audioStream;

  // SSE stream client
  const { stream: sseStream } = useSSE();
  // Active streaming-TTS handle. When the user starts talking we call .stop()
  // on it so the AI shuts up immediately ("interrupt-on-talk").
  const activeStreamRef = useRef(null);
  // Mirrors the streaming-TTS lifecycle so the UI can show "AI SPEAKING — TAP
  // TO INTERRUPT" and flip the push-to-talk label to "Interrupt & talk" even
  // when the legacy <audio> element (tracked by useAudioStream.playing) isn't
  // in use. Set true on first audio byte; false on end / abort / error.
  const [aiStreaming, setAiStreaming] = useState(false);

  const stopActiveStream = () => {
    try { activeStreamRef.current?.stop?.(); } catch { /* noop */ }
    activeStreamRef.current = null;
    setAiStreaming(false);
  };

  useEffect(() => {
    (async () => {
      try {
        const [s, m] = await Promise.all([
          api.get(`/sessions/${sessionId}`),
          api.get(`/sessions/${sessionId}/messages`),
        ]);
        setSession(s.data);
        setMessages(m.data);
        // Only fetch attachment + doc lists if the persona has documents
        // capability. For everyone else these endpoints would 403 and the
        // UI doesn't show the button anyway, so skip to save a round-trip.
        if (s.data?.persona_snapshot?.can_use_documents) {
          api.get(`/sessions/${sessionId}/attachments`).then(({ data }) => setAttachments(data || [])).catch(() => {});
          api.get(`/sessions/${sessionId}/documents`).then(({ data }) => setGeneratedDocs(data || [])).catch(() => {});
        }
        // TTRPG personas get a DC ladder for the dice roller panel. Fetched
        // lazily so the network waterfall for non-TTRPG sessions stays clean.
        if ((s.data?.persona_snapshot?.category || "").toLowerCase() === "ttrpg") {
          api.get("/ttrpg/dc-ladder").then(({ data }) => setDcLadder(data?.ladder || [])).catch(() => {});
        }
        // Ambient music — hydrate from the session doc and load the catalog
        // so the picker is populated on first render. Empty catalog is fine;
        // AmbientMusicPlayer degrades to a "no tracks yet" state.
        setMusicTrackId(s.data?.music_track_id || null);
        setMusicVolume(
          typeof s.data?.music_volume === "number" ? s.data.music_volume : 0.6
        );
        api.get("/music/tracks")
          .then(({ data }) => setMusicCatalog(data?.tracks || []))
          .catch(() => {});
      } catch (e) {
        toast.error("Could not open session");
        navigate("/app/library");
      } finally {
        setLoading(false);
      }
    })();
    // Unmount / session-change: kill any in-flight TTS so it doesn't continue
    // playing once the operator leaves the cockpit.
    return () => { stopActiveStream(); };
  }, [sessionId, navigate]);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Lazy-load language registry only when the user opens the translate dropdown
  const loadLanguageRegistry = async () => {
    if (languageRegistry.length) return;
    try {
      const r = await api.get("/languages");
      setLanguageRegistry(r.data?.languages || []);
    } catch {      toast.error("Could not load language list");
    }
  };

  const submitAudio = async (blob) => {
    setProcessing(true);
    try {
      const fd = new FormData();
      fd.append("audio", blob, "input.webm");
      const { data } = await api.post(`/sessions/${sessionId}/turn/audio`, fd, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 60000,
      });
      setMessages((m) => [...m, data.user_message, data.assistant_message]);
      playWithMixer(data.assistant_message.audio_b64);
      // Royce soft-warning came back attached to the assistant message.
      const royce = data.assistant_message?.royce_warning;
      if (royce && typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("sl-royce-warning", { detail: royce }));
      }
    } catch (err) {
      // 451 = Royce hard block — axios interceptor already dispatched the
      // modal event; suppress the generic toast.
      if (err?.response?.status !== 451) {
        toast.error(err?.response?.data?.detail || "Turn failed");
      }
    } finally {
      setProcessing(false);
    }
  };

  const handleStartRecording = async () => {
    if (processing) return;
    // Interrupt-on-talk: if the AI is mid-stream (or mid-playback), kill it
    // BEFORE we open the mic so the mic doesn't capture speaker feedback.
    stopActiveStream();
    const ok = await startRecording();
    if (!ok) toast.error("Microphone access denied");
  };

  // Build the mixer payload for useAudioStream.playB64 from the persona
  // snapshot. Defaults to identity so older persona docs (no mixer fields) play
  // through the cheap no-Web-Audio path.
  const personaMixer = session?.persona_snapshot
    ? {
        pitch: parseFloat(session.persona_snapshot.mixer_pitch || 0),
        reverb: parseFloat(session.persona_snapshot.mixer_reverb || 0),
        volume: parseFloat(session.persona_snapshot.mixer_volume ?? 1),
        // DAW Pro fields — identity defaults so legacy personas don't
        // accidentally pick up effects.
        eq_low: parseFloat(session.persona_snapshot.mixer_eq_low || 0),
        eq_mid: parseFloat(session.persona_snapshot.mixer_eq_mid || 0),
        eq_high: parseFloat(session.persona_snapshot.mixer_eq_high || 0),
        compressor: parseFloat(session.persona_snapshot.mixer_compressor || 0),
        deesser: parseFloat(session.persona_snapshot.mixer_deesser || 0),
        // DAW Studio FX — same identity-default treatment.
        distortion: parseFloat(session.persona_snapshot.mixer_distortion || 0),
        telephone: parseFloat(session.persona_snapshot.mixer_telephone || 0),
        width: parseFloat(session.persona_snapshot.mixer_width || 0),
        echo: parseFloat(session.persona_snapshot.mixer_echo || 0),
        wobble: parseFloat(session.persona_snapshot.mixer_wobble || 0),
      }
    : null;
  const playWithMixer = (b64) => playAssistantAudio(b64, personaMixer);

  const submitText = async (e) => {
    e?.preventDefault?.();
    if (!textInput.trim() || processing) return;
    // Same interrupt-on-talk semantics as push-to-talk: typing a new line
    // mid-AI-utterance kills the current stream so the next reply doesn't
    // stack on top.
    stopActiveStream();
    const draft = textInput.trim();
    setTextInput("");
    await streamTurn(draft);
  };

  // Polish — runs the user's draft through Claude Haiku to fix grammar,
  // tighten language, strip filler. Updates the input box in place. Soft
  // rate-limit on the server.
  const polishText = async () => {
    const draft = textInput.trim();
    if (!draft || polishing) return;
    setPolishing(true);
    try {
      const r = await api.post("/prompt-helper", { text: draft, mode: "polish" });
      const cleaned = (r.data?.text || "").trim();
      if (cleaned) setTextInput(cleaned);
      else toast.info("Nothing to polish");
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Polish failed");
    } finally {
      setPolishing(false);
    }
  };

  // ---- Documents capability (only available when the persona has
  // can_use_documents = true). Upload handler streams the file via
  // multipart, then prepends the extracted text to the LLM context on
  // the next turn automatically. ----
  const onFilePicked = async (ev) => {
    const file = ev.target?.files?.[0];
    if (file) await uploadAttachment(file);
    // Clear input so the same file can be re-picked if upload fails.
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const [uploadProgress, setUploadProgress] = useState(0);

  const uploadAttachment = async (file) => {
    if (uploadingFile) return;
    setUploadingFile(true);
    setUploadProgress(0);
    const toastId = toast.loading(`Uploading ${file.name}…`);
    try {
      const fd = new FormData();
      fd.append("file", file);
      // Long timeout — PDF text extraction is CPU-bound and can legitimately
      // run for 30-60s on a hundred-page PDF. Axios default would have given
      // up at 0ms (= browser default) which intermittently looked like a
      // failed upload to the user. Combined with the backend's
      // asyncio.to_thread fix this should eliminate the "upload 3 times"
      // behaviour entirely.
      const { data } = await api.post(`/sessions/${sessionId}/attachments`, fd, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 180_000,
        onUploadProgress: (e) => {
          if (e?.total) {
            const pct = Math.round((e.loaded / e.total) * 100);
            setUploadProgress(pct);
            toast.loading(
              pct >= 100 ? `Extracting text from ${file.name}…` : `Uploading ${file.name}… ${pct}%`,
              { id: toastId },
            );
          }
        },
      });
      // Re-fetch attachments to get the canonical list (server is source of truth).
      const r = await api.get(`/sessions/${sessionId}/attachments`);
      setAttachments(r.data || []);
      toast.success(`Attached: ${data.original_filename}`, { id: toastId });
    } catch (err) {
      const msg = err?.code === "ECONNABORTED"
        ? "Upload timed out — try a smaller file or retry."
        : err?.response?.data?.detail || "Upload failed";
      toast.error(msg, { id: toastId });
    } finally {
      setUploadingFile(false);
      setUploadProgress(0);
    }
  };

  const removeAttachment = async (attachmentId) => {
    try {
      await api.delete(`/sessions/${sessionId}/attachments/${attachmentId}`);
      setAttachments((prev) => prev.filter((a) => a.id !== attachmentId));
    } catch (err) {
      toast.error("Could not remove attachment");
    }
  };

  const generateDocument = async () => {
    if (!docInstruction.trim() || generatingDoc) return;
    setGeneratingDoc(true);
    try {
      const { data } = await api.post("/documents/generate", {
        session_id: sessionId,
        instruction: docInstruction.trim(),
        title: docTitle.trim(),
        format: docFormat,
      });
      // Optimistic prepend; re-fetch authoritative list for any other
      // fields the slim row needs.
      const newDoc = {
        id: data.id,
        title: data.title,
        base_name: data.base_name,
        format: data.format,
        created_at: data.created_at,
      };
      setGeneratedDocs((prev) => [newDoc, ...prev]);

      // iMessage-style inline attachment bubble — push a synthetic message
      // into the transcript flow right after the latest exchange. The user
      // sees the document appear AS the character "sending" it, with the
      // download buttons right there in the chat. No hunting the sidebar.
      // Keyed off `_doc` so the renderer knows to draw the attachment card
      // instead of the usual text bubble.
      setMessages((prev) => [
        ...prev,
        {
          id: `doc-msg-${data.id}`,
          session_id: sessionId,
          role: "assistant",
          text: "",
          _doc: newDoc,
          created_at: data.created_at,
        },
      ]);

      toast.success(`📄 ${data.title} — ready to download`, {
        description: "Tap the bubble in the chat to grab the file",
        duration: 5000,
      });
      setShowDocModal(false);
      setDocInstruction("");
      setDocTitle("");
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not generate document");
    } finally {
      setGeneratingDoc(false);
    }
  };

  const downloadGeneratedDoc = async (docId, format) => {
    try {
      const r = await api.get(`/documents/${docId}/download?format=${format}`, { responseType: "blob" });
      const meta = generatedDocs.find((d) => d.id === docId);
      const base = meta?.base_name || "document";
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${base}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
      // Clear the unread badge for this doc.
      markDocRead(docId);
    } catch (err) {
      toast.error("Download failed");
    }
  };

  // Transcript export — POSTs to /api/sessions/{id}/export.{md,pdf} and
  // triggers a browser download. PDF takes a beat to render server-side.
  const exportTranscript = async (format) => {
    const isPdf = format === "pdf";
    if (isPdf) setExportingPdf(true); else setExportingMd(true);
    try {
      const r = await api.get(`/sessions/${sessionId}/export.${format}`, {
        responseType: "blob",
      });
      const blob = new Blob([r.data], {
        type: isPdf ? "application/pdf" : "text/markdown",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const personaSlug = (session?.persona_snapshot?.name || "session")
        .toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 40);
      a.download = `soliloquy-${personaSlug}-${sessionId.slice(0, 8)}.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      toast.success(`Transcript exported (${format.toUpperCase()})`);
    } catch (err) {
      toast.error(err?.response?.data?.detail || `Export failed`);
    } finally {
      setExportingMd(false);
      setExportingPdf(false);
    }
  };

  const streamTurn = async (userText) => {
    setProcessing(true);
    const tempId = `tmp-${Date.now()}`;
    const asstTempId = `asst-${Date.now()}`;
    setMessages((m) => [
      ...m,
      { id: tempId, role: "user", text: userText, created_at: new Date().toISOString() },
      { id: asstTempId, role: "assistant", text: "", created_at: new Date().toISOString(), _streaming: true },
    ]);

    let finalText = "";

    const handleEvent = (evt) => {
      if (evt.type === "user") {
        setMessages((m) => m.map((x) => (x.id === tempId ? { ...x, id: evt.id } : x)));
      } else if (evt.type === "royce") {
        // Soft-warning emitted mid-stream by Mr. Royce — fire the modal in
        // parallel with the persona reply.
        if (evt.warning && typeof window !== "undefined") {
          window.dispatchEvent(new CustomEvent("sl-royce-warning", { detail: evt.warning }));
        }
      } else if (evt.type === "delta") {
        finalText += evt.content;
        setMessages((m) =>
          m.map((x) => (x.id === asstTempId ? { ...x, text: (x.text || "") + evt.content } : x)),
        );
      } else if (evt.type === "meta") {
        setMessages((m) =>
          m.map((x) =>
            x.id === asstTempId
              ? { ...x, mood: evt.mood, progress: evt.progress, intent: evt.intent }
              : x,
          ),
        );
      } else if (evt.type === "audio") {
        // Legacy inline base64 audio path. Still firing for the `stream_audio=true`
        // fallback. New flow: we skip this and start the streaming TTS the
        // moment the `done` event fires.
        playWithMixer(evt.b64);
        setMessages((m) => m.map((x) => (x.id === asstTempId ? { ...x, audio_b64: evt.b64 } : x)));
      } else if (evt.type === "done") {
        const finalAsstText = evt.text || finalText;
        setMessages((m) =>
          m.map((x) =>
            x.id === asstTempId
              ? {
                  ...x,
                  id: evt.id,
                  text: finalAsstText,
                  actions: Array.isArray(evt.actions) ? evt.actions : x.actions,
                  _streaming: false,
                }
              : x,
          ),
        );
        // Streaming TTS — fire the audio fetch the MOMENT the reply text is
        // finalised. The MediaSource player begins playback ~250-400ms later
        // (Flash v2.5 / OpenAI TTS first-byte time) instead of waiting for the
        // full synthesis to finish.
        if (evt.id && finalAsstText) {
          stopActiveStream();
          const ctx = getAudioContext?.();
          const handle = streamMp3(
            `${API}/sessions/${sessionId}/voice/stream`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              credentials: "include",
              body: JSON.stringify({ message_id: evt.id }),
            },
            {
              audioContext: ctx,
              mixer: personaMixer,
              onStart: () => { setAiStreaming(true); },
              onError: (err) => {
                setAiStreaming(false);
                console.warn("[stream-tts] failed; relying on inline b64", err);
              },
              onEnd: () => {
                setAiStreaming(false);
                if (activeStreamRef.current === handle) {
                  activeStreamRef.current = null;
                }
              },
            },
          );
          activeStreamRef.current = handle;
        }
      } else if (evt.type === "error") {
        toast.error(evt.detail || "Stream error");
      }
    };

    try {
      // `stream_audio=false` → backend skips the slow inline TTS round-trip
      // because we're firing the streaming /voice/stream endpoint on `done`.
      await sseStream(`${API}/sessions/${sessionId}/turn/stream?stream_audio=false`, { text: userText }, handleEvent);
    } catch (err) {
      // 451 = Royce hard block. useSSE already dispatched the warning event;
      // here we just clean up the optimistic UI bubbles and stay quiet.
      if (err?.code === "ROYCE_BLOCKED") {
        setMessages((m) => m.filter((x) => x.id !== asstTempId && x.id !== tempId));
      } else {
        toast.error(err?.message || "Streaming failed");
        setMessages((m) => m.filter((x) => x.id !== asstTempId));
      }
    } finally {
      setProcessing(false);
    }
  };

  // Per-message translation. Returns the translated string. Caches by msg.id.
  const fetchTranslation = async (msg, targetLang) => {
    if (!msg || !targetLang) return null;
    if (translations[`${msg.id}:${targetLang}`]) return translations[`${msg.id}:${targetLang}`];
    if (translating[msg.id]) return null;
    setTranslating((t) => ({ ...t, [msg.id]: true }));
    try {
      // Optimistic-id messages have no DB row yet — fall back to ad-hoc /translate.
      const isPersisted = !String(msg.id).startsWith("tmp-") && !String(msg.id).startsWith("asst-");
      const url = isPersisted ? `/messages/${msg.id}/translate` : `/translate`;
      const body = isPersisted ? { target_lang: targetLang } : { text: msg.text, target_lang: targetLang };
      const r = await api.post(url, body);
      const out = r.data?.translated || "";
      setTranslations((t) => ({ ...t, [`${msg.id}:${targetLang}`]: out }));
      return out;
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Translation failed");
      return null;
    } finally {
      setTranslating((t) => {
        const next = { ...t };
        delete next[msg.id];
        return next;
      });
    }
  };

  // When translateLang changes, batch-translate every message that's not cached yet.
  useEffect(() => {
    if (!translateLang) return;
    let cancelled = false;
    (async () => {
      for (const m of messages) {
        if (cancelled) break;
        if (!m.text) continue;
        const key = `${m.id}:${translateLang}`;
        if (translations[key]) continue;
        await fetchTranslation(m, translateLang);
      }
    })();
    return () => { cancelled = true; };
  }, [translateLang, messages.length]);

  if (loading) return <p className="p-10 overline text-[#555]">Booting session…</p>;
  const persona = session?.persona_snapshot;

  // `aiSpeaking` = legacy <audio> playback OR streaming MP3 mid-flight.
  // Drives the "Interrupt & talk" CTA, the AI visualizer mode, and the
  // mic-meter "AI SPEAKING — TAP TO INTERRUPT" label.
  const aiSpeaking = playing || aiStreaming;
  const mode = recording ? "user" : aiSpeaking ? "ai" : "idle";
  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");
  const mood = lastAssistant?.mood;
  const progress = typeof lastAssistant?.progress === "number" ? lastAssistant.progress : null;
  const intent = lastAssistant?.intent;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 min-h-[calc(100vh)]" data-testid="sandbox-page">
      {/* Stage */}
      <section className="lg:col-span-8 border-r border-[#222] flex flex-col">
        <div className="px-6 md:px-10 py-5 border-b border-[#222] flex items-center justify-between flex-wrap gap-2">
          <button onClick={() => navigate("/app/library")} className="overline text-[#a0a0a0] hover:text-white inline-flex items-center gap-2" data-testid="sandbox-back-btn">
            <ArrowLeft size={14} weight="bold" /> Library
          </button>
          <div className="flex items-center gap-2 flex-wrap">
            <button
              data-testid="sandbox-export-md-btn"
              onClick={() => exportTranscript("md")}
              disabled={exportingMd || messages.length === 0}
              title="Download transcript as Markdown"
              className="overline text-[#a0a0a0] hover:text-white inline-flex items-center gap-1.5 border border-[#222] px-2.5 py-1.5 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <FileText size={12} weight="bold" /> {exportingMd ? "…" : "MD"}
            </button>
            <button
              data-testid="sandbox-export-pdf-btn"
              onClick={() => exportTranscript("pdf")}
              disabled={exportingPdf || messages.length === 0}
              title="Download transcript as PDF"
              className="overline text-[#a0a0a0] hover:text-white inline-flex items-center gap-1.5 border border-[#222] px-2.5 py-1.5 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <FilePdf size={12} weight="bold" /> {exportingPdf ? "…" : "PDF"}
            </button>
            <p className="overline text-[#555]">SESSION · {sessionId.slice(0, 8)}</p>
          </div>
        </div>

        <div className="px-6 md:px-10 py-6 border-b border-[#222]">
          <p className="overline mb-2">// In conversation with</p>
          <div className="flex items-start gap-4">
            <Avatar src={persona.avatar_url} label={persona.name} size={64} />
            <div className="min-w-0">
              <h1 className="font-display font-black tracking-tighter text-4xl md:text-5xl" data-testid="sandbox-persona-name">
                {persona.name}
              </h1>
              <p className="text-[#a0a0a0] mt-2">{persona.archetype}</p>
            </div>
          </div>
          <div className="flex gap-1 mt-4 flex-wrap">
            <span className="overline border border-[#222] px-3 py-1">{persona.voice.toUpperCase()}</span>
            <span className="overline border border-[#222] px-3 py-1">{persona.style}</span>
            <span className="overline border border-[#222] px-3 py-1">SPEED {parseFloat(persona.speed).toFixed(2)}x</span>
            {persona.voice_provider === "elevenlabs" && (
              <span className="overline border border-[#FFCC00] text-[#FFCC00] px-3 py-1">ELEVENLABS</span>
            )}
          </div>

          <div className="mt-5 border border-[#222] p-4 bg-[#0a0a0a]" data-testid="sandbox-scene-block">
            <div className="flex items-center justify-between mb-2">
              <p className="overline text-[#00E5FF]">// Scene</p>
              <button
                data-testid="sandbox-scene-edit-btn"
                onClick={() => { setSceneDraft(session?.scene || ""); setShowSceneModal(true); }}
                className="overline text-[#a0a0a0] hover:text-white"
              >
                {session?.scene ? "Edit" : "Set scene"}
              </button>
            </div>
            <p className="text-[#a0a0a0] text-sm leading-relaxed" data-testid="sandbox-scene-text">
              {session?.scene || <span className="text-[#555] italic">No scene set. The character will improvise context. Click &quot;Set scene&quot; to ground the roleplay in a specific setting.</span>}
            </p>
          </div>
        </div>

        {/* Visualizer */}
        <div className="flex-1 flex flex-col items-center justify-center px-6 md:px-10 py-10" data-testid="sandbox-stage">
          <p className="overline text-[#555] mb-6">
            // {mode === "user" ? "Listening to operator…" : mode === "ai" ? `${persona.name} speaking…` : "Standby — push to talk"}
          </p>
          <AudioVisualizer mode={mode} level={micLevel} />

          {/* Mood / Objective Drift HUD */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-1 mt-10 w-full max-w-3xl" data-testid="drift-hud">
            <div className="border border-[#222] p-4">
              <p className="overline text-[#555] mb-2">// Mood</p>
              <p className="font-display text-xl tracking-tight" data-testid="hud-mood">
                {mood ? mood.toUpperCase() : "—"}
              </p>
            </div>
            <div className="border border-[#222] p-4">
              <p className="overline text-[#555] mb-2">// Objective drift</p>
              <div className="h-2 bg-[#141414] mb-2">
                <div
                  className="h-2 bg-[#00E5FF] transition-all"
                  style={{ width: `${progress ?? 0}%` }}
                  data-testid="hud-progress-bar"
                />
              </div>
              <p className="font-display text-sm tracking-tight" data-testid="hud-progress-value">
                {progress !== null ? `${progress}% TOWARD GOAL` : "AWAITING SIGNAL"}
              </p>
            </div>
            <div className="border border-[#222] p-4">
              <p className="overline text-[#555] mb-2">// Intent</p>
              <p className="font-display text-sm tracking-tight" data-testid="hud-intent">
                {intent || "—"}
              </p>
            </div>
          </div>

          <p className="overline mt-8 text-center max-w-md text-[#a0a0a0]" data-testid="sandbox-objective">
            <span className="text-[#555]">OBJECTIVE · </span>
            {persona.objective}
          </p>
        </div>

        {/* Controls */}
        <div className="border-t border-[#222] px-6 md:px-10 py-6 flex flex-col gap-3">
          {/* Ambient music — background track with WebAudio ducking that
              drops gain by ~12dB while the AI is speaking so voice sits
              cleanly on top. State persists via /sessions/:id/music. */}
          <AmbientMusicPlayer
            sessionId={sessionId}
            trackId={musicTrackId}
            catalog={musicCatalog}
            volume={musicVolume}
            aiSpeaking={aiSpeaking}
            onChange={(next) => {
              setMusicTrackId(next);
              // Persist to session doc; don't block UI on the round-trip.
              api.put(`/sessions/${sessionId}/music`, { music_track_id: next })
                .catch(() => toast.error("Failed to save music selection"));
            }}
            onVolumeChange={(v) => {
              setMusicVolume(v);
              // Debounce persist — the slider fires onChange on every tick
              // (up to ~20/sec), and we don't need to save every microstep.
              // Coalesce writes to 250 ms after the user stops moving.
              if (musicVolumeSaveTimer.current) clearTimeout(musicVolumeSaveTimer.current);
              musicVolumeSaveTimer.current = setTimeout(() => {
                api.put(`/sessions/${sessionId}/music`, { music_volume: v })
                  .catch(() => { /* silent — non-critical */ });
              }, 250);
            }}
          />

          {/* TTRPG dice roller — only rendered when the active persona is
              category=ttrpg. Sits above the mic controls so a GM can queue
              a check without leaving the speaking flow. */}
          {(persona?.category || "").toLowerCase() === "ttrpg" && (
            <DiceRollerPanel
              sessionId={sessionId}
              dcLadder={dcLadder}
              disabled={processing || recording}
              onRolled={(msg) => setMessages((prev) => [...prev, msg])}
            />
          )}

          {/* Persistent mic-level + ducking notice */}
          <div
            className="flex items-center justify-center gap-3 -mt-1"
            data-testid="mic-meter"
          >
            <span
              className="overline text-[#555]"
              data-testid="mic-meter-label"
            >
              {recording ? "MIC LIVE" : aiSpeaking ? "AI SPEAKING — TAP TO INTERRUPT" : "MIC IDLE"}
            </span>
            <div className="relative w-48 h-2 bg-[#0a0a0a] border border-[#222] overflow-hidden">
              <div
                className="absolute inset-y-0 left-0 transition-[width] duration-75 ease-out"
                style={{
                  width: `${Math.min(100, Math.round(micLevel * 100))}%`,
                  background: recording ? "#FF3B30" : "#222222",
                }}
                data-testid="mic-meter-bar"
              />
            </div>
            <span
              className="overline text-[#555] tabular-nums"
              data-testid="mic-meter-pct"
            >
              {String(Math.round(micLevel * 100)).padStart(3, " ")}%
            </span>
          </div>

          {!textMode ? (
            <div className="flex items-center justify-center gap-3">
              {!recording ? (
                <button
                  data-testid="sandbox-record-btn"
                  onClick={handleStartRecording}
                  disabled={processing}
                  className="btn-primary inline-flex items-center gap-3 px-10 py-4"
                >
                  <Microphone size={18} weight="fill" />
                  {processing ? "Generating…" : aiSpeaking ? "Interrupt & talk" : "Push to talk"}
                </button>
              ) : (
                <button
                  data-testid="sandbox-stop-btn"
                  onClick={stopRecording}
                  className="btn-danger rec-pulse inline-flex items-center gap-3 px-10 py-4"
                >
                  <StopCircle size={18} weight="fill" />
                  Release to send
                </button>
              )}
              <button data-testid="sandbox-text-mode-btn" onClick={() => setTextMode(true)} className="btn-secondary inline-flex items-center gap-2">
                <Keyboard size={14} /> Type instead
              </button>
            </div>
          ) : (
            <div className="w-full max-w-3xl mx-auto">
              {/* Attachment chips — only show when persona is documents-capable
                  AND there is at least one attachment. Clicking × soft-deletes. */}
              {canUseDocuments && attachments.length > 0 && (
                <div className="flex flex-wrap gap-2 mb-2" data-testid="sandbox-attachment-chips">
                  {attachments.map((a) => (
                    <div
                      key={a.id}
                      data-testid={`sandbox-attachment-${a.id}`}
                      className="inline-flex items-center gap-2 border border-[#00E5FF44] bg-[#00E5FF0d] px-3 py-1.5 text-xs"
                    >
                      <FileText size={14} weight="bold" className="text-[#00E5FF]" />
                      <span className="text-[#a0a0a0] max-w-[180px] truncate" title={a.original_filename}>{a.original_filename}</span>
                      <button
                        type="button"
                        onClick={() => removeAttachment(a.id)}
                        className="text-[#666] hover:text-[#FF3B30]"
                        data-testid={`sandbox-attachment-remove-${a.id}`}
                        aria-label="Remove attachment"
                      >
                        <X size={12} weight="bold" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
              <form
                onSubmit={submitText}
                className="flex items-center gap-1"
                data-testid="sandbox-text-form"
              >
                {canUseDocuments && (
                  <>
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".pdf,.docx,.txt,.md,.csv,.png,.jpg,.jpeg,.webp,.gif"
                      onChange={onFilePicked}
                      className="hidden"
                      data-testid="sandbox-file-input"
                    />
                    <button
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      disabled={uploadingFile}
                      title="Attach a file (PDF, DOCX, text, image)"
                      data-testid="sandbox-attach-btn"
                      className="btn-secondary p-2 disabled:opacity-40"
                    >
                      <Paperclip size={16} weight="bold" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setShowDocModal(true)}
                      title="Ask the character to write a document"
                      data-testid="sandbox-doc-gen-btn"
                      className="btn-secondary p-2"
                    >
                      <Files size={16} weight="bold" />
                    </button>
                  </>
                )}
                <input
                  data-testid="sandbox-text-input"
                  value={textInput}
                  onChange={(e) => setTextInput(e.target.value)}
                  className="cockpit-input flex-1 min-w-0"
                  placeholder="Type your line…"
                  autoFocus
                />
                <button
                  type="button"
                  data-testid="sandbox-polish-btn"
                  onClick={polishText}
                  disabled={polishing || !textInput.trim()}
                  title="Polish — clean grammar + filler via AI"
                  className="btn-secondary inline-flex items-center gap-2 whitespace-nowrap disabled:opacity-40"
                >
                  <Sparkle size={14} weight="fill" /> {polishing ? "Polishing…" : "Polish"}
                </button>
                <button
                  type="submit"
                  disabled={processing || !textInput.trim()}
                  className="btn-primary inline-flex items-center gap-2 whitespace-nowrap"
                >
                  <PaperPlaneTilt size={14} weight="fill" /> Send
                </button>
                <button
                  type="button"
                  onClick={() => setTextMode(false)}
                  className="btn-secondary"
                  data-testid="sandbox-voice-mode-btn"
                >
                  <Microphone size={14} />
                </button>
              </form>
            </div>
          )}
        </div>
      </section>

      {/* Transcript */}
      <aside className="lg:col-span-4 flex flex-col h-[calc(100vh)] sticky top-0" data-testid="sandbox-transcript">
        <div className="px-6 py-5 border-b border-[#222] flex items-center justify-between gap-3">
          <p className="overline">// Transcript</p>          <div className="flex items-center gap-2">
            <select
              data-testid="transcript-translate-select"
              value={translateLang}
              onFocus={loadLanguageRegistry}
              onChange={(e) => {
                if (e.target.value) loadLanguageRegistry();
                setTranslateLang(e.target.value);
              }}
              className="bg-[#0a0a0a] border border-[#222] text-xs text-[#a0a0a0] py-1.5 px-2 hover:border-[#555] focus:border-[#00E5FF] focus:outline-none"
              title="Translate transcript"
            >
              <option value="">Original</option>
              {languageRegistry.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.is_fantasy ? "✦ " : ""}
                  {l.name}
                </option>
              ))}
              {!languageRegistry.length && <option disabled>Loading…</option>}
            </select>
            <Translate size={18} className={translateLang ? "text-[#00E5FF]" : "text-[#555]"} />
          </div>
        </div>
        <div className="px-6 py-3 border-b border-[#222]">
          <MoodDriftHUD messages={messages} />
        </div>

        {/* Documents tray — sticky at the top of the transcript so it's
            always visible. Header shows the count + an unread badge.
            Collapses on click so it never blocks long sessions. */}
        {canUseDocuments && generatedDocs.length > 0 && (
          <div className="border-b border-[#222]" data-testid="sandbox-doc-tray">
            <button
              type="button"
              onClick={() => setDocTrayOpen((v) => !v)}
              data-testid="sandbox-doc-tray-toggle"
              className="w-full px-6 py-2.5 flex items-center gap-2 hover:bg-[#0a0a0a] transition-colors"
            >
              <Files size={14} weight="bold" className="text-[#00E5FF]" />
              <p className="overline text-[#00E5FF]">// Documents</p>
              <span className="text-[#555] text-xs">({generatedDocs.length})</span>
              {unreadDocCount > 0 && (
                <span
                  data-testid="sandbox-doc-tray-unread"
                  className="ml-1 inline-flex items-center justify-center min-w-[18px] h-[18px] px-1.5 text-[10px] font-bold bg-[#FF3D71] text-white"
                >
                  {unreadDocCount}
                </span>
              )}
              <span className="ml-auto overline text-[#555]">{docTrayOpen ? "−" : "+"}</span>
            </button>
            {docTrayOpen && (
              <div className="px-6 pb-3 max-h-48 overflow-y-auto scroll-stealth" data-testid="sandbox-doc-list">
                <div className="space-y-2">
                  {generatedDocs.map((doc) => {
                    const isUnread = !readDocIds.has(doc.id);
                    return (
                      <div
                        key={doc.id}
                        data-testid={`sandbox-doc-row-${doc.id}`}
                        className={`border p-2.5 ${isUnread ? "border-[#00E5FF] bg-[#00E5FF08]" : "border-[#222] bg-[#0a0a0a]"}`}
                      >
                        <div className="flex items-start justify-between gap-2 mb-1.5">
                          <p className="text-xs text-white font-medium truncate flex-1" title={doc.title}>
                            {isUnread ? (
                              <span className="inline-block w-1.5 h-1.5 bg-[#00E5FF] mr-1.5 align-middle" />
                            ) : (
                              <CheckCircle size={11} weight="fill" className="inline text-[#555] mr-1.5" />
                            )}
                            {doc.title}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          {(doc.format === "markdown" || doc.format === "both") && (
                            <button
                              type="button"
                              onClick={() => downloadGeneratedDoc(doc.id, "md")}
                              data-testid={`sandbox-doc-dl-md-${doc.id}`}
                              className="text-[10px] tracking-wider uppercase px-2 py-1 border border-[#222] hover:border-[#00E5FF] inline-flex items-center gap-1"
                            >
                              <FileText size={11} weight="bold" /> .md
                            </button>
                          )}
                          {(doc.format === "pdf" || doc.format === "both") && (
                            <button
                              type="button"
                              onClick={() => downloadGeneratedDoc(doc.id, "pdf")}
                              data-testid={`sandbox-doc-dl-pdf-${doc.id}`}
                              className="text-[10px] tracking-wider uppercase px-2 py-1 border border-[#222] hover:border-[#FFCC00] inline-flex items-center gap-1"
                            >
                              <FilePdf size={11} weight="bold" /> .pdf
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        )}
        <div className="flex-1 overflow-y-auto scroll-stealth px-6 py-4 space-y-4">
          {messages.length === 0 && (
            <p className="overline text-[#555]">No transmissions yet. Push to talk to begin.</p>
          )}
          {messages.map((m) => {
            // TTRPG dice card — POST /sessions/{sid}/dice returns a message
            // with kind='dice' + dice_meta. Render as a distinctive inline
            // card so the roll pops visually next to normal chat bubbles.
            if (m.kind === "dice" && m.dice_meta) {
              return <DiceCardBubble key={m.id} msg={m} />;
            }
            // iMessage-style inline doc attachment — when generateDocument()
            // pushes a synthetic message with `_doc` set, draw a downloadable
            // card right inside the chat flow instead of a text bubble.
            if (m._doc) {
              const doc = m._doc;
              const hasMd = doc.format === "markdown" || doc.format === "both";
              const hasPdf = doc.format === "pdf" || doc.format === "both";
              return (
                <div
                  key={m.id}
                  data-testid={`msg-doc-${doc.id}`}
                  className="flex gap-3"
                >
                  <Avatar
                    src={persona.avatar_url}
                    label={persona.name}
                    size={28}
                    fallbackColor="#0a1a1a"
                  />
                  <div className="min-w-0 flex-1">
                    <p className="overline text-[#555] mb-1">
                      {persona.name.toUpperCase()} <span className="text-[#00E5FF]">// sent a file</span>
                    </p>
                    <div
                      className="border border-[#00E5FF] bg-[#00E5FF0a] p-3 max-w-md"
                      data-testid={`doc-card-${doc.id}`}
                    >
                      <div className="flex items-center gap-2 mb-2">
                        <Files size={16} weight="duotone" className="text-[#00E5FF] shrink-0" />
                        <p className="text-sm text-white font-medium truncate flex-1" title={doc.title}>
                          {doc.title}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {hasMd && (
                          <button
                            type="button"
                            onClick={() => downloadGeneratedDoc(doc.id, "md")}
                            data-testid={`doc-card-dl-md-${doc.id}`}
                            className="text-[10px] tracking-wider uppercase px-2.5 py-1.5 border border-[#222] hover:border-[#00E5FF] hover:text-[#00E5FF] inline-flex items-center gap-1"
                          >
                            <FileText size={11} weight="bold" /> Download .md
                          </button>
                        )}
                        {hasPdf && (
                          <button
                            type="button"
                            onClick={() => downloadGeneratedDoc(doc.id, "pdf")}
                            data-testid={`doc-card-dl-pdf-${doc.id}`}
                            className="text-[10px] tracking-wider uppercase px-2.5 py-1.5 border border-[#222] hover:border-[#FFCC00] hover:text-[#FFCC00] inline-flex items-center gap-1"
                          >
                            <FilePdf size={11} weight="bold" /> Download .pdf
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              );
            }

            const translatedRaw = translateLang ? translations[`${m.id}:${translateLang}`] : null;
            const isLoadingTr = translateLang && translating[m.id] && !translatedRaw;
            // Extract actions on the fly so we work for legacy rows + streaming deltas.
            // Prefer stored actions for assistant rows when present; fall back to inline parse.
            const parsed = extractActions(m.text || "");
            const spoken = parsed.spoken;
            const actions = m.role === "assistant"
              ? (Array.isArray(m.actions) && m.actions.length ? m.actions : parsed.actions)
              : [];
            const parsedTr = translatedRaw ? extractActions(translatedRaw) : null;
            return (
              <div key={m.id} data-testid={`msg-${m.role}`} className="flex gap-3">
                <Avatar
                  src={m.role === "user" ? user?.avatar_url : persona.avatar_url}
                  label={m.role === "user" ? "Operator" : persona.name}
                  size={28}
                  fallbackColor={m.role === "user" ? "#1a0a0a" : "#0a1a1a"}
                />
                <div className="min-w-0 flex-1">
                  <p className="overline text-[#555] mb-1">
                    {m.role === "user" ? "OPERATOR" : persona.name.toUpperCase()}
                  </p>
                  <p
                    className={`text-sm leading-relaxed ${
                      m.role === "user" ? "text-[#FF3B30]" : "text-[#00E5FF]"
                    } ${translateLang ? "opacity-60" : ""}`}
                  >
                    {spoken || (m._streaming ? <span className="text-[#555] overline">// transmitting…</span> : "")}
                  </p>
                  {!translateLang && actions.length > 0 && (
                    <StageDirection actions={actions} />
                  )}
                  {translateLang && (
                    <>
                      <p
                        data-testid={`msg-${m.role}-translated`}
                        className="text-sm leading-relaxed mt-1.5 text-[#f0f0f0] border-l-2 border-[#00E5FF] pl-3"
                      >
                        {isLoadingTr ? (
                          <span className="overline text-[#555]">// translating…</span>
                        ) : (
                          parsedTr?.spoken || ""
                        )}
                      </p>
                      {parsedTr?.actions?.length > 0 && (
                        <StageDirection actions={parsedTr.actions} />
                      )}
                    </>
                  )}
                  {m.role === "assistant" && m.id && (
                    <div className="flex items-center gap-3 mt-1">
                      <button
                        onClick={() => {
                          // Inline audio path (legacy + audio-turn replies still have b64).
                          // Streaming-TTS messages have empty b64 — for those, re-hit
                          // /voice/stream to re-synthesize on demand.
                          if (m.audio_b64) {
                            playWithMixer(m.audio_b64);
                            return;
                          }
                          stopActiveStream();
                          const ctx = getAudioContext?.();
                          const handle = streamMp3(
                            `${API}/sessions/${sessionId}/voice/stream`,
                            {
                              method: "POST",
                              headers: { "Content-Type": "application/json" },
                              credentials: "include",
                              body: JSON.stringify({ message_id: m.id }),
                            },
                            {
                              audioContext: ctx,
                              mixer: personaMixer,
                              onStart: () => setAiStreaming(true),
                              onEnd: () => {
                                setAiStreaming(false);
                                if (activeStreamRef.current === handle) activeStreamRef.current = null;
                              },
                              onError: () => {
                                setAiStreaming(false);
                                toast.error("Could not replay audio");
                              },
                            },
                          );
                          activeStreamRef.current = handle;
                        }}
                        data-testid={`replay-${m.id}`}
                        className="overline text-[#555] hover:text-white"
                      >
                        ↻ Replay
                      </button>
                      <button
                        onClick={async () => {
                          if (!reelsLoaded) {
                            try {
                              const { data } = await api.get("/reels");
                              setReels(data);
                              setReelsLoaded(true);
                            } catch (e) {
                              if (e?.response?.status === 402) {
                                toast.error("Reels are a Pro / Studio feature");
                                return;
                              }
                              toast.error("Could not load reels");
                              return;
                            }
                          }
                          setShowReelModal({ messageId: m.id });
                        }}
                        data-testid={`save-to-reel-${m.id}`}
                        className="overline text-[#FFCC00] hover:text-white"
                      >
                        ★ Save to Reel
                      </button>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
          <div ref={transcriptEndRef} />
        </div>
      </aside>

      {showSceneModal && (
        <div className="fixed inset-0 bg-black/85 z-50 flex items-center justify-center px-4" onClick={() => setShowSceneModal(false)} data-testid="scene-modal">
          <div onClick={(e) => e.stopPropagation()} className="cockpit-card p-8 max-w-2xl w-full">
            <p className="overline text-[#00E5FF] mb-3">// Scene / setting</p>
            <h3 className="font-display text-2xl tracking-tight mb-4">Set the stage</h3>
            <p className="text-[#a0a0a0] text-sm mb-4">
              Describe the physical setting, time of day, atmosphere, who else is present. The character will treat this as their reality.
            </p>
            <textarea
              data-testid="scene-modal-input"
              className="cockpit-input"
              rows={6}
              value={sceneDraft}
              onChange={(e) => setSceneDraft(e.target.value)}
              placeholder="A dimly-lit interrogation room in 1947 LA. Rain hammers the single window. A bare bulb swings overhead. The user sits in a wooden chair across a steel table..."
              autoFocus
            />
            <div className="flex items-center justify-end gap-2 mt-6">
              <button data-testid="scene-modal-cancel-btn" onClick={() => setShowSceneModal(false)} className="btn-secondary">Cancel</button>
              <button
                data-testid="scene-modal-save-btn"
                onClick={async () => {
                  setSavingScene(true);
                  try {
                    const { data } = await api.put(`/sessions/${sessionId}/scene`, { scene: sceneDraft });
                    setSession(data);
                    toast.success("Scene updated");
                    setShowSceneModal(false);
                  } catch (e) {
                    toast.error(e?.response?.data?.detail || "Could not save scene");
                  } finally {
                    setSavingScene(false);
                  }
                }}
                disabled={savingScene}
                className="btn-primary"
              >
                {savingScene ? "Saving…" : "Save scene"}
              </button>
            </div>
          </div>
        </div>
      )}
      {/* Document generator modal — only reachable when persona has docs capability. */}
      {showDocModal && (
        <div
          className="fixed inset-0 bg-black/85 z-50 flex items-center justify-center px-4"
          onClick={() => !generatingDoc && setShowDocModal(false)}
          data-testid="doc-gen-modal"
        >
          <div onClick={(e) => e.stopPropagation()} className="cockpit-card p-8 max-w-2xl w-full">
            <p className="overline text-[#00E5FF] mb-3">// Ask {session?.persona_snapshot?.name || "the character"} for a document</p>
            <h3 className="font-display text-2xl tracking-tight mb-4">What should they write?</h3>
            <label className="block mb-3">
              <span className="text-[11px] text-[#a0a0a0] tracking-wider uppercase">Instruction</span>
              <textarea
                data-testid="doc-gen-instruction-input"
                value={docInstruction}
                onChange={(e) => setDocInstruction(e.target.value)}
                rows={4}
                className="cockpit-input mt-2"
                placeholder="Make me a defined list of my goals and upcoming schedule — group by week and add a one-sentence reason for each."
                autoFocus
              />
            </label>
            <label className="block mb-3">
              <span className="text-[11px] text-[#a0a0a0] tracking-wider uppercase">Title (optional)</span>
              <input
                data-testid="doc-gen-title-input"
                value={docTitle}
                onChange={(e) => setDocTitle(e.target.value)}
                className="cockpit-input mt-2"
                placeholder="My Q2 Study Plan"
              />
            </label>
            <div className="mb-5">
              <span className="text-[11px] text-[#a0a0a0] tracking-wider uppercase block mb-2">Format</span>
              <div className="flex gap-2 flex-wrap">
                {[
                  { v: "markdown", label: "Markdown (.md)" },
                  { v: "pdf", label: "PDF" },
                  { v: "both", label: "Both" },
                ].map((opt) => (
                  <button
                    key={opt.v}
                    type="button"
                    onClick={() => setDocFormat(opt.v)}
                    data-testid={`doc-gen-fmt-${opt.v}`}
                    className={`px-3 py-2 text-[11px] tracking-wider uppercase border ${
                      docFormat === opt.v ? "border-[#00E5FF] bg-[#00E5FF0d] text-white" : "border-[#222] text-[#a0a0a0] hover:border-[#444]"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                data-testid="doc-gen-cancel-btn"
                onClick={() => setShowDocModal(false)}
                disabled={generatingDoc}
                className="btn-secondary"
              >
                Cancel
              </button>
              <button
                data-testid="doc-gen-submit-btn"
                onClick={generateDocument}
                disabled={generatingDoc || !docInstruction.trim()}
                className="btn-primary inline-flex items-center gap-2"
              >
                {generatingDoc ? "Drafting…" : "Generate"} <Files size={14} weight="fill" />
              </button>
            </div>
            {attachments.length > 0 && (
              <p className="text-[10px] text-[#666] mt-4 tracking-wider uppercase">
                Character will use the {attachments.length} attached file{attachments.length === 1 ? "" : "s"} as context.
              </p>
            )}
          </div>
        </div>
      )}

      {showReelModal && (
        <div className="fixed inset-0 bg-black/85 z-50 flex items-center justify-center px-4" onClick={() => setShowReelModal(null)} data-testid="reel-picker-modal">
          <div onClick={(e) => e.stopPropagation()} className="cockpit-card p-8 max-w-md w-full">
            <p className="overline text-[#FFCC00] mb-3">// Save to reel</p>
            <h3 className="font-display text-2xl tracking-tight mb-4">Pick a reel</h3>
            {reels.length === 0 ? (
              <p className="text-[#a0a0a0] text-sm mb-4">You don&apos;t have any reels yet. Name one below to start.</p>
            ) : (
              <div className="flex flex-col gap-1 max-h-60 overflow-y-auto scroll-stealth mb-4">
                {reels.map((r) => (
                  <button
                    key={r.id}
                    data-testid={`reel-pick-${r.id}`}
                    onClick={async () => {
                      try {
                        await api.post(`/reels/${r.id}/messages`, { message_id: showReelModal.messageId });
                        toast.success(`Saved to "${r.title}"`);
                        setShowReelModal(null);
                        const { data } = await api.get("/reels");
                        setReels(data);
                      } catch (e) { toast.error(e?.response?.data?.detail || "Failed"); }
                    }}
                    className="border border-[#222] hover:border-[#FFCC00] p-3 text-left transition-colors"
                  >
                    <p className="font-display text-lg">{r.title}</p>
                    <p className="overline text-[#555]">{r.message_ids.length} clip{r.message_ids.length === 1 ? "" : "s"}</p>
                  </button>
                ))}
              </div>
            )}
            <div className="border-t border-[#222] pt-4">
              <p className="overline text-[#555] mb-2">Or create a new reel</p>
              <div className="flex gap-1">
                <input data-testid="reel-new-title-input" className="cockpit-input" placeholder="Reel title…" value={reelNewTitle} onChange={(e) => setReelNewTitle(e.target.value)} />
                <button
                  data-testid="reel-new-create-btn"
                  disabled={!reelNewTitle.trim()}
                  onClick={async () => {
                    try {
                      const { data: created } = await api.post("/reels", { title: reelNewTitle.trim() });
                      await api.post(`/reels/${created.id}/messages`, { message_id: showReelModal.messageId });
                      toast.success(`Created & saved to "${created.title}"`);
                      setReelNewTitle("");
                      setShowReelModal(null);
                      const { data } = await api.get("/reels");
                      setReels(data);
                    } catch (e) { toast.error(e?.response?.data?.detail || "Failed"); }
                  }}
                  className="btn-primary"
                >Create</button>
              </div>
            </div>
            <button onClick={() => setShowReelModal(null)} className="overline text-[#555] hover:text-white mt-4 inline-block">Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

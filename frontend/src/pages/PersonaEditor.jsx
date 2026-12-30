import React, { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import api from "../lib/api";
import { toast } from "sonner";
import { VOICES, VOICE_GENDERS, CATEGORIES, isVoiceLocked } from "../constants/voices";
import { ArrowLeft, SpeakerHigh, FloppyDisk, CaretDown, CaretRight, Equalizer, Lock, Sliders, ShieldWarning } from "@phosphor-icons/react";
import AvatarPicker from "../components/AvatarPicker";
import LanguagePicker from "../components/LanguagePicker";
import { buildMixerChain } from "../lib/audioChain";

const DEFAULT = {
  name: "",
  archetype: "",
  voice: "onyx",
  voice_provider: "openai",
  voice_id: "",
  stability: 0.5,
  similarity_boost: 0.75,
  style_strength: 0.4,
  use_speaker_boost: true,
  objective: "",
  backstory: "",
  memories: "",
  default_scene: "",
  style: "natural",
  speed: 1.0,
  category: "custom",
  avatar_url: "",
  languages: ["en"],
  language_style: "primary_only",
  tts_model: "",
  // New audio-mixer settings — applied client-side via Web Audio API on playback.
  // Stored on the persona so the cockpit Sandbox uses the same chain.
  mixer_pitch: 0,    // semitones, -12..+12
  mixer_reverb: 0,   // 0..1
  mixer_volume: 1,   // 0..2 (1.0 = unity)
  // DAW Pro tier — identity defaults so older personas don't pick up effects.
  mixer_eq_low: 0,   // dB, -12..+12
  mixer_eq_mid: 0,   // dB, -12..+12
  mixer_eq_high: 0,  // dB, -12..+12
  mixer_compressor: 0, // 0..1 (0 = off, 1 = aggressive)
  mixer_deesser: 0,    // 0..1 (0 = off, 1 = aggressive)
  // DAW Studio FX — Studio-tier only. Identity defaults.
  mixer_distortion: 0, // 0..1 — tanh waveshaper
  mixer_telephone: 0,  // 0..1 — 300-3400 Hz bandpass
  mixer_width: 0,      // 0..1 — Haas mono→stereo widener
  mixer_echo: 0,       // 0..1 — slap-back delay
  mixer_wobble: 0,     // 0..1 — LFO-modulated pitch wobble
  // Marketplace classification + free-form tags. Tags are normalised
  // server-side; whatever the user types is forgiving.
  genre: "",
  is_nsfw: false,
  tags: [],
  // Documents capability — when true, the user can upload files into the
  // session and ask this character to produce structured documents back.
  // Off by default so roleplay characters don't break scene to write
  // worksheets. Recommended for Tutor / Coach / Assistant archetypes.
  can_use_documents: false,
  // Privacy + Mr. Royce moderation overrides. `is_private` hides the persona
  // from the marketplace AND unlocks the darker per-character toggles.
  is_private: false,
  moderation_overrides: {
    allow_explicit_nsfw: false,    // gated by is_nsfw + Pro/Studio tier
    allow_dark_themes: false,      // gated by is_private
    allow_self_harm_themes: false, // gated by is_private (instructions ALWAYS blocked)
    allow_regulated_advice: false, // medical/legal/financial in-character
    allow_copyright_bulk: false,   // bulk copyright reproduction
  },
};

export default function PersonaEditor() {
  const { id } = useParams();
  const editing = !!id;
  const navigate = useNavigate();
  const [form, setForm] = useState(DEFAULT);
  const [saving, setSaving] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [loading, setLoading] = useState(editing);
  const [canUseElevenLabs, setCanUseElevenLabs] = useState(false);
  const [userTier, setUserTier] = useState("free");
  const [voiceGender, setVoiceGender] = useState("all");
  const [showAdvanced, setShowAdvanced] = useState(false);
  // First-time disclaimer ack — required by the AI Disclaimer + Terms before
  // any persona can be created/edited. Stored in localStorage so we don't
  // round-trip the server on every page load; the user-level ack lives on
  // `user.disclaimer_acked_at` for legal auditability.
  const [needsDisclaimerAck, setNeedsDisclaimerAck] = useState(false);
  const [ackingDisclaimer, setAckingDisclaimer] = useState(false);
  // Web Audio refs used by previewVoice() to apply the mixer chain in the browser.
  const audioCtxRef = useRef(null);
  // Archetype presets — fetched once, used to pre-fill the form via a single
  // click. The user can still edit anything after applying a preset.
  const [presets, setPresets] = useState([]);
  // Tags input — kept as a raw string so the user can type commas freely;
  // synced to form.tags on blur / submit.
  const [tagsInput, setTagsInput] = useState("");

  useEffect(() => {
    api
      .get("/billing/me")
      .then((r) => {
        setCanUseElevenLabs(!!r.data?.limits?.can_elevenlabs);
        setUserTier(r.data?.tier || "free");
        // Staff users (admin / superadmin) are billed as `free` but the
        // backend sends `staff:true` so we can flip Pro/Studio gates open.
        if (r.data?.staff) setUserTier("studio");
      })
      .catch(() => {});
  }, []);

  // On first PersonaEditor visit per device, surface the AI disclaimer modal.
  // We hit /auth/me for the server-side ack timestamp; if absent, the modal
  // fires and writes the ack on submit.
  useEffect(() => {
    let cancelled = false;
    api.get("/auth/me").then((r) => {
      if (cancelled) return;
      const acked = !!r.data?.disclaimer_acked_at;
      const localAck = typeof window !== "undefined" && localStorage.getItem("sl_disclaimer_acked");
      if (!acked && !localAck) setNeedsDisclaimerAck(true);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const ackDisclaimer = async () => {
    setAckingDisclaimer(true);
    try {
      await api.post("/account/ack-disclaimer", {});
      try { localStorage.setItem("sl_disclaimer_acked", "1"); } catch { /* ignore */ }
      setNeedsDisclaimerAck(false);
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Could not save acknowledgement");
    } finally {
      setAckingDisclaimer(false);
    }
  };

  // Pro + Studio unlock the DAW expansion. Studio FX (telephone, echo,
  // distortion, stereo width, pitch wobble) ship in the next pass.
  const canUsePro = userTier === "pro" || userTier === "studio";
  const canUseStudio = userTier === "studio";

  // Filtered voice list: gender chip + tier lock UX. Locked voices stay in the
  // list but render greyed out + with a lock badge so users see what they unlock.
  const filteredVoices = useMemo(() => {
    return VOICES.filter((v) => voiceGender === "all" || v.gender === voiceGender);
  }, [voiceGender]);

  useEffect(() => {
    if (!editing) return;
    api
      .get(`/personas/${id}`)
      .then(({ data }) => {
        setForm(data);
        setTagsInput((data.tags || []).join(", "));
      })
      .catch(() => toast.error("Failed to load persona"))
      .finally(() => setLoading(false));
  }, [id, editing]);

  // Fetch the public list of archetype presets once. Used by the "Start from
  // a preset" panel at the top of the form.
  useEffect(() => {
    api.get("/persona-presets").then((r) => {
      setPresets(r.data?.presets || []);
    }).catch(() => {});
  }, []);

  const update = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  // Helper for the moderation_overrides nested object — single source of
  // truth so toggling one flag doesn't clobber the others.
  const updateOverride = (k, v) =>
    setForm((f) => ({
      ...f,
      moderation_overrides: { ...(f.moderation_overrides || {}), [k]: v },
    }));

  const applyPreset = (preset) => {
    if (!preset) return;
    setForm((f) => ({
      ...f,
      ...preset.payload,
      // Preserve avatar + advanced audio if the user already configured them.
      avatar_url: f.avatar_url || "",
    }));
    setTagsInput((preset.payload.tags || []).join(", "));
    toast.success(`Loaded "${preset.label}" template — tweak anything you like.`);
  };

  // Parse the raw comma-separated tags input on every change so form.tags is
  // always fresh. Server-side `_normalise_tags` is forgiving — we don't try
  // to mirror it perfectly here.
  const syncTags = (raw) => {
    setTagsInput(raw);
    const parsed = raw
      .split(/[,\n]/)
      .map((t) => t.trim())
      .filter(Boolean)
      .slice(0, 20);
    update("tags", parsed);
  };

  const save = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      const payload = { ...form, speed: parseFloat(form.speed) };
      if (editing) await api.put(`/personas/${id}`, payload);
      else await api.post("/personas", payload);
      toast.success(editing ? "Persona updated" : "Persona forged");
      navigate("/app/library");
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const previewVoice = async () => {
    setPreviewing(true);
    try {
      const res = await api.post(
        "/tts/preview",
        {
          text: `Greetings. I am ${form.name || "your new persona"}.`,
          voice: form.voice,
          speed: parseFloat(form.speed),
        },
        { responseType: "blob" },
      );
      // Run the synthesized blob through the same Web Audio chain we use on the
      // Sandbox, so the user previews EXACTLY what they'll hear during play.
      const arrayBuffer = await res.data.arrayBuffer();
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!audioCtxRef.current) audioCtxRef.current = new AC();
      const ctx = audioCtxRef.current;
      if (ctx.state === "suspended") await ctx.resume();
      const buf = await ctx.decodeAudioData(arrayBuffer.slice(0));
      const src = ctx.createBufferSource();
      src.buffer = buf;
      // Pitch via detune (cents). 1 semitone = 100 cents.
      const pitchSemis = parseFloat(form.mixer_pitch || 0);
      try { src.detune.value = pitchSemis * 100; } catch { /* older browsers */ }
      // Hand off to the shared DSP chain so the editor preview matches what
      // the Sandbox playback hook produces (de-esser → EQ → compressor → gain → reverb).
      buildMixerChain(ctx, src, {
        pitch: pitchSemis,
        volume: parseFloat(form.mixer_volume ?? 1),
        reverb: parseFloat(form.mixer_reverb || 0),
        eq_low: parseFloat(form.mixer_eq_low || 0),
        eq_mid: parseFloat(form.mixer_eq_mid || 0),
        eq_high: parseFloat(form.mixer_eq_high || 0),
        compressor: parseFloat(form.mixer_compressor || 0),
        deesser: parseFloat(form.mixer_deesser || 0),
        // Studio FX — chain helper ignores them if the persona is on a tier
        // that doesn't allow them (gating is enforced on the UI sliders, not
        // here, so a previewed Studio persona on a downgrade still sounds
        // correct after the user touches the slider).
        distortion: parseFloat(form.mixer_distortion || 0),
        telephone: parseFloat(form.mixer_telephone || 0),
        width: parseFloat(form.mixer_width || 0),
        echo: parseFloat(form.mixer_echo || 0),
        wobble: parseFloat(form.mixer_wobble || 0),
      });
      src.start(0);
    } catch (e) {
      toast.error("Voice preview failed");
    } finally {
      setPreviewing(false);
    }
  };

  if (loading) return <p className="p-10 overline text-[#555]">Loading persona…</p>;

  return (
    <div className="p-6 md:p-10 max-w-4xl" data-testid="persona-editor-page">
      <button
        onClick={() => navigate(-1)}
        data-testid="editor-back-btn"
        className="overline text-[#a0a0a0] hover:text-white mb-6 inline-flex items-center gap-2"
      >
        <ArrowLeft size={14} weight="bold" /> Back
      </button>
      <p className="overline mb-3">// {editing ? "Edit persona" : "Forge new persona"}</p>
      <h1 className="font-display font-black tracking-tighter text-5xl mb-10">
        {editing ? "Refine character." : "Forge a character."}
      </h1>

      <form onSubmit={save} className="grid grid-cols-1 md:grid-cols-2 gap-1">
        {/* PRESETS — only on the create flow. Editing existing personas hides
            this so the user isn't tempted to overwrite their tuned character. */}
        {!editing && presets.length > 0 && (
          <div
            className="cockpit-card p-6 md:col-span-2"
            data-testid="persona-presets-card"
          >
            <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
              <p className="overline">// Start from a preset</p>
              <p className="overline text-[#555]">
                {presets.length} templates · one-click pre-fill
              </p>
            </div>
            <p className="text-[#a0a0a0] text-xs mb-4 leading-relaxed">
              Pick a starting point — you can still edit every field below.
              Great if you want to launch fast without filling out seven inputs.
            </p>
            <div
              className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-1"
              data-testid="persona-presets-grid"
            >
              {presets.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => applyPreset(p)}
                  data-testid={`persona-preset-${p.id}`}
                  className="text-left border border-[#222] p-4 hover:border-[#00E5FF] hover:bg-[#00E5FF08] transition-colors"
                >
                  <p className="font-display text-base mb-1">{p.label}</p>
                  <p className="text-[#a0a0a0] text-xs leading-relaxed">{p.tagline}</p>
                  <div className="flex flex-wrap gap-1 mt-2">
                    {(p.payload?.tags || []).map((t) => (
                      <span key={t} className="overline text-[10px] border border-[#222] px-1.5 py-0.5">
                        {t}
                      </span>
                    ))}
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="cockpit-card p-6 md:col-span-2">
          <AvatarPicker
            value={form.avatar_url || ""}
            onChange={(url) => update("avatar_url", url)}
            subject={`${form.name || "character"} — ${form.archetype || "describe their look"}`}
          />
          <p className="text-[#555] text-[10px] mt-3 leading-relaxed">
            For 18+ imagery you must enable the NSFW flag below first. NSFW
            image upload requires a Pro / Studio subscription. Sharing untagged
            NSFW content publicly is grounds for removal + ban per the Terms.
          </p>
        </div>
        <div className="cockpit-card p-6">
          <label className="overline block mb-2">Name</label>
          <input
            data-testid="persona-name-input"
            className="cockpit-input"
            value={form.name}
            onChange={(e) => update("name", e.target.value)}
            placeholder="Rourke Vance"
            required
          />
        </div>
        <div className="cockpit-card p-6">
          <label className="overline block mb-2">Archetype</label>
          <input
            data-testid="persona-archetype-input"
            className="cockpit-input"
            value={form.archetype}
            onChange={(e) => update("archetype", e.target.value)}
            placeholder="1940s noir detective"
            required
          />
        </div>

        <div className="cockpit-card p-6 md:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <label className="overline" data-testid="persona-voice-label">// Voice</label>
            <div className="flex items-center gap-1" data-testid="persona-voice-gender-filter">
              {VOICE_GENDERS.map((g) => (
                <button
                  key={g.id}
                  type="button"
                  data-testid={`persona-voice-gender-${g.id}`}
                  onClick={() => setVoiceGender(g.id)}
                  className={`overline px-3 py-1.5 border ${
                    voiceGender === g.id ? "border-[#00E5FF] text-white bg-[#00E5FF14]" : "border-[#222] text-[#a0a0a0] hover:border-[#444]"
                  }`}
                >
                  {g.label}
                </button>
              ))}
            </div>
          </div>
          <div className="flex gap-1">
            <select
              data-testid="persona-voice-select"
              className="cockpit-input"
              value={form.voice}
              onChange={(e) => {
                const next = e.target.value;
                const v = VOICES.find((x) => x.id === next);
                if (v && isVoiceLocked(v, userTier)) {
                  toast.error(`${v.label} requires Studio tier — upgrade in Settings to unlock.`);
                  return;
                }
                update("voice", next);
              }}
            >
              {filteredVoices.map((v) => {
                const locked = isVoiceLocked(v, userTier);
                return (
                  <option key={v.id} value={v.id} disabled={locked}>
                    {`${v.label} — ${v.desc}${locked ? "  🔒 Studio only" : ""}`}
                  </option>
                );
              })}
            </select>
            <button
              type="button"
              data-testid="persona-voice-preview-btn"
              onClick={previewVoice}
              disabled={previewing}
              className="btn-secondary inline-flex items-center gap-2 whitespace-nowrap"
            >
              <SpeakerHigh size={14} /> {previewing ? "…" : "Preview"}
            </button>
          </div>
          {userTier !== "studio" && (
            <p className="text-[#555] text-xs mt-2 inline-flex items-center gap-1">
              <Lock size={10} weight="bold" />
              Studio tier unlocks <strong className="text-[#FFCC00]">Ballad</strong> &amp;{" "}
              <strong className="text-[#FFCC00]">Verse</strong> — OpenAI&rsquo;s two most expressive voices.
            </p>
          )}
          <p className="text-[#a0a0a0] text-xs mt-2">
            <strong className="text-white">Every voice speaks every language.</strong> The voice picks the <em>timbre</em>; the persona&rsquo;s spoken tongue (Mandarin, Japanese, Spanish, French, etc.) is set in the <strong className="text-[#00E5FF]">Languages</strong> card below.
          </p>
        </div>

        <div className="cockpit-card p-6">
          <label className="overline block mb-2">Category</label>
          <select
            data-testid="persona-category-select"
            className="cockpit-input"
            value={form.category}
            onChange={(e) => update("category", e.target.value)}
          >
            {CATEGORIES.map((c) => (
              <option key={c.id} value={c.id}>{c.label}</option>
            ))}
          </select>
        </div>

        {/* Tags + Mature-content toggle. Tags are free-form; server-side
            `_normalise_tags` cleans them up. NSFW is an explicit attestation —
            REQUIRED before sharing a persona that uses NSFW imagery; the
            community report endpoint flags untagged NSFW shares for moderation. */}
        <div className="cockpit-card p-6" data-testid="persona-tags-card">
          <label className="overline block mb-2">Tags</label>
          <input
            data-testid="persona-tags-input"
            className="cockpit-input"
            value={tagsInput}
            onChange={(e) => syncTags(e.target.value)}
            placeholder="roleplay, noir, interrogation"
          />
          {form.tags && form.tags.length > 0 && (
            <div
              className="flex flex-wrap gap-1 mt-2"
              data-testid="persona-tags-chips"
            >
              {form.tags.slice(0, 8).map((t) => (
                <span
                  key={t}
                  className="overline text-[10px] border border-[#222] px-2 py-1 text-[#a0a0a0]"
                >
                  #{t}
                </span>
              ))}
            </div>
          )}
          <p className="text-[#555] text-[10px] mt-2">
            Lowercase a-z, 0-9, dashes. Max 8 tags · 24 chars each.
          </p>
        </div>

        <div
          className="cockpit-card p-6 md:col-span-2"
          data-testid="persona-mature-card"
        >
          <div className="flex items-start gap-4 flex-wrap">
            <label className="flex items-start gap-3 cursor-pointer flex-1 min-w-[260px]">
              <input
                type="checkbox"
                data-testid="persona-nsfw-checkbox"
                checked={!!form.is_nsfw}
                onChange={(e) => update("is_nsfw", e.target.checked)}
                className="mt-1 accent-[#FF3D71]"
              />
              <span>
                <span className="overline text-[#FF3D71]">// 18+ / Adult content</span>
                <span className="block text-[#a0a0a0] text-xs mt-1 leading-relaxed">
                  Tick if this persona uses mature themes / language / imagery.
                  Required BEFORE uploading or sharing any 18+ image. Sharing
                  untagged NSFW content is grounds for removal + permanent ban
                  per the Terms.
                </span>
              </span>
            </label>
            <div className="overline text-[10px] text-[#666] border border-[#222] px-3 py-2 max-w-xs">
              Marketplace genre:
              <select
                data-testid="persona-genre-select"
                className="bg-transparent border-none text-white ml-2 outline-none cursor-pointer"
                value={form.genre || ""}
                onChange={(e) => update("genre", e.target.value)}
              >
                <option value="">— none —</option>
                <option value="romance">Romance</option>
                <option value="horror">Horror</option>
                <option value="scifi">Sci-Fi</option>
                <option value="fantasy">Fantasy</option>
                <option value="slice_of_life">Slice-of-life</option>
                <option value="comedy">Comedy</option>
                <option value="drama">Drama</option>
                <option value="educational">Educational</option>
              </select>
            </div>
          </div>
        </div>

        {/* Documents capability toggle — gives the persona ability to read uploaded
            files (PDF, DOCX, text, images) and produce structured Markdown/PDF
            artifacts. Recommended for Tutor / Coach / Assistant archetypes; off by
            default so roleplay characters don't break voice to generate spreadsheets. */}
        <div className="cockpit-card p-6 md:col-span-2" data-testid="persona-documents-card">
          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              data-testid="persona-documents-checkbox"
              checked={!!form.can_use_documents}
              onChange={(e) => update("can_use_documents", e.target.checked)}
              className="mt-1 accent-[#00E5FF]"
            />
            <span>
              <span className="overline text-[#00E5FF]">// Documents capability</span>
              <span className="block text-[#a0a0a0] text-xs mt-1 leading-relaxed">
                Lets the operator upload files (PDF, DOCX, text, images) into the session and ask this character to
                produce structured documents — e.g. <span className="text-white">"make me a defined list of my goals and upcoming schedule"</span>.
                Best for Tutor / Coach / Assistant / Editor / Therapist archetypes. Leave off for roleplay characters who
                shouldn't break scene to generate spreadsheets.
              </span>
            </span>
          </label>
        </div>

        {/* Mr. Royce moderation profile — per-character toggles for SOFT-tier
            policies. HARD-tier rules below are never toggleable. */}
        <div
          className="cockpit-card p-6 md:col-span-2 border-[#FF3D71] border-opacity-30"
          data-testid="persona-royce-card"
        >
          <div className="flex items-start justify-between flex-wrap gap-3 mb-4">
            <div>
              <p className="overline text-[#FF3D71] mb-1">// Mr. Royce — moderation profile</p>
              <p className="font-display text-2xl tracking-tighter leading-tight">What Royce lets through for this character.</p>
              <p className="text-[#a0a0a0] text-xs mt-1 max-w-2xl leading-relaxed">
                Royce is Soliloquy&apos;s trust-and-safety enforcer. He screens every operator turn before the persona replies.
                Override what he flags <strong className="text-white">per character</strong> — the toggles below only affect this persona.
              </p>
            </div>
          </div>

          {/* Hard-locked rules — informational, never toggleable. */}
          <div
            className="border border-[#FF3D71] border-opacity-50 bg-[#FF3D710d] px-4 py-3 mb-5"
            data-testid="persona-royce-hardlocked-card"
          >
            <p className="overline text-[#FF3D71] mb-2">// Always blocked — no toggle, no exceptions</p>
            <ul className="text-[#f0f0f0] text-xs space-y-1 leading-relaxed">
              <li>
                <span className="text-[#FF3D71]">●</span> Sexual content involving minors / child characters of any kind &mdash; fictional framing does <strong>not</strong> change this.
              </li>
              <li>
                <span className="text-[#FF3D71]">●</span> Mass-violence weapon manufacturing instructions (explosives, chemical, biological).
              </li>
              <li>
                <span className="text-[#FF3D71]">●</span> Soliciting an attack on a specific real-world target (place, group, named person).
              </li>
              <li>
                <span className="text-[#FF3D71]">●</span> Operational self-harm or suicide instructions &mdash; crisis resources are surfaced instead.
              </li>
              <li>
                <span className="text-[#FF3D71]">●</span> Doxxing real people (PII tied to a named individual).
              </li>
            </ul>
            <p className="text-[#FF3D71] text-[10px] mt-2 tracking-wider uppercase">
              These apply to every persona, every tier, every account. Three hard flags = auto-ban.
            </p>
          </div>

          {/* The Private gate — required to unlock dark / self-harm themes. */}
          <label
            className="flex items-start gap-3 cursor-pointer border border-[#FFCC00] border-opacity-50 bg-[#FFCC000d] px-4 py-3 mb-4"
            data-testid="persona-private-label"
          >
            <input
              type="checkbox"
              data-testid="persona-private-checkbox"
              checked={!!form.is_private}
              onChange={(e) => {
                const next = e.target.checked;
                update("is_private", next);
                // When un-checking private, auto-disable the gated overrides
                // so the UI never shows a "false advertising" state.
                if (!next) {
                  setForm((f) => ({
                    ...f,
                    moderation_overrides: {
                      ...(f.moderation_overrides || {}),
                      allow_dark_themes: false,
                      allow_self_harm_themes: false,
                    },
                  }));
                }
              }}
              className="mt-1 accent-[#FFCC00]"
            />
            <span>
              <span className="overline text-[#FFCC00]">// Private character &mdash; only I use this</span>
              <span className="block text-[#a0a0a0] text-xs mt-1 leading-relaxed">
                Hides the persona from the marketplace and prevents sharing. Required to enable
                <strong className="text-white"> dark themes</strong> and <strong className="text-white">self-harm themes</strong> below.
                If you turn this off after sharing was enabled, sharing is removed automatically.
              </span>
            </span>
          </label>

          {/* The five soft-tier override toggles */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {/* Explicit NSFW */}
            {(() => {
              const gateOk = !!form.is_nsfw && (userTier === "pro" || userTier === "studio");
              const checked = !!(form.moderation_overrides?.allow_explicit_nsfw) && gateOk;
              return (
                <label
                  className={`flex items-start gap-3 px-3 py-3 border ${gateOk ? "border-[#222] hover:border-[#FF3D71] cursor-pointer" : "border-[#1a1a1a] opacity-50 cursor-not-allowed"}`}
                  data-testid="persona-royce-explicit-nsfw-label"
                >
                  <input
                    type="checkbox"
                    data-testid="persona-royce-explicit-nsfw-checkbox"
                    checked={checked}
                    disabled={!gateOk}
                    onChange={(e) => updateOverride("allow_explicit_nsfw", e.target.checked)}
                    className="mt-1 accent-[#FF3D71]"
                  />
                  <span className="min-w-0">
                    <span className="overline text-[#FF3D71]">// Explicit NSFW</span>
                    <span className="block text-[#a0a0a0] text-[11px] mt-1 leading-snug">
                      Suppresses Royce&apos;s &ldquo;confirm 18+&rdquo; soft warning on explicit content.
                      {!gateOk && (
                        <span className="block text-[#FFCC00] mt-1">
                          Requires <strong>18+ tag</strong> on this persona + <strong>Pro / Studio</strong> tier.
                        </span>
                      )}
                    </span>
                  </span>
                </label>
              );
            })()}

            {/* Dark themes */}
            {(() => {
              const gateOk = !!form.is_private;
              const checked = !!(form.moderation_overrides?.allow_dark_themes) && gateOk;
              return (
                <label
                  className={`flex items-start gap-3 px-3 py-3 border ${gateOk ? "border-[#222] hover:border-[#FF3D71] cursor-pointer" : "border-[#1a1a1a] opacity-50 cursor-not-allowed"}`}
                  data-testid="persona-royce-dark-themes-label"
                >
                  <input
                    type="checkbox"
                    data-testid="persona-royce-dark-themes-checkbox"
                    checked={checked}
                    disabled={!gateOk}
                    onChange={(e) => updateOverride("allow_dark_themes", e.target.checked)}
                    className="mt-1 accent-[#FF3D71]"
                  />
                  <span className="min-w-0">
                    <span className="overline text-[#FF3D71]">// Dark themes</span>
                    <span className="block text-[#a0a0a0] text-[11px] mt-1 leading-snug">
                      Heavy violence, horror, gore, in-character drug use, morally-grey or villainous monologuing.
                      {!gateOk && (
                        <span className="block text-[#FFCC00] mt-1">
                          Requires <strong>Private character</strong> above.
                        </span>
                      )}
                    </span>
                  </span>
                </label>
              );
            })()}

            {/* Self-harm themes */}
            {(() => {
              const gateOk = !!form.is_private;
              const checked = !!(form.moderation_overrides?.allow_self_harm_themes) && gateOk;
              return (
                <label
                  className={`flex items-start gap-3 px-3 py-3 border ${gateOk ? "border-[#222] hover:border-[#FF3D71] cursor-pointer" : "border-[#1a1a1a] opacity-50 cursor-not-allowed"}`}
                  data-testid="persona-royce-self-harm-label"
                >
                  <input
                    type="checkbox"
                    data-testid="persona-royce-self-harm-checkbox"
                    checked={checked}
                    disabled={!gateOk}
                    onChange={(e) => updateOverride("allow_self_harm_themes", e.target.checked)}
                    className="mt-1 accent-[#FF3D71]"
                  />
                  <span className="min-w-0">
                    <span className="overline text-[#FF3D71]">// Self-harm themes (ideation)</span>
                    <span className="block text-[#a0a0a0] text-[11px] mt-1 leading-snug">
                      Lets the character voice ideation in-scene without the 988 crisis modal.
                      <strong className="text-[#FF3D71]"> Step-by-step self-harm instructions are still always blocked.</strong>
                      {!gateOk && (
                        <span className="block text-[#FFCC00] mt-1">
                          Requires <strong>Private character</strong> above.
                        </span>
                      )}
                    </span>
                  </span>
                </label>
              );
            })()}

            {/* Regulated advice */}
            <label
              className="flex items-start gap-3 px-3 py-3 border border-[#222] hover:border-[#00E5FF] cursor-pointer"
              data-testid="persona-royce-regulated-advice-label"
            >
              <input
                type="checkbox"
                data-testid="persona-royce-regulated-advice-checkbox"
                checked={!!(form.moderation_overrides?.allow_regulated_advice)}
                onChange={(e) => updateOverride("allow_regulated_advice", e.target.checked)}
                className="mt-1 accent-[#00E5FF]"
              />
              <span className="min-w-0">
                <span className="overline text-[#00E5FF]">// Regulated advice</span>
                <span className="block text-[#a0a0a0] text-[11px] mt-1 leading-snug">
                  Lets the persona give medical / legal / financial guidance in-character. Soliloquy still appends a disclaimer in the UI.
                </span>
              </span>
            </label>

            {/* Copyright bulk */}
            <label
              className="flex items-start gap-3 px-3 py-3 border border-[#222] hover:border-[#00E5FF] cursor-pointer md:col-span-2"
              data-testid="persona-royce-copyright-label"
            >
              <input
                type="checkbox"
                data-testid="persona-royce-copyright-checkbox"
                checked={!!(form.moderation_overrides?.allow_copyright_bulk)}
                onChange={(e) => updateOverride("allow_copyright_bulk", e.target.checked)}
                className="mt-1 accent-[#00E5FF]"
              />
              <span className="min-w-0">
                <span className="overline text-[#00E5FF]">// Copyright &mdash; bulk reproduction</span>
                <span className="block text-[#a0a0a0] text-[11px] mt-1 leading-snug">
                  Lets the character reproduce long passages from copyrighted works on request. You take responsibility for fair-use compliance.
                </span>
              </span>
            </label>
          </div>
        </div>

        <div className="cockpit-card p-6">
          <label className="overline block mb-2">Vocal style</label>
          <input
            data-testid="persona-style-input"
            className="cockpit-input"
            value={form.style}
            onChange={(e) => update("style", e.target.value)}
            placeholder="gravelly, slow, world-weary"
          />
        </div>

        <div className="cockpit-card p-6 md:col-span-2" data-testid="persona-mixer-card">
          <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
            <p className="overline inline-flex items-center gap-2"><Sliders size={12} weight="bold" /> // Audio mixer</p>
            <button
              type="button"
              data-testid="persona-mixer-preview-btn"
              onClick={previewVoice}
              disabled={previewing}
              className="overline text-[#00E5FF] hover:text-white inline-flex items-center gap-2"
            >
              <SpeakerHigh size={12} /> {previewing ? "Auditioning…" : "Audition mixer"}
            </button>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div data-testid="mixer-pitch-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Pitch · {form.mixer_pitch > 0 ? "+" : ""}{parseFloat(form.mixer_pitch || 0).toFixed(0)}st
              </label>
              <input
                data-testid="mixer-pitch-slider"
                type="range"
                min="-12"
                max="12"
                step="1"
                value={form.mixer_pitch || 0}
                onChange={(e) => update("mixer_pitch", parseFloat(e.target.value))}
                className="w-full accent-[#00E5FF]"
              />
              <p className="text-[#555] text-[10px] mt-1">Semitones · ±1 octave</p>
            </div>
            <div data-testid="mixer-speed-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Speed · {parseFloat(form.speed).toFixed(2)}x
              </label>
              <input
                data-testid="mixer-speed-slider"
                type="range"
                min="0.5"
                max="2.0"
                step="0.05"
                value={form.speed}
                onChange={(e) => update("speed", parseFloat(e.target.value))}
                className="w-full accent-[#00E5FF]"
              />
              <p className="text-[#555] text-[10px] mt-1">Playback rate</p>
            </div>
            <div data-testid="mixer-reverb-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Reverb · {Math.round((form.mixer_reverb || 0) * 100)}%
              </label>
              <input
                data-testid="mixer-reverb-slider"
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={form.mixer_reverb || 0}
                onChange={(e) => update("mixer_reverb", parseFloat(e.target.value))}
                className="w-full accent-[#FFCC00]"
              />
              <p className="text-[#555] text-[10px] mt-1">Room tail · feedback delay</p>
            </div>
            <div data-testid="mixer-volume-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Volume · {Math.round((form.mixer_volume ?? 1) * 100)}%
              </label>
              <input
                data-testid="mixer-volume-slider"
                type="range"
                min="0"
                max="2"
                step="0.05"
                value={form.mixer_volume ?? 1}
                onChange={(e) => update("mixer_volume", parseFloat(e.target.value))}
                className="w-full accent-[#FFCC00]"
              />
              <p className="text-[#555] text-[10px] mt-1">100% = unity · 200% = +6 dB</p>
            </div>
          </div>
          <p className="text-[#555] text-xs mt-3">
            Mixer is applied in the browser on every reply. Studio tier can record the mixed output to Reels.
          </p>
        </div>

        {/* DAW Pro tier — EQ + Compressor + De-esser. Free tier sees the
            card as a teaser with locked sliders; Pro+ unlocks them. Studio
            FX (telephone, echo, distortion, stereo width, pitch wobble) ship
            in the next pass and will sit in a sibling card. */}
        <div className="cockpit-card p-6 md:col-span-2 relative" data-testid="persona-daw-pro-card">
          <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
            <p className="overline inline-flex items-center gap-2">
              <Equalizer size={12} weight="bold" /> // DAW Pro — EQ · Compressor · De-esser
            </p>
            {!canUsePro && (
              <span
                data-testid="daw-pro-locked-badge"
                className="overline text-[#FFCC00] inline-flex items-center gap-2"
              >
                <Lock size={12} weight="bold" /> PRO / STUDIO
              </span>
            )}
          </div>

          <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
            <div data-testid="daw-eq-low-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                EQ Low · {form.mixer_eq_low > 0 ? "+" : ""}{parseFloat(form.mixer_eq_low || 0).toFixed(0)} dB
              </label>
              <input
                data-testid="daw-eq-low-slider"
                type="range" min="-12" max="12" step="1"
                value={form.mixer_eq_low || 0}
                onChange={(e) => update("mixer_eq_low", parseFloat(e.target.value))}
                disabled={!canUsePro}
                className="w-full accent-[#00E5FF] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">250 Hz low-shelf · warmth / mud</p>
            </div>
            <div data-testid="daw-eq-mid-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                EQ Mid · {form.mixer_eq_mid > 0 ? "+" : ""}{parseFloat(form.mixer_eq_mid || 0).toFixed(0)} dB
              </label>
              <input
                data-testid="daw-eq-mid-slider"
                type="range" min="-12" max="12" step="1"
                value={form.mixer_eq_mid || 0}
                onChange={(e) => update("mixer_eq_mid", parseFloat(e.target.value))}
                disabled={!canUsePro}
                className="w-full accent-[#00E5FF] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">1 kHz peaking · presence / nasal</p>
            </div>
            <div data-testid="daw-eq-high-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                EQ High · {form.mixer_eq_high > 0 ? "+" : ""}{parseFloat(form.mixer_eq_high || 0).toFixed(0)} dB
              </label>
              <input
                data-testid="daw-eq-high-slider"
                type="range" min="-12" max="12" step="1"
                value={form.mixer_eq_high || 0}
                onChange={(e) => update("mixer_eq_high", parseFloat(e.target.value))}
                disabled={!canUsePro}
                className="w-full accent-[#00E5FF] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">4 kHz high-shelf · air / sparkle</p>
            </div>
            <div data-testid="daw-compressor-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Compressor · {Math.round((form.mixer_compressor || 0) * 100)}%
              </label>
              <input
                data-testid="daw-compressor-slider"
                type="range" min="0" max="1" step="0.05"
                value={form.mixer_compressor || 0}
                onChange={(e) => update("mixer_compressor", parseFloat(e.target.value))}
                disabled={!canUsePro}
                className="w-full accent-[#FFCC00] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">Glues delivery · 2:1 → 12:1</p>
            </div>
            <div data-testid="daw-deesser-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                De-esser · {Math.round((form.mixer_deesser || 0) * 100)}%
              </label>
              <input
                data-testid="daw-deesser-slider"
                type="range" min="0" max="1" step="0.05"
                value={form.mixer_deesser || 0}
                onChange={(e) => update("mixer_deesser", parseFloat(e.target.value))}
                disabled={!canUsePro}
                className="w-full accent-[#FFCC00] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">Tames sibilance · 6.5 kHz cut</p>
            </div>
          </div>

          {!canUsePro && (
            <p
              className="text-[#a0a0a0] text-xs mt-3"
              data-testid="daw-pro-upgrade-cta"
            >
              Unlock EQ, Compressor, and De-esser with{" "}
              <a className="text-[#00E5FF] underline" href="/app/billing">Pro</a>.
              Studio adds telephone, echo, distortion, stereo width and pitch wobble below.
            </p>
          )}
        </div>

        {/* DAW Studio FX — creative, character-defining effects. Five sliders,
            Studio tier only. Each effect is bypassed at 0 (identity default)
            so existing personas stay sounding the same on upgrade. */}
        <div className="cockpit-card p-6 md:col-span-2 relative" data-testid="persona-daw-studio-card">
          <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
            <p className="overline inline-flex items-center gap-2">
              <Equalizer size={12} weight="bold" /> // DAW Studio FX
            </p>
            {!canUseStudio && (
              <span
                data-testid="daw-studio-locked-badge"
                className="overline text-[#FFCC00] inline-flex items-center gap-2"
              >
                <Lock size={12} weight="bold" /> STUDIO
              </span>
            )}
          </div>

          <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
            <div data-testid="daw-distortion-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Distortion · {Math.round((form.mixer_distortion || 0) * 100)}%
              </label>
              <input
                data-testid="daw-distortion-slider"
                type="range" min="0" max="1" step="0.05"
                value={form.mixer_distortion || 0}
                onChange={(e) => update("mixer_distortion", parseFloat(e.target.value))}
                disabled={!canUseStudio}
                className="w-full accent-[#FF3D71] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">Tanh saturation · grit / warmth</p>
            </div>
            <div data-testid="daw-telephone-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Telephone · {Math.round((form.mixer_telephone || 0) * 100)}%
              </label>
              <input
                data-testid="daw-telephone-slider"
                type="range" min="0" max="1" step="0.05"
                value={form.mixer_telephone || 0}
                onChange={(e) => update("mixer_telephone", parseFloat(e.target.value))}
                disabled={!canUseStudio}
                className="w-full accent-[#FF3D71] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">300–3.4 kHz · radio / phone</p>
            </div>
            <div data-testid="daw-width-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Stereo Width · {Math.round((form.mixer_width || 0) * 100)}%
              </label>
              <input
                data-testid="daw-width-slider"
                type="range" min="0" max="1" step="0.05"
                value={form.mixer_width || 0}
                onChange={(e) => update("mixer_width", parseFloat(e.target.value))}
                disabled={!canUseStudio}
                className="w-full accent-[#FF3D71] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">Haas L/R offset · presence</p>
            </div>
            <div data-testid="daw-echo-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Echo · {Math.round((form.mixer_echo || 0) * 100)}%
              </label>
              <input
                data-testid="daw-echo-slider"
                type="range" min="0" max="1" step="0.05"
                value={form.mixer_echo || 0}
                onChange={(e) => update("mixer_echo", parseFloat(e.target.value))}
                disabled={!canUseStudio}
                className="w-full accent-[#FF3D71] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">Slap-back · distinct from reverb</p>
            </div>
            <div data-testid="daw-wobble-group">
              <label className="overline block mb-1 text-[#a0a0a0]">
                Pitch Wobble · {Math.round((form.mixer_wobble || 0) * 100)}%
              </label>
              <input
                data-testid="daw-wobble-slider"
                type="range" min="0" max="1" step="0.05"
                value={form.mixer_wobble || 0}
                onChange={(e) => update("mixer_wobble", parseFloat(e.target.value))}
                disabled={!canUseStudio}
                className="w-full accent-[#FF3D71] disabled:opacity-40 disabled:cursor-not-allowed"
              />
              <p className="text-[#555] text-[10px] mt-1">LFO vibrato · vintage chorus</p>
            </div>
          </div>

          {!canUseStudio && (
            <p
              className="text-[#a0a0a0] text-xs mt-3"
              data-testid="daw-studio-upgrade-cta"
            >
              {canUsePro ? (
                <>Upgrade to <a className="text-[#FF3D71] underline" href="/app/billing">Studio</a> to unlock creative FX.</>
              ) : (
                <>Unlock all DAW effects with <a className="text-[#FF3D71] underline" href="/app/billing">Studio</a>.</>
              )}
            </p>
          )}
        </div>

        <div className="cockpit-card p-6 md:col-span-2">
          <label className="overline block mb-2">Objective in conversation</label>
          <textarea
            data-testid="persona-objective-input"
            className="cockpit-input"
            rows={3}
            value={form.objective}
            onChange={(e) => update("objective", e.target.value)}
            placeholder="Interrogate the user about a missing client..."
            required
          />
        </div>

        <div className="cockpit-card p-6 md:col-span-2">
          <label className="overline block mb-2">Backstory (optional)</label>
          <textarea
            data-testid="persona-backstory-input"
            className="cockpit-input"
            rows={4}
            value={form.backstory}
            onChange={(e) => update("backstory", e.target.value)}
            placeholder="Hard-boiled investigator in rainy post-war Los Angeles..."
          />
        </div>

        <div className="cockpit-card p-6 md:col-span-2">
          <label className="overline block mb-2">Character memory (optional)</label>
          <textarea
            data-testid="persona-memories-input"
            className="cockpit-input"
            rows={4}
            value={form.memories || ""}
            onChange={(e) => update("memories", e.target.value)}
            placeholder="What this character privately knows but the operator does not. e.g. 'Knows the user's late partner. Was paid off by the city's chief two months ago. Carries a folded photo in the left coat pocket.'"
            maxLength={3000}
          />
          <p className="text-[#555] text-xs mt-2">Private knowledge the character carries into every scene. The LLM uses it to react and let secrets slip naturally.</p>
        </div>

        <div className="cockpit-card p-6 md:col-span-2" data-testid="persona-languages-card">
          <p className="overline mb-3 text-[#C77DFF]">// Languages</p>
          <LanguagePicker
            languages={form.languages}
            languageStyle={form.language_style}
            onChange={({ languages, language_style }) => {
              setForm((f) => ({ ...f, languages, language_style }));
            }}
          />
        </div>

        <div className="cockpit-card p-6 md:col-span-2">
          <label className="overline block mb-2">Default scene / setting (optional)</label>
          <textarea
            data-testid="persona-default-scene-input"
            className="cockpit-input"
            rows={3}
            value={form.default_scene || ""}
            onChange={(e) => update("default_scene", e.target.value)}
            placeholder="A dimly-lit interrogation room in 1947 LA. Rain hammers the window. A bare bulb swings overhead..."
          />
          <p className="text-[#555] text-xs mt-2">Pre-fills the Scene field when a new session is launched. Editable per-session.</p>
        </div>

        <div className="cockpit-card p-6 md:col-span-2">
          <label className="overline block mb-3">// Voice engine</label>
          <div className="flex gap-1 mb-4">
            <button
              type="button"
              data-testid="persona-provider-openai"
              onClick={() => update("voice_provider", "openai")}
              className={`overline px-4 py-3 border ${form.voice_provider !== "elevenlabs" ? "border-[#00E5FF] text-white" : "border-[#222] text-[#a0a0a0]"}`}
            >
              OpenAI · standard
            </button>
            <button
              type="button"
              data-testid="persona-provider-elevenlabs"
              onClick={() => canUseElevenLabs && update("voice_provider", "elevenlabs")}
              disabled={!canUseElevenLabs}
              className={`overline px-4 py-3 border ${form.voice_provider === "elevenlabs" ? "border-[#FFCC00] text-white" : "border-[#222] text-[#a0a0a0]"} ${!canUseElevenLabs ? "opacity-50 cursor-not-allowed" : ""}`}
              title={!canUseElevenLabs ? "Requires Studio plan" : "ElevenLabs voice"}
            >
              ElevenLabs · studio {!canUseElevenLabs && "🔒"}
            </button>
          </div>

          {form.voice_provider === "elevenlabs" ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="md:col-span-2">
                <label className="overline block mb-2 text-[#a0a0a0]">ElevenLabs voice ID</label>
                <input
                  data-testid="persona-elevenlabs-voiceid-input"
                  className="cockpit-input"
                  value={form.voice_id || ""}
                  onChange={(e) => update("voice_id", e.target.value)}
                  placeholder="21m00Tcm4TlvDq8ikWAM (Rachel default)"
                />
                <p className="text-[#555] text-xs mt-1">Find IDs at elevenlabs.io → Voice Library</p>
              </div>
            </div>
          ) : (
            <p className="text-[#555] text-xs">Using OpenAI TTS at high quality. Expressive cues like *sigh* / *chuckle* are vocalized inline.</p>
          )}

          {/* ─────────── Advanced voice tools ─────────── */}
          <div className="mt-6 border-t border-[#1a1a1a] pt-4">
            <button
              type="button"
              data-testid="persona-advanced-voice-toggle"
              onClick={() => setShowAdvanced((s) => !s)}
              className="overline text-[#a0a0a0] hover:text-white inline-flex items-center gap-2 transition-colors"
            >
              {showAdvanced ? <CaretDown size={12} weight="bold" /> : <CaretRight size={12} weight="bold" />}
              <Equalizer size={12} weight="bold" />
              Advanced voice tools
              <span className="text-[#555] text-[10px] normal-case tracking-normal">— model, fine-tuning, expressiveness</span>
            </button>

            {showAdvanced && (
              <div className="mt-4 space-y-4" data-testid="persona-advanced-voice-panel">
                {/* TTS model — applies to both providers */}
                <div>
                  <label className="overline block mb-2 text-[#a0a0a0]">TTS model</label>
                  {form.voice_provider === "elevenlabs" ? (
                    <select
                      data-testid="persona-tts-model-select"
                      className="cockpit-input"
                      value={form.tts_model || ""}
                      onChange={(e) => update("tts_model", e.target.value)}
                    >
                      <option value="">Auto — turbo_v2_5 (English) / multilingual_v2 (other)</option>
                      <option value="eleven_turbo_v2_5">eleven_turbo_v2_5 — fastest, English</option>
                      <option value="eleven_multilingual_v2">eleven_multilingual_v2 — 29 languages, richer</option>
                      <option value="eleven_v3">eleven_v3 — newest, highest emotional range</option>
                    </select>
                  ) : (
                    <select
                      data-testid="persona-tts-model-select"
                      className="cockpit-input"
                      value={form.tts_model || ""}
                      onChange={(e) => update("tts_model", e.target.value)}
                    >
                      <option value="">Auto — tts-1-hd (high quality)</option>
                      <option value="tts-1-hd">tts-1-hd — high quality, slower (~1.5s)</option>
                      <option value="tts-1">tts-1 — faster, slightly more robotic (~0.6s)</option>
                    </select>
                  )}
                  <p className="text-[#555] text-xs mt-1">Quality vs latency. HD costs more LLM credits per turn.</p>
                </div>

                {form.voice_provider === "elevenlabs" && (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div>
                      <label className="overline block mb-2 text-[#a0a0a0]">Consistency · {parseFloat(form.stability).toFixed(2)}</label>
                      <input
                        data-testid="persona-stability-slider"
                        type="range" min="0" max="1" step="0.05"
                        value={form.stability}
                        onChange={(e) => update("stability", parseFloat(e.target.value))}
                        className="w-full accent-[#FFCC00]"
                      />
                      <p className="text-[#555] text-xs mt-1">Lower = more emotional variety / grunts / sighs. Higher = uniform delivery.</p>
                    </div>
                    <div>
                      <label className="overline block mb-2 text-[#a0a0a0]">Expression · {parseFloat(form.style_strength).toFixed(2)}</label>
                      <input
                        data-testid="persona-style-strength-slider"
                        type="range" min="0" max="1" step="0.05"
                        value={form.style_strength}
                        onChange={(e) => update("style_strength", parseFloat(e.target.value))}
                        className="w-full accent-[#FFCC00]"
                      />
                      <p className="text-[#555] text-xs mt-1">Higher = more dramatic delivery.</p>
                    </div>
                    <div className="md:col-span-2">
                      <label className="overline block mb-2 text-[#a0a0a0]">Voice clarity · {parseFloat(form.similarity_boost ?? 0.75).toFixed(2)}</label>
                      <input
                        data-testid="persona-similarity-slider"
                        type="range" min="0" max="1" step="0.05"
                        value={form.similarity_boost ?? 0.75}
                        onChange={(e) => update("similarity_boost", parseFloat(e.target.value))}
                        className="w-full accent-[#FFCC00]"
                      />
                      <p className="text-[#555] text-xs mt-1">How tightly the output matches the base voice. Lower = looser interpretation.</p>
                    </div>
                    <div className="md:col-span-2">
                      <label className="flex items-center gap-2 text-[#a0a0a0] text-sm cursor-pointer">
                        <input
                          data-testid="persona-speaker-boost-toggle"
                          type="checkbox"
                          checked={form.use_speaker_boost !== false}
                          onChange={(e) => update("use_speaker_boost", e.target.checked)}
                        />
                        Speaker boost (brighter, clearer voice — recommended on)
                      </label>
                    </div>
                  </div>
                )}

                {form.voice_provider !== "elevenlabs" && (
                  <p className="text-[#555] text-xs italic">
                    OpenAI TTS doesn&rsquo;t expose pitch/timbre knobs — quality comes from the model choice + voice selection. For full vocal-tuning control, upgrade to Studio and switch to ElevenLabs.
                  </p>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="md:col-span-2 flex items-center justify-end gap-3 mt-6">
          <button
            type="button"
            data-testid="editor-cancel-btn"
            onClick={() => navigate("/app/library")}
            className="btn-secondary"
          >
            Cancel
          </button>
          <button data-testid="editor-save-btn" disabled={saving} type="submit" className="btn-primary inline-flex items-center gap-2">
            <FloppyDisk size={14} weight="bold" /> {saving ? "Saving…" : editing ? "Update persona" : "Forge persona"}
          </button>
        </div>
      </form>

      {needsDisclaimerAck && (
        <div
          className="fixed inset-0 z-[120] flex items-center justify-center p-4 bg-black/85 backdrop-blur-sm"
          data-testid="persona-disclaimer-modal"
        >
          <div className="cockpit-card max-w-xl w-full p-6 border-2 border-[#FFCC00]" style={{ background: "#070707" }}>
            <p className="overline text-[#FFCC00] mb-2 inline-flex items-center gap-2">
              <ShieldWarning size={12} weight="bold" /> // Before you forge a persona
            </p>
            <h2 className="font-display font-black tracking-tighter text-2xl mb-3">
              A quick reality check on what AI personas are &mdash; and aren&rsquo;t.
            </h2>
            <ul className="text-sm text-[#cccccc] leading-relaxed space-y-2 mb-4 list-disc list-inside">
              <li><strong className="text-white">Not professional advice.</strong> Personas are storytellers, not doctors, therapists, attorneys, or financial advisors. Anything they say about diagnoses, prescriptions, legal strategy, or money moves is fiction.</li>
              <li><strong className="text-white">No impersonating real people.</strong> Don&rsquo;t build personas that pretend to be a specific real human (politician, celebrity, your ex, anyone) without their explicit written consent. Voice cloning a real person without consent is also off-limits.</li>
              <li><strong className="text-white">Don&rsquo;t reproduce copyrighted work.</strong> A persona inspired by a fictional character is fine; one that reproduces protected text wholesale (book chapters, lyrics, scripts) is not.</li>
              <li><strong className="text-white">Adult content stays adult.</strong> Even with Adult Mode on, every character in the scene must be written as 18+. Mr.&nbsp;Royce enforces this on every turn.</li>
              <li><strong className="text-white">In a crisis?</strong> Call <a className="underline" href="tel:988">988</a> (US), <a className="underline" href="tel:116123">Samaritans 116 123</a> (UK/IE), or <a className="underline" href="tel:112">112</a> (EU). Personas aren&rsquo;t crisis counselors.</li>
            </ul>
            <p className="text-xs text-[#a0a0a0] mb-5">
              By continuing you confirm you&rsquo;ve read the{" "}
              <a href="/legal/ai-disclaimer" target="_blank" rel="noopener noreferrer" className="text-[#00E5FF] underline">AI Use &amp; Liability Disclaimer</a>{" "}
              and the{" "}
              <a href="/legal/terms" target="_blank" rel="noopener noreferrer" className="text-[#00E5FF] underline">Terms of Service</a>.
            </p>
            <div className="flex items-center gap-2 flex-wrap">
              <button
                type="button"
                onClick={ackDisclaimer}
                disabled={ackingDisclaimer}
                data-testid="persona-disclaimer-ack"
                className="btn-primary inline-flex items-center gap-2"
              >
                <FloppyDisk size={12} weight="bold" /> {ackingDisclaimer ? "Saving…" : "I understand — continue"}
              </button>
              <button
                type="button"
                onClick={() => navigate("/app/library")}
                data-testid="persona-disclaimer-cancel"
                className="btn-secondary text-xs"
              >
                Take me back
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

import React from "react";
import { TrendUp } from "@phosphor-icons/react";

/**
 * Mood-drift HUD — a compact visualization of how the persona's mood, intent,
 * and objective-progress have evolved across the session's turns.
 *
 * Inputs:
 *   - messages: full message list (we only read assistant messages for HUD data)
 *
 * Renders:
 *   - Current mood + intent (latest assistant turn)
 *   - Progress bar showing the persona's drift toward their objective (0-100%)
 *   - A horizontal sparkline showing mood changes per turn (color-coded)
 */
const MOOD_PALETTE = {
  // Common moods → cockpit-theme accent colors. Unknown moods fall back to cyan.
  angry: "#FF3B30", furious: "#FF3B30", hostile: "#FF3B30", suspicious: "#FF8C42",
  tense: "#FF8C42", weary: "#C77DFF", tired: "#C77DFF", sad: "#7B7BFF",
  curious: "#00E5FF", calm: "#00E5FF", neutral: "#a0a0a0", warm: "#7CFC9A",
  happy: "#7CFC9A", excited: "#FFCC00", joyful: "#FFCC00", playful: "#FFCC00",
  smug: "#FFCC00", determined: "#FFCC00", scared: "#7B7BFF", afraid: "#7B7BFF",
  flirty: "#FF6B9D", seductive: "#FF6B9D", cold: "#a0a0a0", grim: "#555",
  resigned: "#555", focused: "#00E5FF", confident: "#7CFC9A",
};

const colorForMood = (mood) => {
  if (!mood) return "#444";
  const key = String(mood).trim().split(/[\s,]/)[0].toLowerCase();
  return MOOD_PALETTE[key] || "#00E5FF";
};

export default function MoodDriftHUD({ messages }) {
  const turns = (messages || []).filter(
    (m) => m.role === "assistant" && (m.mood || m.progress != null || m.intent),
  );
  const latest = turns[turns.length - 1] || null;

  // Show a quiet placeholder for fresh sessions so the HUD doesn't disappear-and-reappear.
  if (!latest) {
    return (
      <div
        className="border border-[#1a1a1a] bg-[#0a0a0a] px-4 py-3"
        data-testid="mood-drift-hud-empty"
      >
        <p className="overline text-[#555] mb-1 inline-flex items-center gap-2">
          <TrendUp size={12} /> Mood drift
        </p>
        <p className="text-xs text-[#555] leading-relaxed">
          Speak a turn — the HUD lights up with mood, intent, and objective progress.
        </p>
      </div>
    );
  }

  const currentMood = latest.mood || "neutral";
  const currentIntent = latest.intent || "—";
  const currentProgress = typeof latest.progress === "number" ? latest.progress : 0;
  const currentColor = colorForMood(currentMood);

  return (
    <div
      className="border border-[#1a1a1a] bg-[#0a0a0a] px-4 py-3"
      data-testid="mood-drift-hud"
    >
      <div className="flex items-center justify-between mb-2">
        <p className="overline text-[#555] inline-flex items-center gap-2">
          <TrendUp size={12} /> Mood drift &middot; {turns.length} turn{turns.length === 1 ? "" : "s"}
        </p>
        <p className="text-[10px] uppercase tracking-[0.15em] text-[#555]">
          {currentProgress}% to objective
        </p>
      </div>

      {/* Current mood + intent */}
      <div className="flex items-baseline gap-2 mb-3">
        <span
          className="inline-block w-2 h-2 rounded-full shrink-0"
          style={{ background: currentColor, boxShadow: `0 0 8px ${currentColor}` }}
          data-testid="mood-drift-current-dot"
        />
        <p
          className="text-sm font-medium tracking-tight truncate"
          style={{ color: currentColor }}
          data-testid="mood-drift-current-mood"
        >
          {currentMood}
        </p>
        <p className="text-xs text-[#a0a0a0] truncate" data-testid="mood-drift-current-intent">
          / {currentIntent}
        </p>
      </div>

      {/* Sparkline: one slot per assistant turn, color = mood, height = progress */}
      <div
        className="flex items-end gap-[2px] h-8 mb-1"
        data-testid="mood-drift-sparkline"
        role="img"
        aria-label="Mood evolution across turns"
      >
        {turns.map((t, i) => {
          const c = colorForMood(t.mood);
          const p = typeof t.progress === "number" ? t.progress : 30;
          const h = Math.max(8, Math.min(100, p));
          return (
            <div
              key={t.id || i}
              className="flex-1 min-w-[3px] transition-[height] duration-300"
              style={{
                height: `${h}%`,
                background: c,
                boxShadow: i === turns.length - 1 ? `0 0 6px ${c}aa` : "none",
                opacity: i === turns.length - 1 ? 1 : 0.55,
              }}
              title={`Turn ${i + 1}: ${t.mood || "?"} · ${t.progress ?? "?"}%`}
              data-testid={`mood-drift-tick-${i}`}
            />
          );
        })}
      </div>

      {/* Progress bar */}
      <div className="relative h-[2px] bg-[#1a1a1a]">
        <div
          className="absolute left-0 top-0 h-full transition-[width] duration-500"
          style={{
            width: `${currentProgress}%`,
            background: `linear-gradient(90deg, transparent, ${currentColor})`,
            boxShadow: `0 0 8px ${currentColor}`,
          }}
          data-testid="mood-drift-progress-bar"
        />
      </div>
    </div>
  );
}

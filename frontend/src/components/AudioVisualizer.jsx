import React, { useEffect, useRef } from "react";
import { motion } from "framer-motion";

/**
 * AudioVisualizer
 * mode: "idle" | "user" | "ai"
 * - When ai with audioEl: uses Web Audio API to draw real frequency bars
 * - Otherwise: animated synthetic bars
 */
const BARS = 48;

export default function AudioVisualizer({ mode = "idle", audioEl = null, level = 0 }) {
  const canvasRef = useRef(null);
  const rafRef = useRef(null);
  const ctxRef = useRef(null);
  const analyserRef = useRef(null);

  useEffect(() => {
    if (!audioEl || mode !== "ai") return;
    let stopped = false;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!ctxRef.current) ctxRef.current = new AC();
      const ac = ctxRef.current;
      const src = ac.createMediaElementSource(audioEl);
      const analyser = ac.createAnalyser();
      analyser.fftSize = 128;
      src.connect(analyser);
      analyser.connect(ac.destination);
      analyserRef.current = analyser;
      const data = new Uint8Array(analyser.frequencyBinCount);

      const draw = () => {
        if (stopped) return;
        analyser.getByteFrequencyData(data);
        const canvas = canvasRef.current;
        if (!canvas) return;
        const c = canvas.getContext("2d");
        const w = canvas.width;
        const h = canvas.height;
        c.clearRect(0, 0, w, h);
        const bw = w / BARS;
        for (let i = 0; i < BARS; i++) {
          const v = data[Math.floor((i / BARS) * data.length)] / 255;
          const bh = Math.max(2, v * h * 0.95);
          c.fillStyle = "#00E5FF";
          c.fillRect(i * bw + 1, (h - bh) / 2, bw - 2, bh);
        }
        rafRef.current = requestAnimationFrame(draw);
      };
      draw();
    } catch (e) {
      // Already connected — ignore
    }
    return () => {
      stopped = true;
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, [audioEl, mode]);

  if (mode === "ai" && audioEl) {
    return (
      <canvas
        ref={canvasRef}
        width={960}
        height={220}
        data-testid="audio-visualizer-ai"
        className="w-full h-[220px]"
      />
    );
  }

  // Synthetic bars for idle / user recording — but in "user" mode they react to
  // the live mic `level` (0..1) so the operator sees real-time amplitude.
  const color =
    mode === "user" ? "#FF3B30" : mode === "ai" ? "#00E5FF" : "#222222";
  const active = mode !== "idle";

  return (
    <div
      data-testid={`audio-visualizer-${mode}`}
      className="w-full h-[220px] flex items-center justify-center gap-[3px] px-2"
    >
      {Array.from({ length: BARS }).map((_, i) => {
        // Bell-shaped weighting so the center bars react more than the edges
        const center = (BARS - 1) / 2;
        const distance = Math.abs(i - center) / center;
        const weight = 0.4 + 0.6 * (1 - distance * distance);
        const liveScale =
          mode === "user"
            ? Math.max(0.18, Math.min(1, 0.18 + level * weight * 1.4))
            : null;
        return (
          <motion.div
            key={i}
            animate={
              mode === "user"
                ? { scaleY: liveScale }
                : active
                  ? {
                      scaleY: [
                        0.15 + Math.random() * 0.3,
                        0.4 + Math.random() * 0.6,
                        0.2 + Math.random() * 0.4,
                      ],
                    }
                  : { scaleY: 0.18 }
            }
            transition={
              mode === "user"
                ? { duration: 0.08, ease: "easeOut" }
                : {
                    duration: 0.6 + (i % 5) * 0.08,
                    repeat: active ? Infinity : 0,
                    ease: "easeInOut",
                    delay: (i % 7) * 0.04,
                  }
            }
            style={{
              background: color,
              width: "8px",
              height: "100%",
              transformOrigin: "center",
              opacity: active ? 1 : 0.5,
            }}
          />
        );
      })}
    </div>
  );
}

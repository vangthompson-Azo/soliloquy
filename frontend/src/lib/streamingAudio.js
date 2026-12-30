/**
 * Streaming MP3 player — pipes a `fetch` response body into a MediaSource
 * SourceBuffer so playback begins as soon as the first ~4KB lands. Targets
 * ~250ms first-byte latency on ElevenLabs Flash v2.5, ~400ms on OpenAI TTS.
 *
 * The classic "decode-everything-then-play" path takes 2-3s on a normal
 * persona reply. This module gets us under half a second.
 *
 * Returns a `{ promise, stop }` handle so the caller can interrupt mid-clip
 * (the "user starts talking over the AI" path uses this).
 *
 * Optionally routes the streamed audio through the persona DAW chain (EQ /
 * Compressor / De-esser / Reverb / Volume) via `createMediaElementSource`,
 * matching the editor preview. Pitch detune is omitted on this path — true
 * pitch shifting on a live MediaSource requires a Worklet; the latency win
 * outweighs the loss for now.
 */
import { hasMixerEffect, buildMixerChain } from "./audioChain";

const MIME = "audio/mpeg";  // ElevenLabs + OpenAI both stream MP3 frames


/**
 * Stream an MP3 from `url` (POST with `body`) and play it via MediaSource.
 *
 * @param {string} url        POST endpoint that returns chunked audio/mpeg
 * @param {object} fetchInit  Standard fetch init — method, headers, body, credentials
 * @param {object} cbs        Optional callbacks + DAW routing:
 *                            { onStart, onEnd, onError, onAudioEl,
 *                              audioContext, mixer }
 * @returns {{promise: Promise, stop: () => void, audio: HTMLAudioElement}}
 */
export function streamMp3(url, fetchInit, cbs = {}) {
  let stopped = false;
  const audio = new Audio();
  audio.preload = "auto";
  audio.crossOrigin = "use-credentials";

  // Optionally route the <audio> through the persona DAW chain so streaming
  // playback matches the editor preview (minus pitch — see header comment).
  if (cbs.audioContext && hasMixerEffect(cbs.mixer)) {
    try {
      const ctx = cbs.audioContext;
      if (ctx.state === "suspended") { try { ctx.resume(); } catch { /* noop */ } }
      const src = ctx.createMediaElementSource(audio);
      buildMixerChain(ctx, src, cbs.mixer);
    } catch {
      // MediaElementSource can throw if the audio is already attached to a
      // graph or if the browser blocks cross-origin. Fall back to the plain
      // <audio> → speakers path; the streaming latency win still applies.
    }
  }

  let mediaSource = null;
  let sourceBuffer = null;
  let chunks = [];
  let abortController = new AbortController();
  let receivedFirstByte = false;
  let receivedDone = false;
  // Some browsers can't do MSE for audio/mpeg (Safari 15-). Detect upfront
  // and fall back to "buffer everything, then play".
  const canMSE = typeof window !== "undefined" &&
    "MediaSource" in window &&
    window.MediaSource.isTypeSupported &&
    window.MediaSource.isTypeSupported(MIME);

  const stop = () => {
    if (stopped) return;
    stopped = true;
    try { abortController.abort(); } catch { /* noop */ }
    try { audio.pause(); } catch { /* noop */ }
    try {
      if (sourceBuffer && mediaSource && mediaSource.readyState === "open") {
        mediaSource.endOfStream();
      }
    } catch { /* noop */ }
  };

  cbs.onAudioEl?.(audio);

  const runMSE = async () => {
    mediaSource = new MediaSource();
    audio.src = URL.createObjectURL(mediaSource);

    await new Promise((resolve, reject) => {
      mediaSource.addEventListener("sourceopen", resolve, { once: true });
      mediaSource.addEventListener("error", reject, { once: true });
    });
    sourceBuffer = mediaSource.addSourceBuffer(MIME);

    const appendNext = () => {
      if (sourceBuffer.updating || chunks.length === 0) return;
      try {
        sourceBuffer.appendBuffer(chunks.shift());
      } catch (e) {
        // Buffer full / mismatched — best-effort fall back to "wait then retry"
        if (e?.name === "QuotaExceededError") {
          // Drop the chunk; the audio engine will hiccup but won't die.
        } else {
          throw e;
        }
      }
    };
    sourceBuffer.addEventListener("updateend", () => {
      if (chunks.length > 0) appendNext();
      else if (receivedDone && !sourceBuffer.updating) {
        try { mediaSource.endOfStream(); } catch { /* noop */ }
      }
    });

    const res = await fetch(url, { ...fetchInit, signal: abortController.signal });
    if (!res.ok || !res.body) {
      throw new Error(`Streaming request failed: HTTP ${res.status}`);
    }
    const reader = res.body.getReader();
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (!value || value.length === 0) continue;
      if (!receivedFirstByte) {
        receivedFirstByte = true;
        cbs.onStart?.();
        audio.play().catch(() => { /* autoplay blocked; ignore */ });
      }
      chunks.push(value);
      appendNext();
    }
    receivedDone = true;
    // Flush any remaining buffer; the updateend listener will then close MS.
    if (!sourceBuffer.updating && chunks.length === 0) {
      try { mediaSource.endOfStream(); } catch { /* noop */ }
    }
  };

  const runFallback = async () => {
    // No MSE — fall back to "fetch all, then play" (still no SSE latency,
    // but no streaming benefit either). Used by Safari mostly.
    const res = await fetch(url, { ...fetchInit, signal: abortController.signal });
    if (!res.ok) throw new Error(`Streaming request failed: HTTP ${res.status}`);
    const blob = await res.blob();
    audio.src = URL.createObjectURL(blob);
    cbs.onStart?.();
    await audio.play();
  };

  const promise = (canMSE ? runMSE() : runFallback())
    .then(() => {
      return new Promise((resolve) => {
        audio.addEventListener("ended", () => { cbs.onEnd?.(); resolve(); }, { once: true });
        audio.addEventListener("error", (e) => {
          cbs.onError?.(e); resolve();
        }, { once: true });
        // If audio finished but ended event didn't fire (e.g. user stopped),
        // resolve after a tick.
        audio.addEventListener("pause", () => {
          if (stopped) { cbs.onEnd?.(); resolve(); }
        }, { once: true });
      });
    })
    .catch((err) => {
      if (!stopped) cbs.onError?.(err);
    });

  return { promise, stop, audio };
}

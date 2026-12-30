/**
 * Browser audio capture for push-to-talk + a tiny base64 MP3 player.
 *
 * Returns:
 *  - recording        boolean
 *  - playing          boolean
 *  - level            number 0..1  — live mic RMS (0 when not recording)
 *  - startRecording() — opens mic, begins MediaRecorder, kills any AI playback first
 *  - stopRecording()  — closes mic, fires `onChunk(blob)` exactly once with the recording
 *  - playB64(b64)     — plays a base64-encoded mp3 immediately
 *  - stopAudio()      — stops any in-progress playback
 *
 * Audio-ducking: when the user pushes-to-talk while the AI is mid-utterance, we
 * stop the AI audio element to prevent the mic from capturing it back through
 * the speakers (echo / feedback loop).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { hasMixerEffect, buildMixerChain } from "../lib/audioChain";

export default function useAudioStream(onChunk) {
  const [recording, setRecording] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [level, setLevel] = useState(0);

  const mediaRecorderRef = useRef(null);
  const chunksRef = useRef([]);
  const streamRef = useRef(null);
  const audioRef = useRef(null);
  const callbackRef = useRef(onChunk);

  // Web Audio refs for live mic level
  const acRef = useRef(null);
  const analyserRef = useRef(null);
  const sourceRef = useRef(null);
  const rafRef = useRef(null);

  useEffect(() => {
    callbackRef.current = onChunk;
  }, [onChunk]);

  const teardownAnalyser = useCallback(() => {
    if (rafRef.current) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    try { sourceRef.current?.disconnect(); } catch { /* noop */ }
    sourceRef.current = null;
    try { analyserRef.current?.disconnect(); } catch { /* noop */ }
    analyserRef.current = null;
    setLevel(0);
  }, []);

  // Cleanup on unmount: release the mic + audio context if still held
  useEffect(() => {
    return () => {
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
      teardownAnalyser();
      try { acRef.current?.close(); } catch { /* noop */ }
      acRef.current = null;
    };
  }, [teardownAnalyser]);

  const stopAudio = useCallback(() => {
    try {
      audioRef.current?.pause();
    } catch { /* noop */ }
    setPlaying(false);
  }, []);

  const startRecording = useCallback(async () => {
    if (recording) return;
    // Audio ducking: if the AI is mid-utterance, stop it before we open the mic
    // so the mic doesn't pick up the speaker output.
    try { audioRef.current?.pause(); } catch { /* noop */ }
    setPlaying(false);

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;

      // Wire an AnalyserNode for live mic level (RMS)
      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!acRef.current) acRef.current = new AC();
        const ac = acRef.current;
        if (ac.state === "suspended") {
          try { await ac.resume(); } catch { /* noop */ }
        }
        const src = ac.createMediaStreamSource(stream);
        const analyser = ac.createAnalyser();
        analyser.fftSize = 1024;
        analyser.smoothingTimeConstant = 0.7;
        src.connect(analyser);
        sourceRef.current = src;
        analyserRef.current = analyser;

        const buf = new Uint8Array(analyser.fftSize);
        const tick = () => {
          if (!analyserRef.current) return;
          analyser.getByteTimeDomainData(buf);
          let sumSq = 0;
          for (let i = 0; i < buf.length; i++) {
            const v = (buf[i] - 128) / 128;
            sumSq += v * v;
          }
          const rms = Math.sqrt(sumSq / buf.length); // 0..~1
          // Boost slightly so quiet speech still shows
          setLevel(Math.min(1, rms * 2.4));
          rafRef.current = requestAnimationFrame(tick);
        };
        tick();
      } catch {
        // Analyser failed — recording still works, just no live level
      }

      const mr = new MediaRecorder(stream, { mimeType: "audio/webm" });
      chunksRef.current = [];
      mr.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      mr.onstop = async () => {
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        stream.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
        teardownAnalyser();
        await callbackRef.current?.(blob);
      };
      mr.start();
      mediaRecorderRef.current = mr;
      setRecording(true);
      return true;
    } catch {
      teardownAnalyser();
      return false;
    }
  }, [recording, teardownAnalyser]);

  const stopRecording = useCallback(() => {
    if (!recording) return;
    setRecording(false);
    try {
      mediaRecorderRef.current?.stop();
    } catch {
      /* noop */
    }
  }, [recording]);

  const playB64 = useCallback((b64, mixer = null) => {
    if (!b64) return;
    // Don't trample mic capture with playback feedback
    if (recording) return;

    // Fast path — no mixer settings, use the plain <audio> tag so we keep the
    // existing pause/resume control flow untouched.
    if (!hasMixerEffect(mixer)) {
      try {
        const audio = new Audio(`data:audio/mpeg;base64,${b64}`);
        audioRef.current = audio;
        setPlaying(true);
        audio.onended = () => setPlaying(false);
        audio.onerror = () => setPlaying(false);
        audio.play().catch(() => setPlaying(false));
      } catch {
        setPlaying(false);
      }
      return;
    }

    // Mixed path — decode + run through the shared Web Audio chain
    // (Pitch / De-esser / EQ low-mid-high / Compressor / Volume / Reverb).
    // The graph is identical to PersonaEditor's audition button so what the
    // operator hears in the editor is exactly what the cockpit produces.
    (async () => {
      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!acRef.current) acRef.current = new AC();
        const ctx = acRef.current;
        if (ctx.state === "suspended") {
          try { await ctx.resume(); } catch { /* noop */ }
        }
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        const buf = await ctx.decodeAudioData(bytes.buffer);
        const src = ctx.createBufferSource();
        src.buffer = buf;
        try { src.detune.value = (mixer.pitch || 0) * 100; } catch { /* unsupported */ }
        buildMixerChain(ctx, src, mixer);
        setPlaying(true);
        audioRef.current = { pause: () => { try { src.stop(); } catch { /* noop */ } } };
        src.onended = () => setPlaying(false);
        src.start(0);
      } catch {
        setPlaying(false);
      }
    })();
  }, [recording]);

  // Lazy-init and return the shared AudioContext for callers that need to
  // route external audio (e.g. streaming TTS) through the same node graph
  // we use for mic level + mixed playback. Browsers cap us at one AC per
  // origin without an unlock gesture, so we share aggressively.
  const getAudioContext = useCallback(() => {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!acRef.current) acRef.current = new AC();
      if (acRef.current.state === "suspended") {
        try { acRef.current.resume(); } catch { /* noop */ }
      }
      return acRef.current;
    } catch {
      return null;
    }
  }, []);

  return {
    recording,
    playing,
    level,
    startRecording,
    stopRecording,
    playB64,
    stopAudio,
    getAudioContext,
  };
}

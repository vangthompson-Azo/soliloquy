/**
 * Offline DAW renderer — bakes the persona's mixer FX into an MP3 the user
 * can download or share.
 *
 * Why this exists:
 *   The live Sandbox audio chain (buildMixerChain in audioChain.js) applies
 *   pitch / reverb / EQ / compressor / telephone / distortion / echo / wobble
 *   ENTIRELY in the browser via Web Audio API. The MP3 bytes the backend
 *   returns are the "naked" TTS — none of the FX baked in. So if the user
 *   downloads a Reel or exports a chat audio, they hear the raw OpenAI /
 *   ElevenLabs voice and none of their personalisation.
 *
 *   This module fixes that by routing the raw MP3 through an OfflineAudio-
 *   Context running the same buildMixerChain, then encoding the rendered PCM
 *   back to MP3 via @breezystack/lamejs (the actively-maintained lamejs fork).
 *
 * Output:
 *   - Always mono MP3 @ 44.1 kHz / 128 kbps. We collapse to mono because
 *     OpenAI TTS is mono anyway and ElevenLabs `mp3_44100_128` is mono too;
 *     keeping it mono halves the file size and the encoder time.
 *
 * Cost:
 *   - Roughly real-time on a modern laptop (a 30s clip takes ~1-2s extra to
 *     render). All in-browser, no server roundtrip.
 *
 * Failure mode:
 *   - On any decode / render / encode failure we resolve to the ORIGINAL
 *     MP3 bytes — the user still gets a usable download, just without FX.
 *     Errors are logged to console for diagnosis but never surfaced as a
 *     hard exception, because a "raw voice download" is still better than
 *     a broken button.
 */
import { Mp3Encoder } from "@breezystack/lamejs";
import { buildMixerChain, hasMixerEffect } from "./audioChain";

/** Encode an AudioBuffer (mono) into MP3 bytes at 128kbps. */
function encodeMp3(audioBuffer) {
  // Force mono — collapse stereo by averaging the channels.
  const sampleRate = audioBuffer.sampleRate;
  const channelData = audioBuffer.numberOfChannels > 1
    ? (() => {
        const left = audioBuffer.getChannelData(0);
        const right = audioBuffer.getChannelData(1);
        const out = new Float32Array(left.length);
        for (let i = 0; i < left.length; i++) out[i] = (left[i] + right[i]) * 0.5;
        return out;
      })()
    : audioBuffer.getChannelData(0);

  // Float32 [-1, 1] → Int16 [-32768, 32767] for the lamejs encoder.
  const samples = new Int16Array(channelData.length);
  for (let i = 0; i < channelData.length; i++) {
    const s = Math.max(-1, Math.min(1, channelData[i]));
    samples[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
  }

  const encoder = new Mp3Encoder(1, sampleRate, 128);
  const chunks = [];
  const blockSize = 1152; // lame's mandatory frame size — must be a multiple of 576
  for (let i = 0; i < samples.length; i += blockSize) {
    const chunk = samples.subarray(i, Math.min(i + blockSize, samples.length));
    const enc = encoder.encodeBuffer(chunk);
    if (enc.length > 0) chunks.push(enc);
  }
  const tail = encoder.flush();
  if (tail.length > 0) chunks.push(tail);

  // Concatenate Uint8Arrays into a single Blob.
  return new Blob(chunks, { type: "audio/mpeg" });
}

/**
 * Render a single audio Blob through the persona's mixer chain and return a
 * fresh MP3 Blob with the FX baked in.
 *
 * @param {Blob|ArrayBuffer} input          raw audio (MP3, WAV, anything browser can decode)
 * @param {object|null}      mixerSettings  the same shape buildMixerChain expects
 * @returns {Promise<Blob>}  rendered MP3 — or the original blob if no FX or render fails.
 */
export async function renderWithMixerFx(input, mixerSettings) {
  const rawBlob = input instanceof Blob ? input : new Blob([input], { type: "audio/mpeg" });
  if (!hasMixerEffect(mixerSettings)) {
    // Nothing to bake — short-circuit. Keeps download fast for personas
    // that don't customise the mixer.
    return rawBlob;
  }
  try {
    const buffer = await rawBlob.arrayBuffer();
    // 1) Decode the source via a throwaway online context — Safari requires
    //    a live AudioContext to decodeAudioData; OfflineAudioContext.decode-
    //    AudioData also works but is slower in some browsers.
    const decodeCtx = new (window.AudioContext || window.webkitAudioContext)();
    const decoded = await decodeCtx.decodeAudioData(buffer.slice(0));
    decodeCtx.close().catch(() => {});

    // 2) Render the FX chain offline. Pitch is applied via the source's
    //    `detune` property (semitones × 100 cents). Volume / reverb / EQ /
    //    compressor / distortion / telephone / echo / wobble / width all
    //    handled by buildMixerChain.
    const offline = new OfflineAudioContext(1, decoded.length, decoded.sampleRate);
    const src = offline.createBufferSource();
    src.buffer = decoded;
    const pitchSemitones = Number(mixerSettings?.pitch || 0);
    if (Math.abs(pitchSemitones) > 0.01) {
      src.detune.value = pitchSemitones * 100;
    }
    buildMixerChain(offline, src, mixerSettings);
    src.start(0);

    const rendered = await offline.startRendering();

    // 3) Encode the rendered PCM back to MP3.
    return encodeMp3(rendered);
  } catch (err) {
    // Any decode/render/encode failure → fall back to raw bytes. Better UX
    // than a broken download button.
    console.warn("[audioRender] mixer-bake failed, falling back to raw bytes", err);
    return rawBlob;
  }
}

/**
 * Convenience for the Sandbox chat-bubble download — accepts a base64
 * audio_b64 string (the shape MessageOut returns).
 *
 * @param {string} b64
 * @param {object} mixerSettings
 * @returns {Promise<Blob>}
 */
export async function renderBase64WithMixerFx(b64, mixerSettings) {
  const bytes = Uint8Array.from(atob(b64 || ""), (c) => c.charCodeAt(0));
  return renderWithMixerFx(new Blob([bytes], { type: "audio/mpeg" }), mixerSettings);
}

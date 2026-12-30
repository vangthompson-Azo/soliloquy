/**
 * Soliloquy DAW — shared Web Audio chain builder.
 *
 * One canonical place that maps a persona mixer config to a Web Audio graph.
 * Used by:
 *   - useAudioStream.playB64 (Sandbox playback)
 *   - PersonaEditor.previewVoice (editor "Audition mixer" button)
 *   - streamingAudio.streamMp3 (Sandbox streaming TTS via MediaElementSource)
 *
 * The DSP path, in order:
 *
 *   source
 *     → pitch (detune on the BufferSource, applied before this chain)
 *     → de-esser   (HighShelf cut centered ~7 kHz, gated by `deesser`)
 *     → EQ Low     (LowShelf, ±12 dB)
 *     → EQ Mid     (Peaking,  ±12 dB at 1 kHz, Q 0.9)
 *     → EQ High    (HighShelf, ±12 dB)
 *     → Compressor (threshold + ratio scaled by `compressor`)
 *     → Distortion (WaveShaper, tanh curve, `distortion`)               ◄ Studio
 *     → Telephone  (Bandpass 300-3400 Hz w/ low-bit grit, `telephone`)  ◄ Studio
 *     → Pitch Wobble (LFO-modulated DelayNode, `wobble`)                ◄ Studio
 *     → Stereo Width (Haas L/R offset for mono→stereo, `width`)         ◄ Studio
 *     → Gain (volume)
 *     → Echo (slap-back delay, `echo`)                                  ◄ Studio
 *     → Reverb (feedback delay, `reverb`)
 *     → destination
 *
 * `mixer` keys (all optional, all numeric, identity defaults):
 *   Pro tier:
 *     { pitch, volume, reverb,
 *       eq_low, eq_mid, eq_high,   // -12 to +12 dB
 *       compressor,                // 0..1 — 0 = bypass
 *       deesser }                  // 0..1 — 0 = bypass
 *   Studio tier:
 *     { distortion, telephone, width, echo, wobble }  // each 0..1
 */

export function hasMixerEffect(mixer) {
  if (!mixer) return false;
  return (
    Math.abs(mixer.pitch || 0) > 0.01 ||
    Math.abs((mixer.volume ?? 1) - 1) > 0.01 ||
    (mixer.reverb || 0) > 0.001 ||
    Math.abs(mixer.eq_low || 0) > 0.1 ||
    Math.abs(mixer.eq_mid || 0) > 0.1 ||
    Math.abs(mixer.eq_high || 0) > 0.1 ||
    (mixer.compressor || 0) > 0.001 ||
    (mixer.deesser || 0) > 0.001 ||
    (mixer.distortion || 0) > 0.001 ||
    (mixer.telephone || 0) > 0.001 ||
    (mixer.width || 0) > 0.001 ||
    (mixer.echo || 0) > 0.001 ||
    (mixer.wobble || 0) > 0.001
  );
}


/**
 * Build a single-shot DSP chain from `source` to `destination`.
 *
 * The caller wires the buffer source's detune (`pitch`) before calling this —
 * we don't touch detune here because it's a property of the BufferSource, not
 * an inline node.
 *
 * Returns nothing; mutates the graph in place.
 */
export function buildMixerChain(ctx, source, mixer) {
  const m = mixer || {};
  let node = source;

  // De-esser — quick high-shelf cut on sibilants (~6.5 kHz). For a more
  // surgical de-ess we'd run a compressor with a side-chain HP filter, but
  // for voice playback a static cut sounds clean and costs zero CPU.
  const deesserAmt = Math.max(0, Math.min(1, m.deesser || 0));
  if (deesserAmt > 0.001) {
    const ds = ctx.createBiquadFilter();
    ds.type = "highshelf";
    ds.frequency.value = 6500;
    ds.gain.value = -deesserAmt * 9; // up to -9 dB at full strength
    node.connect(ds);
    node = ds;
  }

  // 3-band EQ
  const lowGain = clamp(m.eq_low || 0, -12, 12);
  if (Math.abs(lowGain) > 0.1) {
    const lo = ctx.createBiquadFilter();
    lo.type = "lowshelf";
    lo.frequency.value = 250;
    lo.gain.value = lowGain;
    node.connect(lo);
    node = lo;
  }
  const midGain = clamp(m.eq_mid || 0, -12, 12);
  if (Math.abs(midGain) > 0.1) {
    const mid = ctx.createBiquadFilter();
    mid.type = "peaking";
    mid.frequency.value = 1000;
    mid.Q.value = 0.9;
    mid.gain.value = midGain;
    node.connect(mid);
    node = mid;
  }
  const highGain = clamp(m.eq_high || 0, -12, 12);
  if (Math.abs(highGain) > 0.1) {
    const hi = ctx.createBiquadFilter();
    hi.type = "highshelf";
    hi.frequency.value = 4000;
    hi.gain.value = highGain;
    node.connect(hi);
    node = hi;
  }

  // Compressor — knee + ratio scaled by amount. 0 = bypass.
  const compAmt = Math.max(0, Math.min(1, m.compressor || 0));
  if (compAmt > 0.001) {
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -18 - compAmt * 14;  // -18 → -32 dB
    comp.knee.value = 24 - compAmt * 18;        // 24 → 6 dB
    comp.ratio.value = 2 + compAmt * 10;        // 2:1 → 12:1
    comp.attack.value = 0.005;
    comp.release.value = 0.12 + (1 - compAmt) * 0.18;
    node.connect(comp);
    node = comp;
  }

  // ── Studio FX block ────────────────────────────────────────────────
  // Distortion / Saturation — soft tanh curve. Drive scales the input
  // before clipping; a soft makeup-gain cut on the output keeps level sane.
  const distAmt = Math.max(0, Math.min(1, m.distortion || 0));
  if (distAmt > 0.001) {
    const drive = 1 + distAmt * 30;             // 1x..31x pre-gain
    const ws = ctx.createWaveShaper();
    ws.curve = _tanhCurve(drive, 2048);
    ws.oversample = "4x";                       // smoother harmonics
    const trim = ctx.createGain();
    trim.gain.value = 1 / (1 + distAmt * 1.5);  // tame output by ~-4 dB at full
    node.connect(ws); ws.connect(trim); node = trim;
  }

  // Telephone filter — narrow bandpass 300-3400 Hz with a Q hump and a hint
  // of distortion to mimic old GSM compression artefacts. At amount=1 the
  // signal sounds like it's coming through a 1980s landline.
  const telAmt = Math.max(0, Math.min(1, m.telephone || 0));
  if (telAmt > 0.001) {
    // High-pass roll-off below 300 Hz
    const hp = ctx.createBiquadFilter();
    hp.type = "highpass";
    hp.frequency.value = 300; hp.Q.value = 0.7;
    // Low-pass roll-off above 3400 Hz
    const lp = ctx.createBiquadFilter();
    lp.type = "lowpass";
    lp.frequency.value = 3400; lp.Q.value = 0.7;
    // Slight mid honk
    const honk = ctx.createBiquadFilter();
    honk.type = "peaking";
    honk.frequency.value = 1800; honk.Q.value = 1.4;
    honk.gain.value = telAmt * 4;               // up to +4 dB
    // Wet/dry blend so partial values still feel "telephoned"
    const wet = ctx.createGain(); wet.gain.value = telAmt;
    const dry = ctx.createGain(); dry.gain.value = 1 - telAmt * 0.85;
    const sum = ctx.createGain(); sum.gain.value = 1;
    node.connect(dry); dry.connect(sum);
    node.connect(hp); hp.connect(lp); lp.connect(honk); honk.connect(wet); wet.connect(sum);
    node = sum;
  }

  // Pitch Wobble — vibrato via a short delay modulated by an LFO. Subtle at
  // low values (~5 cents); full strength (~25 cents) is a vintage chorus.
  const wobAmt = Math.max(0, Math.min(1, m.wobble || 0));
  if (wobAmt > 0.001) {
    const delay = ctx.createDelay(0.05);
    const base = 0.005 + wobAmt * 0.010;        // 5ms..15ms base delay
    const depth = 0.001 + wobAmt * 0.004;       // 1ms..5ms swing
    delay.delayTime.value = base;
    const lfo = ctx.createOscillator();
    lfo.frequency.value = 4.5 + wobAmt * 2;     // 4.5..6.5 Hz vibrato
    const lfoGain = ctx.createGain();
    lfoGain.gain.value = depth;
    lfo.connect(lfoGain); lfoGain.connect(delay.delayTime);
    lfo.start();
    node.connect(delay);
    node = delay;
  }

  // Stereo Width — Haas effect. Mono input → split into L/R with a tiny
  // delay on R, producing a wider, more present image. At 0 = mono; at 1 =
  // ~25ms offset (just below the Haas localization threshold).
  const widthAmt = Math.max(0, Math.min(1, m.width || 0));
  if (widthAmt > 0.001) {
    const splitter = ctx.createChannelSplitter(2);
    const merger = ctx.createChannelMerger(2);
    const delayR = ctx.createDelay(0.05);
    delayR.delayTime.value = 0.003 + widthAmt * 0.022;  // 3..25ms
    const gainL = ctx.createGain(); gainL.gain.value = 1;
    const gainR = ctx.createGain(); gainR.gain.value = 1;
    node.connect(splitter);
    splitter.connect(gainL, 0);
    splitter.connect(delayR, 0);                // mono source: pull ch0 for both
    delayR.connect(gainR);
    gainL.connect(merger, 0, 0);
    gainR.connect(merger, 0, 1);
    node = merger;
  }

  // Master gain (volume)
  const gain = ctx.createGain();
  gain.gain.value = clamp(m.volume ?? 1, 0, 4);
  node.connect(gain);
  node = gain;

  // Echo — slap-back delay. Distinct from reverb: short, discrete, low
  // feedback. Classic vocal doubling / radio-jingle effect.
  const echoAmt = Math.max(0, Math.min(1, m.echo || 0));
  if (echoAmt > 0.001) {
    const delay = ctx.createDelay(1.0);
    delay.delayTime.value = 0.07 + echoAmt * 0.18;      // 70..250ms
    const fb = ctx.createGain();
    fb.gain.value = 0.15 + echoAmt * 0.25;              // bounded feedback
    const wet = ctx.createGain();
    wet.gain.value = echoAmt * 0.5;
    node.connect(delay);
    delay.connect(fb); fb.connect(delay);               // recirculate
    delay.connect(wet);
    // Dry tee
    node.connect(ctx.destination);
    wet.connect(ctx.destination);
    // Reverb still wants to read from `node`; we keep it that way so the two
    // time-domain effects sum independently into destination.
  }

  // Reverb (feedback-delay) — wet/dry summed into destination directly.
  const reverbAmount = Math.max(0, Math.min(1, m.reverb || 0));
  if (reverbAmount > 0.001) {
    const delay = ctx.createDelay(1.0);
    delay.delayTime.value = 0.12 + reverbAmount * 0.18;
    const feedback = ctx.createGain();
    feedback.gain.value = 0.25 + reverbAmount * 0.35;
    const wet = ctx.createGain();
    wet.gain.value = reverbAmount * 0.55;
    // Only push dry to destination if Echo didn't already do it above
    // (avoid double-summing the dry signal which causes a +6 dB jump).
    if (echoAmt <= 0.001) node.connect(ctx.destination);
    node.connect(delay);
    delay.connect(feedback);
    feedback.connect(delay);
    delay.connect(wet);
    wet.connect(ctx.destination);
  } else if (echoAmt <= 0.001) {
    node.connect(ctx.destination);
  }
}


function clamp(n, lo, hi) {
  const x = parseFloat(n);
  if (Number.isNaN(x)) return 0;
  return Math.max(lo, Math.min(hi, x));
}


// Pre-computed tanh waveshaper curve. Float32Array sample points get
// linearly interpolated by the WaveShaperNode at runtime — `n` controls
// resolution. We use 2048 which is the WebAudio sweet spot for voice.
function _tanhCurve(drive, n) {
  const arr = new Float32Array(n);
  const k = drive;
  for (let i = 0; i < n; i++) {
    const x = (i * 2) / n - 1;  // map [0, n) → [-1, 1]
    arr[i] = Math.tanh(k * x) / Math.tanh(k);  // normalised so peak = ±1
  }
  return arr;
}

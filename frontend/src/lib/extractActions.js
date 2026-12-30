/**
 * JS port of the backend `extract_actions()` in sl_services.py.
 *
 * Used by the Sandbox transcript to render the persona's spoken dialogue
 * separately from her stage directions (so the operator can SEE actions like
 * "breathes heavily" even though the TTS engine doesn't say them aloud).
 *
 * Rules:
 *  - [META: ...]           → silently dropped
 *  - [anything else]       → action
 *  - (narration)           → action
 *  - *sigh* / *hmm* / etc. → kept inline (single-word vocalization)
 *  - *breathes heavily*    → action (multi-word, never voiced)
 */

// Mirrors VOCAL_KEYWORDS from sl_services.py — short single-word interjections.
const VOCAL_KEYWORDS = new Set([
  "sigh","sighs","chuckle","chuckles","laugh","laughs","giggle","giggles",
  "snicker","snickers","snort","snorts","scoff","scoffs","huff","huffs",
  "hum","hums","moan","moans","groan","groans","grunt","grunts","gasp",
  "gasps","yawn","yawns","cough","coughs","sob","sobs","sniff","sniffs",
  "snore","snores","whistle","whistles","click","clicks","tsk","tch","ah",
  "ahh","ahhh","oh","ohh","ohhh","uh","uhh","uhhh","um","umm","ummm",
  "mm","mmm","mmmm","hmm","hmmm","hmmmm","huh","ha","haha","hahaha",
  "heh","heheh","ehh","ow","oof","psh","pfft","shh","shhh","ssh","wow",
  "woah","whoa","yikes","ugh","ack","argh","phew","growl","growls",
  "purr","purrs","hiss","hisses","pause","beat",
]);

const META_RE  = /\[META:[^\]]*\]\s*/gi;
const BRACKET  = /\[[^\]\n]*\]/g;
const PAREN    = /\(([^()\n]+)\)/g;
const ASTERISK = /\*([^*\n]+)\*/g;
const MULTI_SP = /[ \t]{2,}/g;
const MULTI_NL = /\n{3,}/g;

function looksLikeOnomatopoeia(word) {
  if (!word || word.length > 8) return false;
  if (!/^[a-z]+$/i.test(word)) return false;
  const vowels = (word.match(/[aeiouy]/gi) || []).length;
  const consonants = word.length - vowels;
  return (vowels <= 1 && consonants >= 2) ||
         (consonants <= 1 && vowels >= 2) ||
         word.length <= 3;
}

function isVocalization(inner) {
  const words = inner.split(/\s+/).map((w) => w.replace(/[.,!?…\- ]/g, "").toLowerCase()).filter(Boolean);
  if (words.length !== 1) return false;
  return VOCAL_KEYWORDS.has(words[0]) || looksLikeOnomatopoeia(words[0]);
}

export default function extractActions(text) {
  if (!text) return { spoken: "", actions: [] };
  const actions = [];
  let out = text.replace(META_RE, "");

  out = out.replace(BRACKET, (m) => {
    const inner = m.slice(1, -1).trim();
    if (inner) actions.push(inner);
    return "";
  });

  out = out.replace(PAREN, (_, inner) => {
    const t = inner.trim();
    if (t) actions.push(t);
    return "";
  });

  out = out.replace(ASTERISK, (_, inner) => {
    const t = inner.trim();
    if (isVocalization(t)) return ` ${t} `;
    if (t) actions.push(t);
    return " ";
  });

  out = out.replace(MULTI_SP, " ").replace(MULTI_NL, "\n\n").trim();
  return { spoken: out, actions };
}

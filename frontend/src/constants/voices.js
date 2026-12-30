// Complete OpenAI gpt-4o-mini-tts voice roster (Feb 2026), tagged by perceived
// gender and the minimum tier required to select them.
//
//   gender: "male" | "female" | "neutral"
//   tier:   "free" | "studio"   (free → everyone, studio → Studio+ only)
//
// Free / Pro see 9 voices. Studio adds `ballad` + `verse` (the two newest /
// most expressive OpenAI voices).
export const VOICES = [
  { id: "alloy",   label: "Alloy",   desc: "Neutral, balanced",         gender: "neutral", tier: "free"   },
  { id: "ash",     label: "Ash",     desc: "Clear, articulate",         gender: "male",    tier: "free"   },
  { id: "coral",   label: "Coral",   desc: "Warm, friendly",            gender: "female",  tier: "free"   },
  { id: "echo",    label: "Echo",    desc: "Smooth, calm",              gender: "male",    tier: "free"   },
  { id: "fable",   label: "Fable",   desc: "Expressive, British",       gender: "male",    tier: "free"   },
  { id: "nova",    label: "Nova",    desc: "Energetic, upbeat",         gender: "female",  tier: "free"   },
  { id: "onyx",    label: "Onyx",    desc: "Deep, authoritative",       gender: "male",    tier: "free"   },
  { id: "sage",    label: "Sage",    desc: "Wise, measured",            gender: "female",  tier: "free"   },
  { id: "shimmer", label: "Shimmer", desc: "Bright, cheerful",          gender: "female",  tier: "free"   },
  { id: "ballad",  label: "Ballad",  desc: "Lyrical, theatrical",       gender: "male",    tier: "studio" },
  { id: "verse",   label: "Verse",   desc: "Poetic, contemplative",     gender: "neutral", tier: "studio" },
];

export const VOICE_GENDERS = [
  { id: "all",     label: "All"     },
  { id: "female",  label: "Female"  },
  { id: "male",    label: "Male"    },
  { id: "neutral", label: "Neutral" },
];

export function isVoiceLocked(voice, userTier) {
  if (!voice || voice.tier === "free") return false;
  // Studio-only voices are unlocked for studio + (any superset). 'pro' is NOT a superset.
  return userTier !== "studio";
}

export const CATEGORIES = [
  { id: "voice_actor", label: "Voice Actor" },
  { id: "ttrpg",       label: "TTRPG / NPC"  },
  { id: "corporate",   label: "Corporate Training" },
  { id: "custom",      label: "Custom" },
];

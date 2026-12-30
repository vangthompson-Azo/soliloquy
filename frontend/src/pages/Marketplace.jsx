import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../lib/api";
import { useAuth } from "../contexts/AuthContext";
import { ArrowRight, Star, TrendUp, Eye, EyeSlash, Heart, Skull, Planet, Sparkle, Coffee, SmileyWink, MaskSad, GraduationCap, ShieldWarning } from "@phosphor-icons/react";


// Canonical 8 genre tabs. `id` matches GENRE_KEYS on the backend.
const GENRE_TABS = [
  { id: "all", label: "All", Icon: Sparkle },
  { id: "romance", label: "Romance", Icon: Heart },
  { id: "horror", label: "Horror", Icon: Skull },
  { id: "scifi", label: "Sci-fi", Icon: Planet },
  { id: "fantasy", label: "Fantasy", Icon: Sparkle },
  { id: "slice_of_life", label: "Slice-of-life", Icon: Coffee },
  { id: "comedy", label: "Comedy", Icon: SmileyWink },
  { id: "drama", label: "Drama", Icon: MaskSad },
  { id: "educational", label: "Educational", Icon: GraduationCap },
];

// Legacy "use-case" filter — kept beneath the genre row so existing
// voice-actor / TTRPG / corporate cohorts can still drill down.
const CATEGORY_TABS = [
  { id: "all", label: "All use cases" },
  { id: "voice_actor", label: "Voice acting" },
  { id: "ttrpg", label: "TTRPG" },
  { id: "corporate", label: "Corporate" },
];

const SORTS = [
  { id: "trending", label: "Trending" },
  { id: "featured", label: "Featured" },
  { id: "new", label: "Newest" },
];


/** 18+ confirmation modal — fires when a user clicks the NSFW slice without
 *  prior `age_confirmed_18_plus`. Posts to /account/confirm-18plus on confirm.
 *  Returns 402 if the user isn't on Pro/Studio — we surface that explicitly.
 */
function AgeGateModal({ open, onConfirm, onCancel }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (!open) return null;
  const confirm = async () => {
    setBusy(true); setErr("");
    try {
      await api.post("/account/confirm-18plus", { over_18: true });
      onConfirm?.();
    } catch (e) {
      const detail = e?.response?.data?.detail;
      setErr(typeof detail === "string" ? detail : "Unable to confirm. Try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div
      data-testid="marketplace-age-gate"
      className="fixed inset-0 z-[110] flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm"
      onClick={(e) => { if (e.target === e.currentTarget) onCancel?.(); }}
    >
      <div className="cockpit-card max-w-md w-full p-6 border-2 border-[#FF3B30]" style={{ background: "#070707" }}>
        <p className="overline text-[#FF3B30] mb-2 inline-flex items-center gap-2">
          <ShieldWarning size={12} weight="bold" /> // Mature content gate
        </p>
        <h2 className="font-display font-black tracking-tighter text-2xl mb-3">
          You must be 18+ to enter the NSFW marketplace.
        </h2>
        <p className="text-sm text-[#cccccc] leading-relaxed mb-4">
          NSFW personas may include adult themes between fictional adult characters. Soliloquy never allows sexual content involving minors &mdash; Mr.&nbsp;Royce enforces this on every turn.
        </p>
        <p className="text-xs text-[#a0a0a0] leading-relaxed mb-5">
          Browsing the NSFW slice requires <strong className="text-white">Pro</strong> or <strong className="text-white">Studio</strong> subscription <strong className="text-white">AND</strong> 18+ confirmation. Continuing means you affirm you are at least 18 years old and accept Soliloquy&rsquo;s AI Disclaimer + Terms.
        </p>
        {err && <p className="text-xs text-[#FF3B30] mb-3" data-testid="age-gate-error">{err}</p>}
        <div className="flex gap-2 flex-wrap">
          <button
            type="button"
            onClick={confirm}
            disabled={busy}
            data-testid="age-gate-confirm"
            className="btn-primary text-xs disabled:opacity-50"
          >
            {busy ? "Confirming…" : "I'm 18+ and accept"}
          </button>
          <button
            type="button"
            onClick={onCancel}
            data-testid="age-gate-cancel"
            className="btn-secondary text-xs"
          >
            Back to safe content
          </button>
        </div>
      </div>
    </div>
  );
}


export default function Marketplace() {
  const { user, loading: authLoading, refresh: refreshAuth } = useAuth();
  const navigate = useNavigate();
  const [personas, setPersonas] = useState([]);
  const [loading, setLoading] = useState(true);
  const [genre, setGenre] = useState("all");
  const [category, setCategory] = useState("all");
  const [sort, setSort] = useState("trending");
  const [nsfw, setNsfw] = useState(false);
  const [nsfwAllowed, setNsfwAllowed] = useState(false);
  const [query, setQuery] = useState("");
  const [ageGate, setAgeGate] = useState(false);

  useEffect(() => {
    if (authLoading) return;
    if (!user) {
      navigate("/auth?mode=login&next=/discover");
      return;
    }
    setLoading(true);
    const params = new URLSearchParams();
    params.set("sort", sort);
    if (genre !== "all") params.set("genre", genre);
    if (nsfw) params.set("nsfw", "true");
    api
      .get(`/marketplace?${params.toString()}`)
      .then((r) => {
        setPersonas(r.data.personas || []);
        setNsfwAllowed(!!r.data.nsfw_allowed);
      })
      .finally(() => setLoading(false));
  }, [authLoading, user, sort, genre, nsfw, navigate]);

  const tryToggleNsfw = () => {
    if (nsfw) {
      // Turning off NSFW — never needs the gate.
      setNsfw(false);
      return;
    }
    if (nsfwAllowed) {
      setNsfw(true);
      return;
    }
    // Need confirmation (may also 402 if user isn't on Pro/Studio).
    setAgeGate(true);
  };

  const onAgeConfirmed = async () => {
    setAgeGate(false);
    setNsfw(true);
    setNsfwAllowed(true);
    try { await refreshAuth?.(); } catch { /* ignore */ }
  };

  const filtered = useMemo(() => {
    let list = personas;
    if (category !== "all") list = list.filter((p) => p.category === category);
    if (query.trim()) {
      const q = query.toLowerCase();
      list = list.filter((p) => p.name.toLowerCase().includes(q) || p.archetype.toLowerCase().includes(q));
    }
    return list;
  }, [personas, category, query]);

  return (
    <div className="min-h-screen bg-[#050505] text-[#f0f0f0]" data-testid="marketplace-page">
      <header className="border-b border-[#222] px-6 md:px-12 py-4 flex items-center justify-between">
        <Link to="/" className="flex items-center gap-3">
          <img src="/logo-full.png" alt="Soliloquy" className="h-14 w-auto" />
        </Link>
        <Link to="/app/library" className="btn-secondary">My library</Link>
      </header>

      <section className="px-6 md:px-12 py-16">
        <p className="overline text-[#00E5FF] mb-3">// Marketplace</p>
        <h1 className="font-display font-black tracking-tighter text-5xl md:text-7xl">
          Browse every<br /><span className="text-[#555]">shared persona.</span>
        </h1>
        <p className="text-[#a0a0a0] mt-4 max-w-2xl">
          Click any character to preview &mdash; clone it into your library and speak with them.
        </p>

        {/* SFW / NSFW slice switch */}
        <div className="mt-8 flex flex-wrap items-center gap-2" data-testid="marketplace-sfw-nsfw-row">
          <button
            type="button"
            onClick={() => setNsfw(false)}
            data-testid="marketplace-tab-sfw"
            className={`overline px-4 py-2.5 border inline-flex items-center gap-2 ${!nsfw ? "border-[#00E5FF] text-white bg-[#00E5FF0a]" : "border-[#222] text-[#a0a0a0] hover:text-white"}`}
          >
            <Eye size={12} weight="bold" /> SFW
          </button>
          <button
            type="button"
            onClick={tryToggleNsfw}
            data-testid="marketplace-tab-nsfw"
            className={`overline px-4 py-2.5 border inline-flex items-center gap-2 ${nsfw ? "border-[#FF3B30] text-white bg-[#FF3B300a]" : "border-[#222] text-[#a0a0a0] hover:text-white"}`}
          >
            <EyeSlash size={12} weight="bold" /> NSFW {!nsfwAllowed && <span className="text-[#FF3B30] text-[10px]">· 18+ required</span>}
          </button>
          {nsfw && (
            <p className="text-[10px] text-[#a0a0a0] uppercase tracking-wider ml-2">
              // Adult-only content. Fictional adults only. Royce enforces minors-rule.
            </p>
          )}
        </div>

        {/* Genre row (8 tabs) */}
        <div className="mt-4 flex flex-wrap gap-1" data-testid="marketplace-genres-row">
          {GENRE_TABS.map((g) => {
            const Icon = g.Icon;
            const active = genre === g.id;
            return (
              <button
                key={g.id}
                type="button"
                onClick={() => setGenre(g.id)}
                data-testid={`marketplace-genre-${g.id}`}
                className={`overline px-3 py-2 border inline-flex items-center gap-1.5 text-xs ${active ? "border-[#00E5FF] text-white bg-[#00E5FF0a]" : "border-[#222] text-[#a0a0a0] hover:text-white"}`}
              >
                <Icon size={11} weight={active ? "fill" : "bold"} />
                {g.label}
              </button>
            );
          })}
        </div>

        {/* Search / sort / legacy category */}
        <div className="mt-6 flex gap-2 flex-wrap items-center">
          <input data-testid="marketplace-search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by name or archetype…" className="cockpit-input max-w-md flex-1" />
          <select data-testid="marketplace-sort" value={sort} onChange={(e) => setSort(e.target.value)} className="cockpit-input md:max-w-[180px]">
            {SORTS.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
          <select data-testid="marketplace-category" value={category} onChange={(e) => setCategory(e.target.value)} className="cockpit-input md:max-w-[180px]">
            {CATEGORY_TABS.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
        </div>

        <div className="mt-10 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-1">
          {loading ? (
            <p className="overline text-[#555]">Loading…</p>
          ) : filtered.length === 0 ? (
            nsfw ? (
              <div
                data-testid="marketplace-empty-nsfw"
                className="md:col-span-3 border border-dashed border-[#FF3B3055] p-10 text-center"
              >
                <p className="overline text-[#FF3B30] mb-2">// NSFW slice · empty</p>
                <p className="font-display text-2xl tracking-tighter mb-1">No mature personas here yet.</p>
                <p className="text-[#a0a0a0] text-sm">
                  The NSFW marketplace seeds with community submissions. Be the first &mdash; tag your persona &lsquo;18+&rsquo; in the editor and share it.
                </p>
              </div>
            ) : (
              <p className="overline text-[#555]" data-testid="marketplace-empty">No personas match this filter yet.</p>
            )
          ) : (
            filtered.map((p, i) => (
              <Link to={`/p/${p.id}`} key={p.id} data-testid={`marketplace-card-${p.id}`} className="cockpit-card p-6 flex flex-col hover:border-[#00E5FF] transition-colors">
                {p.avatar_url && (
                  <div className="mb-4 -mx-6 -mt-6 aspect-square overflow-hidden bg-[#0a0a0a] border-b border-[#1a1a1a]">
                    <img
                      src={p.avatar_url}
                      alt={p.name}
                      className="w-full h-full object-cover"
                      loading="lazy"
                      data-testid={`marketplace-avatar-${p.id}`}
                    />
                  </div>
                )}
                <div className="flex items-start justify-between mb-3">
                  <span className="overline text-[#555]">/ {String(i + 1).padStart(2, "0")}</span>
                  <div className="flex items-center gap-2 flex-wrap justify-end">
                    {p.is_nsfw && (
                      <span data-testid={`marketplace-nsfw-${p.id}`} className="overline text-[#FF3B30] border border-[#FF3B3055] px-1.5 py-0.5 inline-flex items-center gap-1">
                        18+
                      </span>
                    )}
                    {p.genre && (
                      <span className="overline text-[#a0a0a0] border border-[#222] px-1.5 py-0.5">
                        {(GENRE_TABS.find((g) => g.id === p.genre)?.label || p.genre).toUpperCase()}
                      </span>
                    )}
                    {p.featured && (
                      <span data-testid={`marketplace-featured-${p.id}`} className="overline text-[#FFCC00] inline-flex items-center gap-1">
                        <Star size={11} weight="fill" /> FEATURED
                      </span>
                    )}
                    <span className="overline">{p.is_starter ? "STARTER" : "COMMUNITY"}</span>
                  </div>
                </div>
                <h3 className="font-display text-2xl tracking-tighter">{p.name}</h3>
                <p className="text-[#a0a0a0] text-sm mb-3">{p.archetype}</p>
                <p className="text-[#a0a0a0] text-xs leading-relaxed line-clamp-3 mb-4">
                  <span className="overline text-[#555]">Objective · </span>{p.objective}
                </p>
                <div className="mt-auto flex items-center justify-between">
                  <span className="overline text-[#555] inline-flex items-center gap-1">
                    <TrendUp size={12} /> {p.clone_count || 0} clones
                  </span>
                  <span className="overline text-[#00E5FF] inline-flex items-center gap-2">
                    Preview <ArrowRight size={12} weight="bold" />
                  </span>
                </div>
              </Link>
            ))
          )}
        </div>
      </section>

      <AgeGateModal
        open={ageGate}
        onConfirm={onAgeConfirmed}
        onCancel={() => setAgeGate(false)}
      />
    </div>
  );
}

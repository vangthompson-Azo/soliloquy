import React, { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "../lib/api";
import { toast } from "sonner";
import { Pencil, Trash, Play, Plus, Share, Copy } from "@phosphor-icons/react";
import { CATEGORIES } from "../constants/voices";
import { useAuth } from "../contexts/AuthContext";

const TABS = [
  { id: "all", label: "All" },
  { id: "mine", label: "Mine" },
  { id: "voice_actor", label: "Voice Acting" },
  { id: "ttrpg", label: "TTRPG" },
  { id: "corporate", label: "Corporate" },
];

export default function Library() {
  const [personas, setPersonas] = useState([]);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState("all");
  const [launching, setLaunching] = useState(null);
  const [shareModal, setShareModal] = useState(null); // { personaId, url }
  const navigate = useNavigate();
  const { user } = useAuth();

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/personas");
      setPersonas(data);
    } catch (e) {
      toast.error("Failed to load personas");
    } finally {
      setLoading(false);
    }
  };

  // Refetch whenever the authed user resolves/changes. Handles the first-login
  // race where the user state arrives the same render as the mount.
  useEffect(() => {
    if (!user?.id) return;
    load();
  }, [user?.id]);

  const filtered = useMemo(() => {
    if (tab === "all") return personas;
    if (tab === "mine") return personas.filter((p) => !p.is_starter);
    return personas.filter((p) => p.category === tab);
  }, [personas, tab]);

  const launch = async (persona) => {
    setLaunching(persona.id);
    try {
      const { data } = await api.post("/sessions", { persona_id: persona.id });
      navigate(`/app/sandbox/${data.id}`);
    } catch (e) {
      toast.error("Could not start session");
    } finally {
      setLaunching(null);
    }
  };

  const remove = async (persona) => {
    if (!window.confirm(`Delete "${persona.name}"?`)) return;
    try {
      await api.delete(`/personas/${persona.id}`);
      setPersonas((ps) => ps.filter((p) => p.id !== persona.id));
      toast.success("Persona deleted");
    } catch (e) {
      toast.error("Delete failed");
    }
  };

  const sharePersona = async (persona) => {
    try {
      await api.post(`/personas/${persona.id}/share`);
      const url = `${window.location.origin}/p/${persona.id}`;
      setShareModal({ personaId: persona.id, url });
    } catch (e) {
      toast.error("Could not share persona");
    }
  };

  return (
    <div className="p-6 md:p-10" data-testid="library-page">
      <div className="flex items-end justify-between flex-wrap gap-4 mb-10">
        <div>
          <p className="overline mb-3">// Library</p>
          <h1 className="font-display font-black tracking-tighter text-5xl md:text-6xl">Persona library</h1>
          <p className="text-[#a0a0a0] mt-3 max-w-xl">
            Curated starter personas plus everything you&apos;ve forged. Launch a session in one click.
          </p>
        </div>
        <button
          data-testid="library-new-btn"
          onClick={() => navigate("/app/persona/new")}
          className="btn-primary inline-flex items-center gap-2"
        >
          <Plus size={14} weight="bold" /> Forge persona
        </button>
      </div>

      <div className="flex gap-1 mb-8 border-b border-[#222] overflow-x-auto" data-testid="library-tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            data-testid={`library-tab-${t.id}`}
            onClick={() => setTab(t.id)}
            className={`overline px-5 py-3 border-b-2 -mb-px transition-colors ${
              tab === t.id ? "text-white border-[#00E5FF]" : "text-[#a0a0a0] border-transparent hover:text-white"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {loading ? (
        <p className="overline text-[#555]">Loading personas…</p>
      ) : filtered.length === 0 ? (
        <div className="cockpit-card p-12 text-center">
          <p className="overline text-[#555] mb-3">// Empty channel</p>
          <p className="font-display text-2xl mb-4">No personas here yet.</p>
          <button onClick={() => navigate("/app/persona/new")} className="btn-primary">
            Forge your first
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-1">
          {filtered.map((p, i) => (
            <article key={p.id} data-testid={`persona-card-${p.id}`} className="cockpit-card p-6 flex flex-col">
              <div className="flex items-start justify-between mb-4">
                <span className="overline text-[#555]">/ {String(i + 1).padStart(2, "0")}</span>
                <span className="overline">{p.is_starter ? "STARTER" : "CUSTOM"}</span>
              </div>
              <div className="flex items-start gap-3 mb-3">
                {p.avatar_url ? (
                  <img src={p.avatar_url} alt="" className="w-14 h-14 object-cover border border-[#222] shrink-0" />
                ) : (
                  <div className="w-14 h-14 border border-[#222] bg-[#0a0a0a] shrink-0" />
                )}
                <div className="min-w-0">
                  <h3 className="font-display text-2xl tracking-tighter mb-1 truncate">{p.name}</h3>
                  <p className="text-[#a0a0a0] text-sm">{p.archetype}</p>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-1 my-3 text-xs">
                <div className="border border-[#222] p-3">
                  <p className="overline text-[#555] mb-1">Voice</p>
                  <p className="font-display tracking-tight">{p.voice.toUpperCase()}</p>
                </div>
                <div className="border border-[#222] p-3">
                  <p className="overline text-[#555] mb-1">Category</p>
                  <p className="font-display tracking-tight">
                    {CATEGORIES.find((c) => c.id === p.category)?.label || "—"}
                  </p>
                </div>
              </div>

              <p className="text-[#a0a0a0] text-xs leading-relaxed mt-2 mb-6 line-clamp-3">
                <span className="overline text-[#555]">Objective · </span>
                {p.objective}
              </p>

              <div className="mt-auto flex items-center gap-1">
                <button
                  data-testid={`persona-launch-${p.id}`}
                  onClick={() => launch(p)}
                  disabled={launching === p.id}
                  className="btn-primary flex-1 inline-flex items-center justify-center gap-2"
                >
                  <Play size={14} weight="fill" /> {launching === p.id ? "Booting…" : "Speak"}
                </button>
                {!p.is_starter && (
                  <>
                    <button
                      data-testid={`persona-share-${p.id}`}
                      onClick={() => sharePersona(p)}
                      className="btn-secondary px-3"
                      title="Share"
                    >
                      <Share size={14} />
                    </button>
                    <button
                      data-testid={`persona-edit-${p.id}`}
                      onClick={() => navigate(`/app/persona/${p.id}/edit`)}
                      className="btn-secondary px-3"
                      title="Edit"
                    >
                      <Pencil size={14} />
                    </button>
                    <button
                      data-testid={`persona-delete-${p.id}`}
                      onClick={() => remove(p)}
                      className="btn-secondary px-3"
                      title="Delete"
                    >
                      <Trash size={14} />
                    </button>
                  </>
                )}
              </div>
            </article>
          ))}
        </div>
      )}

      {shareModal && (
        <div
          className="fixed inset-0 bg-black/80 flex items-center justify-center z-50 px-4"
          onClick={() => setShareModal(null)}
          data-testid="share-modal"
        >
          <div onClick={(e) => e.stopPropagation()} className="cockpit-card p-8 max-w-lg w-full">
            <p className="overline text-[#00E5FF] mb-3">// Share persona</p>
            <h3 className="font-display text-2xl tracking-tight mb-4">Public link generated</h3>
            <p className="text-[#a0a0a0] text-sm mb-4">
              Anyone with this link can preview the persona and clone it into their own library.
            </p>
            <div className="flex items-center gap-2">
              <code className="cockpit-input text-[#00E5FF] text-xs break-all" data-testid="share-modal-url">
                {shareModal.url}
              </code>
              <button
                data-testid="share-modal-copy-btn"
                onClick={() => {
                  navigator.clipboard.writeText(shareModal.url);
                  toast.success("Link copied");
                }}
                className="btn-secondary inline-flex items-center gap-2 whitespace-nowrap"
              >
                <Copy size={14} /> Copy
              </button>
            </div>
            <div className="flex items-center justify-end gap-2 mt-6">
              <button
                onClick={() => setShareModal(null)}
                data-testid="share-modal-close-btn"
                className="btn-secondary"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

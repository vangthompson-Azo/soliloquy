import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "../lib/api";
import { toast } from "sonner";
import { useAuth } from "../contexts/AuthContext";
import { ArrowRight, Play } from "@phosphor-icons/react";

export default function PersonaPublic() {
  const { id } = useParams();
  const [persona, setPersona] = useState(null);
  const [loading, setLoading] = useState(true);
  const [cloning, setCloning] = useState(false);
  const { user } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    api
      .get(`/public/personas/${id}`)
      .then((r) => setPersona(r.data))
      .catch(() => setPersona(null))
      .finally(() => setLoading(false));
  }, [id]);

  const cloneAndPlay = async () => {
    if (!user) {
      navigate(`/auth?mode=register&next=/p/${id}`);
      return;
    }
    setCloning(true);
    try {
      const { data: cloned } = await api.post(`/personas/clone/${id}`);
      const { data: session } = await api.post("/sessions", { persona_id: cloned.id });
      navigate(`/app/sandbox/${session.id}`);
    } catch (e) {
      toast.error("Could not start session");
    } finally {
      setCloning(false);
    }
  };

  if (loading) {
    return <div className="min-h-screen flex items-center justify-center overline text-[#555]">Loading…</div>;
  }

  if (!persona) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center text-center px-6" data-testid="public-persona-missing">
        <p className="overline text-[#555] mb-4">// 404</p>
        <h1 className="font-display font-black tracking-tighter text-5xl">Persona not found</h1>
        <p className="text-[#a0a0a0] mt-3 max-w-md">This persona may have been unshared or never existed.</p>
        <Link to="/" className="btn-primary mt-8">Back to surface</Link>
      </div>
    );
  }

  return (
    <div className="min-h-screen px-6 md:px-12 py-12 max-w-5xl mx-auto" data-testid="public-persona-page">
      <Link to="/" className="overline text-[#a0a0a0] hover:text-white inline-flex items-center gap-2 mb-10">
        ← Soliloquy
      </Link>
      <p className="overline mb-3 text-[#00E5FF]">// Shared persona</p>
      <h1 className="font-display font-black tracking-tighter text-5xl md:text-7xl" data-testid="public-persona-name">
        {persona.name}
      </h1>
      <p className="text-[#a0a0a0] mt-3 text-lg">{persona.archetype}</p>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-1 mt-10">
        <div className="cockpit-card p-6">
          <p className="overline text-[#555] mb-2">Voice</p>
          <p className="font-display text-2xl">{persona.voice.toUpperCase()}</p>
        </div>
        <div className="cockpit-card p-6">
          <p className="overline text-[#555] mb-2">Style</p>
          <p className="font-display text-lg">{persona.style || "—"}</p>
        </div>
        <div className="cockpit-card p-6">
          <p className="overline text-[#555] mb-2">Category</p>
          <p className="font-display text-lg">{persona.category}</p>
        </div>
      </div>

      <div className="cockpit-card p-8 mt-1">
        <p className="overline text-[#555] mb-3">// Objective</p>
        <p className="text-[#f0f0f0] leading-relaxed">{persona.objective}</p>
      </div>

      {persona.backstory && (
        <div className="cockpit-card p-8 mt-1">
          <p className="overline text-[#555] mb-3">// Backstory</p>
          <p className="text-[#a0a0a0] leading-relaxed">{persona.backstory}</p>
        </div>
      )}

      <div className="mt-12 flex items-center gap-3 flex-wrap">
        <button onClick={cloneAndPlay} disabled={cloning} data-testid="public-persona-launch-btn" className="btn-primary inline-flex items-center gap-3 px-8 py-4">
          <Play size={16} weight="fill" /> {cloning ? "Booting…" : user ? "Speak with them" : "Sign in & speak"}
          <ArrowRight size={14} weight="bold" />
        </button>
        {!user && (
          <Link to={`/auth?mode=register&next=/p/${id}`} data-testid="public-persona-signup-link" className="btn-secondary">
            New here? Create account
          </Link>
        )}
      </div>
    </div>
  );
}

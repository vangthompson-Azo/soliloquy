import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "../lib/api";
import { toast } from "sonner";
import { Trash, Play } from "@phosphor-icons/react";

export default function Sessions() {
  const [sessions, setSessions] = useState([]);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/sessions");
      setSessions(data);
    } catch (e) {
      toast.error("Could not load sessions");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const remove = async (id) => {
    if (!window.confirm("Delete this session and all its messages?")) return;
    try {
      await api.delete(`/sessions/${id}`);
      setSessions((s) => s.filter((x) => x.id !== id));
      toast.success("Session deleted");
    } catch (e) {
      toast.error("Delete failed");
    }
  };

  return (
    <div className="p-6 md:p-10" data-testid="sessions-page">
      <p className="overline mb-3">// Sessions</p>
      <h1 className="font-display font-black tracking-tighter text-5xl mb-10">Session log</h1>

      {loading ? (
        <p className="overline text-[#555]">Loading…</p>
      ) : sessions.length === 0 ? (
        <div className="cockpit-card p-12 text-center">
          <p className="overline text-[#555] mb-3">// Empty log</p>
          <p className="font-display text-2xl mb-4">No sessions logged yet.</p>
          <button onClick={() => navigate("/app/library")} className="btn-primary">
            Browse personas
          </button>
        </div>
      ) : (
        <div className="grid gap-1">
          {sessions.map((s) => (
            <div key={s.id} className="cockpit-card p-6 flex items-center justify-between gap-4" data-testid={`session-row-${s.id}`}>
              <div className="min-w-0">
                <p className="overline text-[#555]">// {new Date(s.last_active).toLocaleString()}</p>
                <p className="font-display text-2xl tracking-tight truncate">
                  {s.persona_snapshot?.name || "—"}
                </p>
                <p className="text-[#a0a0a0] text-xs truncate">
                  {s.persona_snapshot?.archetype} · {s.turn_count} turns
                </p>
              </div>
              <div className="flex items-center gap-1">
                <button data-testid={`session-resume-${s.id}`} onClick={() => navigate(`/app/sandbox/${s.id}`)} className="btn-primary inline-flex items-center gap-2">
                  <Play size={14} weight="fill" /> Resume
                </button>
                <button data-testid={`session-delete-${s.id}`} onClick={() => remove(s.id)} className="btn-secondary px-3">
                  <Trash size={14} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

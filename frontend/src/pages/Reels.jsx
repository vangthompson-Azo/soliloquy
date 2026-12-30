import React, { useEffect, useState } from "react";
import api from "../lib/api";
import { toast } from "sonner";
import { DownloadSimple, Trash, Plus, MusicNotes } from "@phosphor-icons/react";
import { renderWithMixerFx } from "../lib/audioRender";

export default function Reels() {
  const [reels, setReels] = useState([]);
  const [loading, setLoading] = useState(true);
  const [newTitle, setNewTitle] = useState("");
  const [creating, setCreating] = useState(false);
  const [paywalled, setPaywalled] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/reels");
      setReels(data);
    } catch (e) {
      if (e?.response?.status === 402) setPaywalled(true);
      else toast.error("Failed to load reels");
    } finally { setLoading(false); }
  };
  useEffect(() => { load(); }, []);

  const create = async (e) => {
    e?.preventDefault?.();
    if (!newTitle.trim()) return;
    setCreating(true);
    try {
      await api.post("/reels", { title: newTitle.trim() });
      setNewTitle("");
      load();
      toast.success("Reel created");
    } catch (e) {
      if (e?.response?.status === 402) setPaywalled(true);
      else toast.error("Could not create reel");
    } finally { setCreating(false); }
  };

  const remove = async (id) => {
    if (!window.confirm("Delete this reel? (Saved messages stay in sessions.)")) return;
    try {
      await api.delete(`/reels/${id}`);
      setReels((r) => r.filter((x) => x.id !== id));
    } catch { toast.error("Delete failed"); }
  };

  const download = async (reel) => {
    const toastId = toast.loading("Rendering reel with persona FX…");
    try {
      // Pull the persona's mixer settings + the raw stitched MP3 in parallel.
      // The mixer call is cheap (single Mongo lookup) so this adds ~50ms.
      const [{ data: mixerInfo }, { data: rawBlob }] = await Promise.all([
        api.get(`/reels/${reel.id}/mixer`).catch(() => ({ data: { mixer: {} } })),
        api.get(`/reels/${reel.id}/download`, { responseType: "blob" }),
      ]);
      // Bake the persona's pitch / reverb / EQ / telephone / distortion / echo /
      // wobble into the MP3 via OfflineAudioContext + @breezystack/lamejs.
      // When the persona has no mixer FX the render is short-circuited inside
      // `renderWithMixerFx` and the raw blob comes back unchanged.
      const finalBlob = await renderWithMixerFx(rawBlob, mixerInfo?.mixer || {});
      const url = URL.createObjectURL(finalBlob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${reel.title}.mp3`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success("Reel downloaded with FX baked in", { id: toastId });
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Download failed", { id: toastId });
    }
  };

  if (paywalled) {
    return (
      <div className="p-6 md:p-10 max-w-3xl" data-testid="reels-paywall">
        <p className="overline mb-3">// Reels</p>
        <h1 className="font-display font-black tracking-tighter text-5xl mb-6">My Audio Reels</h1>
        <div className="cockpit-card p-8">
          <p className="overline text-[#FFCC00] mb-3">// Pro / Studio feature</p>
          <p className="text-[#a0a0a0] mb-6">Stitch your favourite assistant audio clips into downloadable MP3 reels — perfect for voice-acting demo reels, podcast inserts, or saving the best moments of a session.</p>
          <a href="/app/settings" className="btn-primary inline-block">Upgrade to unlock</a>
        </div>
      </div>
    );
  }

  return (
    <div className="p-6 md:p-10" data-testid="reels-page">
      <p className="overline mb-3">// Reels</p>
      <h1 className="font-display font-black tracking-tighter text-5xl mb-3">My Audio Reels</h1>
      <p className="text-[#a0a0a0] mb-8 max-w-2xl">
        Stitched MP3s of your favourite assistant moments. Star messages in any session transcript with ★ Save to Reel.
      </p>

      <form onSubmit={create} className="cockpit-card p-6 mb-1 flex items-center gap-1">
        <input data-testid="reel-title-input" className="cockpit-input flex-1" placeholder="Reel title (e.g., Detective Demo 2026)" value={newTitle} onChange={(e) => setNewTitle(e.target.value)} required />
        <button disabled={creating || !newTitle.trim()} data-testid="reel-create-btn" type="submit" className="btn-primary inline-flex items-center gap-2 whitespace-nowrap">
          <Plus size={14} weight="bold" /> {creating ? "Creating…" : "Create reel"}
        </button>
      </form>

      {loading ? (
        <p className="overline text-[#555]">Loading…</p>
      ) : reels.length === 0 ? (
        <div className="cockpit-card p-12 text-center mt-1">
          <MusicNotes size={36} className="text-[#555] mx-auto mb-4" />
          <p className="font-display text-2xl mb-2">No reels yet.</p>
          <p className="text-[#a0a0a0] text-sm">Create one above, then go to any session transcript and tap ★ Save to Reel on a message.</p>
        </div>
      ) : (
        <div className="grid gap-1">
          {reels.map((r) => (
            <div key={r.id} className="cockpit-card p-6 flex items-center justify-between gap-4" data-testid={`reel-row-${r.id}`}>
              <div className="min-w-0">
                <p className="overline text-[#555]">// {new Date(r.created_at).toLocaleDateString()}</p>
                <p className="font-display text-2xl tracking-tight truncate">{r.title}</p>
                <p className="text-[#a0a0a0] text-xs">{r.message_ids.length} clip{r.message_ids.length === 1 ? "" : "s"}</p>
              </div>
              <div className="flex items-center gap-1">
                <button data-testid={`reel-download-${r.id}`} onClick={() => download(r)} disabled={!r.message_ids.length} className="btn-primary inline-flex items-center gap-2">
                  <DownloadSimple size={14} weight="bold" /> MP3
                </button>
                <button data-testid={`reel-delete-${r.id}`} onClick={() => remove(r.id)} className="btn-secondary px-3"><Trash size={14} /></button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

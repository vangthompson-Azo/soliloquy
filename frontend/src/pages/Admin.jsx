import React, { useEffect, useMemo, useState } from "react";
import api from "../lib/api";
import { useAuth } from "../contexts/AuthContext";
import { toast } from "sonner";
import {
  MagnifyingGlass, ShieldCheck, Crown, Prohibit, ArrowCounterClockwise,
  ChartBar, Megaphone, Trash, Plus, ShieldWarning, CheckCircle, EnvelopeSimple,
  MusicNotes, UploadSimple, Eye, EyeSlash,
} from "@phosphor-icons/react";


function MetricTile({ label, value, accent = "text-white", testid }) {
  return (
    <div className="cockpit-card p-5" data-testid={testid}>
      <p className="overline text-[#555] mb-2">{label}</p>
      <p className={`font-display text-3xl tracking-tighter ${accent}`}>{value}</p>
    </div>
  );
}


/**
 * Security posture snapshot. Renders three groups:
 *   1. Rollup pill (ok / attention / high / critical) — colour reflects the
 *      worst open item.
 *   2. Open hardening list — anything the live drift check flagged (empty
 *      when everything is green).
 *   3. Remediated findings — chronology of what we shipped, so an operator
 *      audit trail is one click away.
 *   4. Hard invariants — safety guarantees that MUST always be enforced.
 * Collapsed by default when rollup is "ok" so the dashboard stays quiet
 * when nothing needs attention.
 */
function SecurityPostureCard({ posture, collapsed, onToggle }) {
  const rollup = posture?.rollup || "ok";
  const rollupMeta = {
    ok:        { label: "All green",  ring: "border-[#00FF7F]",  dot: "bg-[#00FF7F]",  overline: "text-[#00FF7F]" },
    attention: { label: "Attention",  ring: "border-[#FFCC00]",  dot: "bg-[#FFCC00]",  overline: "text-[#FFCC00]" },
    high:      { label: "High risk",  ring: "border-[#FF7A00]",  dot: "bg-[#FF7A00]",  overline: "text-[#FF7A00]" },
    critical:  { label: "Critical",   ring: "border-[#FF3B30]",  dot: "bg-[#FF3B30]",  overline: "text-[#FF3B30]" },
  }[rollup] || { label: "Unknown", ring: "border-[#555]", dot: "bg-[#555]", overline: "text-[#a0a0a0]" };

  return (
    <section
      className={`cockpit-card p-5 mb-10 border ${rollupMeta.ring}`}
      data-testid="admin-security-posture"
    >
      <button
        type="button"
        onClick={onToggle}
        data-testid="admin-security-posture-toggle"
        className="w-full flex items-center justify-between gap-3 text-left"
      >
        <div className="flex items-center gap-3 min-w-0">
          <span className={`inline-block w-2 h-2 rounded-full ${rollupMeta.dot}`} aria-hidden />
          <p className={`overline ${rollupMeta.overline}`}>// Security posture</p>
          <p className="font-display text-lg tracking-tighter">{rollupMeta.label}</p>
          {posture.open_hardening?.length > 0 && (
            <span
              className="text-[10px] font-mono uppercase tracking-[0.16em] text-[#FFCC00] border border-[#FFCC0044] px-2 py-0.5 rounded-full"
              data-testid="admin-security-open-count"
            >
              {posture.open_hardening.length} open
            </span>
          )}
        </div>
        <span className="text-[#a0a0a0] text-xs font-mono">{collapsed ? "expand" : "collapse"}</span>
      </button>

      {!collapsed && (
        <div className="mt-5 grid md:grid-cols-3 gap-4">
          {/* Open items */}
          <div data-testid="admin-security-open-hardening">
            <p className="overline text-[#FFCC00] mb-2">// Open hardening</p>
            {(!posture.open_hardening || posture.open_hardening.length === 0) ? (
              <p className="text-xs text-[#a0a0a0] font-mono">Nothing flagged — nice.</p>
            ) : (
              <ul className="space-y-2">
                {posture.open_hardening.map((item) => (
                  <li key={item.id} className="text-xs">
                    <p className="font-mono text-[#FFCC00]">{item.title}</p>
                    <p className="text-[#a0a0a0] mt-1">{item.detail}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Remediated */}
          <div data-testid="admin-security-remediated">
            <p className="overline text-[#00FF7F] mb-2">// Remediated</p>
            <ul className="space-y-2">
              {(posture.remediated_findings || []).map((item) => (
                <li key={item.id} className="text-xs">
                  <p className="font-mono text-[#00FF7F]">
                    {item.id} · {item.title}
                  </p>
                  <p className="text-[#a0a0a0] mt-1">{item.detail}</p>
                </li>
              ))}
            </ul>
          </div>

          {/* Hard invariants */}
          <div data-testid="admin-security-invariants">
            <p className="overline text-[#00E5FF] mb-2">// Hard invariants</p>
            <ul className="space-y-2">
              {(posture.hard_invariants || []).map((inv) => (
                <li key={inv.id} className="text-xs flex items-start gap-2">
                  <span
                    className={`inline-block w-1.5 h-1.5 rounded-full mt-1.5 shrink-0 ${
                      inv.status === "enforced" ? "bg-[#00FF7F]" : "bg-[#FF3B30]"
                    }`}
                    aria-hidden
                  />
                  <div>
                    <p className="font-mono text-white">{inv.title}</p>
                    <p className="text-[#a0a0a0] mt-1">{inv.detail}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}



/**
 * Live presence indicator. We treat `last_seen_at` within the last
 * ONLINE_THRESHOLD_MIN as "logged in right now". The 5-minute window matches
 * the typical session activity heartbeat (we write `last_seen_at` on every
 * authenticated request, throttled to once-per-minute in sl_core.py).
 */
const ONLINE_THRESHOLD_MIN = 5;

function OnlineDot({ lastSeenAt, testid }) {
  // tick every 30s so a user who walks away during the admin's session
  // visibly turns red without needing a manual refresh.
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(t);
  }, []);
  let online = false;
  let label = "Never signed in";
  if (lastSeenAt) {
    const t = new Date(lastSeenAt).getTime();
    if (!Number.isNaN(t)) {
      const ageMin = (now - t) / 60_000;
      online = ageMin <= ONLINE_THRESHOLD_MIN;
      if (online) {
        label = "Online now";
      } else if (ageMin < 60) {
        label = `Last seen ${Math.floor(ageMin)}m ago`;
      } else if (ageMin < 60 * 24) {
        label = `Last seen ${Math.floor(ageMin / 60)}h ago`;
      } else {
        label = `Last seen ${Math.floor(ageMin / (60 * 24))}d ago`;
      }
    }
  }
  return (
    <span
      title={label}
      data-testid={testid}
      data-online={online ? "1" : "0"}
      className="inline-flex items-center gap-1.5 text-[10px] tracking-wider uppercase text-[#a0a0a0]"
    >
      <span
        aria-hidden="true"
        className={`inline-block w-2 h-2 rounded-full ${
          online
            ? "bg-[#22c55e] shadow-[0_0_8px_rgba(34,197,94,0.7)]"
            : "bg-[#FF3B30]"
        }`}
      />
      <span className="hidden sm:inline">{label}</span>
    </span>
  );
}


/**
 * AmbientMusicAdminPanel — CC0 track catalog CRUD for the operator.
 *
 * Three add paths:
 *   1. Direct file upload → lands in Emergent Object Storage under
 *      soliloquy/music/, served via the /api/music/obj/ passthrough.
 *   2. External URL → point at any hotlinkable audio (Wikimedia Commons,
 *      the operator's own S3, etc.).
 *   3. Toggle / delete existing rows.
 *
 * Kept lightweight — no drag-and-drop, no artwork upload, no bulk import.
 * The catalog is meant to be a tight, hand-curated set of 5-20 tracks, not
 * a music library.
 */
function AmbientMusicAdminPanel() {
  const [tracks, setTracks] = useState([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [showAddByUrl, setShowAddByUrl] = useState(false);
  const [showUpload, setShowUpload] = useState(false);

  const [urlForm, setUrlForm] = useState({
    title: "", artist: "", url: "", license: "CC0", category: "", mood_tags: "",
  });
  const [upForm, setUpForm] = useState({
    title: "", artist: "", license: "CC0", category: "", mood_tags: "",
  });
  const [upFile, setUpFile] = useState(null);

  const reload = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/admin/music/tracks");
      setTracks(data?.tracks || []);
    } catch (e) {
      toast.error("Failed to load music catalog");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { reload(); }, []);

  const addByUrl = async (e) => {
    e.preventDefault();
    if (!urlForm.title.trim() || !urlForm.url.trim()) {
      toast.error("Title and URL are required");
      return;
    }
    try {
      const payload = {
        title: urlForm.title.trim(),
        artist: urlForm.artist.trim() || null,
        url: urlForm.url.trim(),
        license: urlForm.license.trim() || "CC0",
        category: urlForm.category.trim() || null,
        mood_tags: urlForm.mood_tags.split(",").map(s => s.trim()).filter(Boolean),
      };
      await api.post("/admin/music/tracks", payload);
      toast.success("Track added");
      setUrlForm({ title: "", artist: "", url: "", license: "CC0", category: "", mood_tags: "" });
      setShowAddByUrl(false);
      reload();
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Add failed");
    }
  };

  const uploadFile = async (e) => {
    e.preventDefault();
    if (!upFile || !upForm.title.trim()) {
      toast.error("File and title are required");
      return;
    }
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", upFile);
      fd.append("title", upForm.title.trim());
      if (upForm.artist.trim()) fd.append("artist", upForm.artist.trim());
      if (upForm.category.trim()) fd.append("category", upForm.category.trim());
      if (upForm.mood_tags.trim()) fd.append("mood_tags", upForm.mood_tags.trim());
      fd.append("license", upForm.license.trim() || "CC0");
      await api.post("/admin/music/upload", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      toast.success("Track uploaded");
      setUpForm({ title: "", artist: "", license: "CC0", category: "", mood_tags: "" });
      setUpFile(null);
      setShowUpload(false);
      reload();
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const toggleActive = async (t) => {
    try {
      await api.put(`/admin/music/tracks/${t.id}/toggle`, { is_active: !t.is_active });
      reload();
    } catch (err) {
      toast.error("Toggle failed");
    }
  };

  const deleteTrack = async (t) => {
    if (!window.confirm(`Delete "${t.title}"? This cannot be undone.`)) return;
    try {
      await api.delete(`/admin/music/tracks/${t.id}`);
      toast.success("Track deleted");
      reload();
    } catch (err) {
      toast.error("Delete failed");
    }
  };

  return (
    <section className="mb-10" data-testid="admin-music-panel">
      <div className="cockpit-card p-5">
        <div className="flex items-center justify-between mb-4 flex-wrap gap-3">
          <p className="overline text-[#22a4ff] inline-flex items-center gap-2">
            <MusicNotes size={12} weight="bold" /> // Ambient music catalog
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => { setShowAddByUrl(v => !v); setShowUpload(false); }}
              data-testid="admin-music-add-url-toggle"
              className="btn-outline text-xs inline-flex items-center gap-1"
            >
              <Plus size={12} weight="bold" /> Add by URL
            </button>
            <button
              type="button"
              onClick={() => { setShowUpload(v => !v); setShowAddByUrl(false); }}
              data-testid="admin-music-upload-toggle"
              className="btn-outline text-xs inline-flex items-center gap-1"
            >
              <UploadSimple size={12} weight="bold" /> Upload file
            </button>
          </div>
        </div>

        {showAddByUrl && (
          <form
            onSubmit={addByUrl}
            data-testid="admin-music-url-form"
            className="grid md:grid-cols-2 gap-2 mb-4 p-3 border border-[#22a4ff33] bg-[#22a4ff05]"
          >
            <input
              placeholder="Title *"
              value={urlForm.title}
              onChange={(e) => setUrlForm(f => ({ ...f, title: e.target.value }))}
              className="cockpit-input"
              data-testid="admin-music-url-title"
              required
            />
            <input
              placeholder="Artist (optional)"
              value={urlForm.artist}
              onChange={(e) => setUrlForm(f => ({ ...f, artist: e.target.value }))}
              className="cockpit-input"
            />
            <input
              placeholder="https://.../track.mp3 *"
              value={urlForm.url}
              onChange={(e) => setUrlForm(f => ({ ...f, url: e.target.value }))}
              className="cockpit-input md:col-span-2"
              data-testid="admin-music-url-url"
              required
            />
            <input
              placeholder="License (default: CC0)"
              value={urlForm.license}
              onChange={(e) => setUrlForm(f => ({ ...f, license: e.target.value }))}
              className="cockpit-input"
            />
            <input
              placeholder="Category (e.g. fantasy, cyberpunk, nature)"
              value={urlForm.category}
              onChange={(e) => setUrlForm(f => ({ ...f, category: e.target.value }))}
              className="cockpit-input"
            />
            <input
              placeholder="Mood tags — comma separated"
              value={urlForm.mood_tags}
              onChange={(e) => setUrlForm(f => ({ ...f, mood_tags: e.target.value }))}
              className="cockpit-input md:col-span-2"
            />
            <button
              type="submit"
              data-testid="admin-music-url-submit"
              className="btn-primary md:col-span-2"
            >
              Add track
            </button>
          </form>
        )}

        {showUpload && (
          <form
            onSubmit={uploadFile}
            data-testid="admin-music-upload-form"
            className="grid md:grid-cols-2 gap-2 mb-4 p-3 border border-[#22a4ff33] bg-[#22a4ff05]"
          >
            <input
              type="file"
              accept="audio/mpeg,audio/mp3,audio/ogg,audio/wav,audio/mp4,audio/m4a"
              onChange={(e) => setUpFile(e.target.files?.[0] || null)}
              className="cockpit-input md:col-span-2"
              data-testid="admin-music-upload-file"
              required
            />
            <input
              placeholder="Title *"
              value={upForm.title}
              onChange={(e) => setUpForm(f => ({ ...f, title: e.target.value }))}
              className="cockpit-input"
              required
            />
            <input
              placeholder="Artist (optional)"
              value={upForm.artist}
              onChange={(e) => setUpForm(f => ({ ...f, artist: e.target.value }))}
              className="cockpit-input"
            />
            <input
              placeholder="License (default: CC0)"
              value={upForm.license}
              onChange={(e) => setUpForm(f => ({ ...f, license: e.target.value }))}
              className="cockpit-input"
            />
            <input
              placeholder="Category"
              value={upForm.category}
              onChange={(e) => setUpForm(f => ({ ...f, category: e.target.value }))}
              className="cockpit-input"
            />
            <input
              placeholder="Mood tags — comma separated"
              value={upForm.mood_tags}
              onChange={(e) => setUpForm(f => ({ ...f, mood_tags: e.target.value }))}
              className="cockpit-input md:col-span-2"
            />
            <button
              type="submit"
              disabled={uploading}
              data-testid="admin-music-upload-submit"
              className="btn-primary md:col-span-2 disabled:opacity-40"
            >
              {uploading ? "Uploading…" : "Upload track"}
            </button>
          </form>
        )}

        {loading ? (
          <p className="overline text-[#555]">Loading tracks…</p>
        ) : tracks.length === 0 ? (
          <div data-testid="admin-music-empty">
            <p className="overline text-[#555] mb-2">// Catalog is empty</p>
            <p className="text-xs text-[#a0a0a0] leading-relaxed max-w-2xl">
              Ambient tracks let operators set a background mood in every session — the
              Web Audio pipeline auto-ducks the music by ~12&nbsp;dB while the AI is
              speaking so voice always sits on top. Add tracks by URL (Wikimedia Commons,
              Free Music Archive CC0 filter, etc.) or upload your own audio — files land
              in your Emergent Object Storage under <code className="text-[#22a4ff]">soliloquy/music/</code>.
            </p>
          </div>
        ) : (
          <ul className="space-y-2" data-testid="admin-music-list">
            {tracks.map((t) => (
              <li
                key={t.id}
                data-testid={`admin-music-row-${t.id}`}
                className="border border-[#1a1a1a] p-3 grid grid-cols-[auto_1fr_auto_auto] gap-3 items-center"
              >
                <MusicNotes
                  size={16}
                  weight="duotone"
                  className={t.is_active ? "text-[#22a4ff]" : "text-[#555]"}
                />
                <div className="min-w-0">
                  <p className="font-display text-base tracking-tight truncate">
                    {t.title}
                    {t.artist && <span className="text-[#a0a0a0] text-xs font-normal ml-2">· {t.artist}</span>}
                  </p>
                  <p className="text-xs text-[#a0a0a0] mt-0.5 truncate">
                    {t.category && <span className="text-[#22a4ff]">[{t.category}] </span>}
                    {t.license} · {(t.mood_tags || []).join(", ") || "no tags"}
                  </p>
                  <p className="overline text-[#555] mt-0.5 truncate">{t.url}</p>
                </div>
                <button
                  type="button"
                  onClick={() => toggleActive(t)}
                  data-testid={`admin-music-toggle-${t.id}`}
                  title={t.is_active ? "Hide from player" : "Show in player"}
                  className={`p-1.5 border ${
                    t.is_active
                      ? "border-[#22a4ff44] text-[#22a4ff] hover:bg-[#22a4ff14]"
                      : "border-[#555] text-[#555] hover:bg-[#22222240]"
                  }`}
                >
                  {t.is_active ? <Eye size={14} weight="bold" /> : <EyeSlash size={14} weight="bold" />}
                </button>
                <button
                  type="button"
                  onClick={() => deleteTrack(t)}
                  data-testid={`admin-music-delete-${t.id}`}
                  aria-label="Delete track"
                  className="text-[#FF3B30] hover:bg-[#FF3B3014] p-1.5 border border-[#FF3B3044]"
                >
                  <Trash size={14} weight="bold" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}


export default function Admin() {
  const { user } = useAuth();
  const isSuperadmin = user?.role === "superadmin";
  const [metrics, setMetrics] = useState(null);
  const [q, setQ] = useState("");
  const [showBanned, setShowBanned] = useState(false);
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(false);
  const [pending, setPending] = useState(null);
  // Customer-updates feed (admin manages, public reads on landing)
  const [updates, setUpdates] = useState([]);
  const [newUpdate, setNewUpdate] = useState({ title: "", body: "", badge: "NEW", channel: "hannah" });
  const [postingUpdate, setPostingUpdate] = useState(false);
  // Email-deliverability sanity check (Resend config / sandbox detection)
  const [emailStatus, setEmailStatus] = useState(null);
  const [emailBannerDismissed, setEmailBannerDismissed] = useState(false);
  // Email deliverability metrics (last 7d) — from Resend webhook events
  const [emailSummary, setEmailSummary] = useState(null);
  const [emailEvents, setEmailEvents] = useState([]);
  const [emailEventFilter, setEmailEventFilter] = useState("all");
  // Security posture (audit findings + live drift checks)
  const [securityPosture, setSecurityPosture] = useState(null);
  const [postureCollapsed, setPostureCollapsed] = useState(false);
  // Strike-history popover state — keyed by user id so the operator can
  // peek at "what would I be clearing?" before pulling the trigger. Cached
  // per-user so re-opening is instant.
  const [strikeHistory, setStrikeHistory] = useState({});       // { [userId]: { strikes, total } }
  const [strikeHistoryOpen, setStrikeHistoryOpen] = useState({}); // { [userId]: bool }
  const [strikeHistoryLoading, setStrikeHistoryLoading] = useState({});
  // Mr. Royce red-flags
  const [flags, setFlags] = useState([]);
  const [flagSummary, setFlagSummary] = useState(null);
  const [flagSeverity, setFlagSeverity] = useState("all"); // all | soft | hard
  const [flagDismissedView, setFlagDismissedView] = useState(false);

  const loadFlags = async (severity = flagSeverity, dismissed = flagDismissedView) => {
    try {
      const params = new URLSearchParams();
      if (severity !== "all") params.set("severity", severity);
      params.set("dismissed", dismissed ? "true" : "false");
      params.set("limit", "100");
      const { data } = await api.get(`/admin/flags?${params.toString()}`);
      setFlags(data.flags || []);
      setFlagSummary(data.summary || null);
    } catch {
      /* tolerate — flags endpoint may 401 transiently */
    }
  };

  const dismissFlag = async (flagId) => {
    try {
      await api.post(`/admin/flags/${flagId}/dismiss`);
      toast.success("Flag dismissed");
      await loadFlags();
    } catch (e) {
      const detail = e?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Failed to dismiss");
    }
  };

  const loadMetrics = async () => {
    try {
      const { data } = await api.get("/admin/metrics");
      setMetrics(data);
    } catch (e) {
      const detail = e?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Failed to load metrics");
    }
  };

  const searchUsers = async (query = q, bannedFilter = showBanned) => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (query) params.set("q", query);
      params.set("limit", "50");
      if (bannedFilter) params.set("banned", "true");
      const { data } = await api.get(`/admin/users?${params.toString()}`);
      setUsers(data.users || []);
    } catch (e) {
      toast.error("Failed to load users");
    } finally {
      setLoading(false);
    }
  };

  const loadUpdates = async () => {
    try {
      const { data } = await api.get("/admin/updates");
      setUpdates(data.updates || []);
    } catch { /* tolerate — likely missing perms */ }
  };

  const postUpdate = async (e) => {
    e.preventDefault();
    if (!newUpdate.title.trim() || !newUpdate.body.trim()) return;
    setPostingUpdate(true);
    try {
      const channel = (newUpdate.channel || "hannah") === "mazaki" ? "mazaki" : "hannah";
      await api.post("/admin/updates", {
        title: newUpdate.title.trim(),
        body: newUpdate.body.trim(),
        badge: (newUpdate.badge || "NEW").trim().toUpperCase() || "NEW",
        channel,
      });
      toast.success(`Update published to ${channel === "mazaki" ? "Mazaki-san" : "Hannah"}.`);
      setNewUpdate({ title: "", body: "", badge: "NEW", channel });
      await loadUpdates();
    } catch (e2) {
      const detail = e2?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Failed to publish update");
    } finally {
      setPostingUpdate(false);
    }
  };

  const removeUpdate = async (u) => {
    if (!window.confirm(`Remove "${u.title}" from the public feed?`)) return;
    try {
      await api.delete(`/admin/updates/${u.id}`);
      toast.success("Update removed");
      await loadUpdates();
    } catch (e) {
      const detail = e?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Failed to remove update");
    }
  };

  useEffect(() => {
    loadMetrics();
    searchUsers("", false);
    loadUpdates();
    loadFlags("all", false);
    // Pull resend config status so the operator sees a loud banner when
    // RESEND_FROM_EMAIL is still the sandbox domain (every gift / verify /
    // digest email is silently dropped in that mode).
    (async () => {
      try {
        const { data } = await api.get("/admin/email-status");
        setEmailStatus(data);
      } catch { /* tolerate — admin endpoint may 401 transiently */ }
    })();
    // Pull email deliverability summary + recent events (from Resend webhook
    // ingest). Empty until the webhook starts firing.
    loadEmailSummary();
    loadEmailEvents("all");
    // Security posture — audit findings + live drift checks (CORS localhost,
    // JWT secret sanity, cookie flags, hard-invariants). Rendered as a
    // compact status pill grid below the metrics row.
    (async () => {
      try {
        const { data } = await api.get("/admin/security-posture");
        setSecurityPosture(data);
      } catch { /* tolerate — non-admins get 403, ignore */ }
    })();
  }, []);

  const loadEmailSummary = async () => {
    try {
      const { data } = await api.get("/admin/email-events/summary?days=7");
      setEmailSummary(data);
    } catch { /* tolerate */ }
  };

  const loadEmailEvents = async (filter) => {
    try {
      const qs = filter && filter !== "all" ? `?type=email.${filter}&limit=30` : "?limit=30";
      const { data } = await api.get(`/admin/email-events${qs}`);
      setEmailEvents(data.events || []);
    } catch { /* tolerate */ }
  };

  const action = async (verb, targetUser, payload = {}) => {
    setPending(`${targetUser.id}:${verb}`);
    try {
      await api.post(`/admin/users/${targetUser.id}/${verb}`, payload);
      toast.success(`${verb} → ${targetUser.email}`);
      await Promise.all([loadMetrics(), searchUsers()]);
    } catch (e) {
      const detail = e?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : `${verb} failed`);
    } finally {
      setPending(null);
    }
  };

  // Fetch + toggle the strike-history popover for a user. Caches per-user.
  const toggleStrikeHistory = async (u) => {
    const isOpen = !!strikeHistoryOpen[u.id];
    setStrikeHistoryOpen((prev) => ({ ...prev, [u.id]: !isOpen }));
    if (isOpen || strikeHistory[u.id]) return;
    setStrikeHistoryLoading((prev) => ({ ...prev, [u.id]: true }));
    try {
      const { data } = await api.get(`/admin/users/${u.id}/strikes?limit=10`);
      setStrikeHistory((prev) => ({ ...prev, [u.id]: data }));
    } catch (e) {
      toast.error("Could not load strike history");
    } finally {
      setStrikeHistoryLoading((prev) => ({ ...prev, [u.id]: false }));
    }
  };

  const rows = useMemo(() => users, [users]);

  if (!user) return <p className="p-10 overline text-[#555]">Loading…</p>;
  if (user.role !== "admin" && user.role !== "superadmin") {
    return (
      <div className="p-10 max-w-2xl" data-testid="admin-denied">
        <p className="overline text-[#FF3B30] mb-3">// Restricted channel</p>
        <h1 className="font-display font-black tracking-tighter text-4xl mb-3">No clearance.</h1>
        <p className="text-[#a0a0a0] text-sm">This console is admin-only. If you think that&rsquo;s a mistake, ping <strong>Azodan</strong> on Discord.</p>
      </div>
    );
  }

  return (
    <div className="p-6 md:p-10 max-w-6xl" data-testid="admin-page">
      <div className="flex items-start justify-between flex-wrap gap-4 mb-8">
        <div>
          <p className="overline text-[#FFCC00] mb-2 inline-flex items-center gap-2">
            <ShieldCheck size={12} weight="bold" /> // Operator console
          </p>
          <h1 className="font-display font-black tracking-tighter text-5xl">Cockpit · Admin</h1>
          <p className="text-[#555] text-sm mt-2">
            Signed in as <strong className="text-white">{user.display_name}</strong> &middot;{" "}
            <span className={isSuperadmin ? "text-[#FFCC00]" : "text-[#00E5FF]"}>{user.role.toUpperCase()}</span>
          </p>
        </div>
        {/* One-click "wipe my own Royce strikes" — for the operator who's
            been stress-testing the moderation pipeline and doesn't want to
            search for their own email row. */}
        <button
          type="button"
          data-testid="admin-clear-my-strikes-btn"
          onClick={async () => {
            if (!window.confirm("Clear ALL your own Royce strikes?\n\nWipes every red_flag row tied to your account and lifts any auto-ban triggered by accumulation. Manual bans are kept.")) return;
            try {
              const { data } = await api.post("/admin/strikes/clear-mine");
              toast.success(
                `Cleared ${data.deleted_count} strike(s)` + (data.auto_ban_lifted ? " · auto-ban lifted" : ""),
              );
              await searchUsers();
            } catch (e) {
              toast.error(e?.response?.data?.detail || "Could not clear strikes");
            }
          }}
          className="btn-secondary inline-flex items-center gap-2 text-xs self-start"
          title="Wipe your own Royce strike history"
        >
          <ShieldCheck size={12} weight="bold" /> Clear my strikes
        </button>
      </div>

      {/* Email-deliverability sanity banner. Shows when RESEND_FROM_EMAIL is
          pointed at Resend's sandbox domain or the API key is missing — both
          conditions silently break the gift / verification / digest flows. */}
      {emailStatus && emailStatus.status !== "ok" && !emailBannerDismissed && (
        <div
          data-testid="admin-email-status-banner"
          className={`cockpit-card p-5 mb-6 border ${
            emailStatus.status === "sandbox"
              ? "border-[#FFCC00] bg-[#FFCC0008]"
              : "border-[#FF3B30] bg-[#FF3B3008]"
          }`}
        >
          <div className="flex items-start gap-3">
            <ShieldWarning
              size={22}
              weight="fill"
              className={emailStatus.status === "sandbox" ? "text-[#FFCC00] mt-1 shrink-0" : "text-[#FF3B30] mt-1 shrink-0"}
            />
            <div className="flex-1 min-w-0">
              <p
                className={`overline mb-1 ${
                  emailStatus.status === "sandbox" ? "text-[#FFCC00]" : "text-[#FF3B30]"
                }`}
              >
                // Email deliverability {emailStatus.status === "sandbox" ? "— sandbox mode" : "— misconfigured"}
              </p>
              <p className="font-display text-xl tracking-tighter mb-1">
                {emailStatus.status === "sandbox"
                  ? "Resend is in sandbox — emails are NOT reaching customers."
                  : "Resend has no API key — emails are silently disabled."}
              </p>
              <p className="text-[#a0a0a0] text-xs mb-2 break-words">{emailStatus.message}</p>
              <p className="text-[#a0a0a0] text-xs">
                <strong className="text-white">From:</strong>{" "}
                <code className="text-[#FFCC00]">{emailStatus.from_email || "(none)"}</code>
              </p>
              <div className="mt-3 flex items-center gap-3 flex-wrap">
                <a
                  href="https://resend.com/domains"
                  target="_blank"
                  rel="noreferrer"
                  data-testid="admin-email-resend-link"
                  className="overline text-[#00E5FF] hover:text-white"
                >
                  Verify domain &rarr; resend.com/domains
                </a>
                <button
                  type="button"
                  onClick={() => setEmailBannerDismissed(true)}
                  data-testid="admin-email-banner-dismiss"
                  className="overline text-[#555] hover:text-white"
                >
                  Dismiss
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Metrics */}
      <section className="mb-10" data-testid="admin-metrics-grid">
        <p className="overline text-[#a0a0a0] mb-3 inline-flex items-center gap-2">
          <ChartBar size={12} weight="bold" /> // Live metrics
        </p>
        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-2">
          <MetricTile testid="metric-users" label="Total users" value={metrics?.total_users ?? "—"} />
          <MetricTile testid="metric-paid" label="Paid / trialing" value={metrics?.paid_users ?? "—"} accent="text-[#00E5FF]" />
          <MetricTile testid="metric-banned" label="Banned" value={metrics?.banned_users ?? "—"} accent="text-[#FF3B30]" />
          <MetricTile testid="metric-new7d" label="New · 7d" value={metrics?.new_signups_last_7d ?? "—"} accent="text-[#FFCC00]" />
          <MetricTile testid="metric-admins" label="Admins" value={metrics?.admins ?? "—"} />
          <MetricTile testid="metric-personas" label="User personas" value={metrics?.user_personas ?? "—"} />
          <MetricTile testid="metric-sessions" label="Sessions all-time" value={metrics?.sessions_all_time ?? "—"} />
        </div>
      </section>

      {/* Security posture — audit findings + live drift checks. Rendered as a
          compact collapsible card so operators can eyeball posture at a
          glance without adding vertical noise on every visit. */}
      {securityPosture && (
        <SecurityPostureCard
          posture={securityPosture}
          collapsed={postureCollapsed}
          onToggle={() => setPostureCollapsed(v => !v)}
        />
      )}

      {/* Email deliverability — populated by Resend webhook events. Renders
          a 5-tile summary row + recent-events table. Only shows if the webhook
          has fired at least once, otherwise we show a "configure webhook" hint. */}
      <section className="mb-10" data-testid="admin-email-deliverability">
        <div className="flex items-end justify-between flex-wrap gap-2 mb-3">
          <p className="overline text-[#a0a0a0] inline-flex items-center gap-2">
            <EnvelopeSimple size={12} weight="bold" /> // Email deliverability · last 7d
          </p>
          {emailStatus && !emailStatus.webhook_configured && (
            <a
              href="https://resend.com/webhooks"
              target="_blank"
              rel="noreferrer"
              data-testid="admin-email-webhook-setup-link"
              className="overline text-[#FFCC00] hover:text-white"
            >
              Configure webhook &rarr; resend.com/webhooks
            </a>
          )}
        </div>

        {emailStatus && !emailStatus.webhook_configured ? (
          <div className="cockpit-card p-5 border border-[#FFCC0044] bg-[#FFCC0008]" data-testid="admin-email-webhook-setup-card">
            <p className="overline text-[#FFCC00] mb-2">// Webhook not configured</p>
            <p className="text-[#f0f0f0] text-sm mb-2">
              Wire up Resend webhooks to see live bounce / complaint / delivery counts here.
            </p>
            <ol className="text-[#a0a0a0] text-xs space-y-1 list-decimal list-inside">
              <li>Go to <code className="text-[#00E5FF]">resend.com/webhooks</code> &rarr; <strong>Add Endpoint</strong></li>
              <li>URL: <code className="text-[#00E5FF]">https://trysoliloquy.com/api/webhooks/resend</code></li>
              <li>Subscribe to: <code className="text-[#00E5FF]">email.delivered, email.bounced, email.complained, email.opened, email.clicked, email.delivery_delayed, email.failed</code></li>
              <li>Copy the <code className="text-[#FFCC00]">whsec_…</code> signing secret &rarr; set as <code className="text-[#FFCC00]">RESEND_WEBHOOK_SECRET</code> in your production env &rarr; redeploy</li>
            </ol>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2 mb-4">
              <MetricTile testid="metric-email-total" label="Total events" value={emailSummary?.total ?? "—"} />
              <MetricTile testid="metric-email-delivered" label="Delivered" value={emailSummary?.counts?.["email.delivered"] ?? 0} accent="text-[#22c55e]" />
              <MetricTile testid="metric-email-bounced" label="Bounced" value={emailSummary?.counts?.["email.bounced"] ?? 0} accent="text-[#FF3B30]" />
              <MetricTile testid="metric-email-complained" label="Complained" value={emailSummary?.counts?.["email.complained"] ?? 0} accent="text-[#FFCC00]" />
              <MetricTile testid="metric-email-opened" label="Opened" value={emailSummary?.counts?.["email.opened"] ?? 0} accent="text-[#00E5FF]" />
            </div>

            {emailSummary && emailSummary.total > 0 && (
              <p className="text-[#a0a0a0] text-xs mb-3">
                Bounce rate <strong className={emailSummary.bounce_rate_pct >= 5 ? "text-[#FF3B30]" : "text-white"}>{emailSummary.bounce_rate_pct}%</strong> · Complaint rate <strong className={emailSummary.complaint_rate_pct >= 0.3 ? "text-[#FF3B30]" : "text-white"}>{emailSummary.complaint_rate_pct}%</strong> · Health: <strong className={
                  emailSummary.health === "ok" ? "text-[#22c55e]" : emailSummary.health === "warning" ? "text-[#FFCC00]" : "text-[#FF3B30]"
                }>{emailSummary.health.toUpperCase()}</strong>
                <span className="text-[#555] ml-2">(industry: keep complaints &lt;0.3%, bounces &lt;5%)</span>
              </p>
            )}

            {/* Event filter pills */}
            <div className="flex flex-wrap gap-2 mb-3" data-testid="admin-email-event-filters">
              {[
                ["all", "All"],
                ["bounced", "Bounced"],
                ["complained", "Complained"],
                ["delivered", "Delivered"],
                ["opened", "Opened"],
                ["clicked", "Clicked"],
                ["delivery_delayed", "Delayed"],
              ].map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  data-testid={`admin-email-filter-${key}`}
                  onClick={() => { setEmailEventFilter(key); loadEmailEvents(key); }}
                  className={`overline px-3 py-1.5 border transition-colors ${
                    emailEventFilter === key
                      ? "border-[#00E5FF] text-[#00E5FF] bg-[#00E5FF11]"
                      : "border-[#222] text-[#a0a0a0] hover:text-white hover:border-[#444]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {/* Recent events table */}
            <div className="cockpit-card overflow-hidden" data-testid="admin-email-events-table">
              {emailEvents.length === 0 ? (
                <p className="p-5 text-[#555] text-xs text-center">
                  No events yet. Once your webhook fires, recent deliveries / bounces / complaints will appear here.
                </p>
              ) : (
                <table className="w-full text-xs">
                  <thead className="border-b border-[#222]">
                    <tr className="text-left text-[#555]">
                      <th className="p-3 overline">When</th>
                      <th className="p-3 overline">Type</th>
                      <th className="p-3 overline">To</th>
                      <th className="p-3 overline">Subject</th>
                      <th className="p-3 overline">Note</th>
                    </tr>
                  </thead>
                  <tbody>
                    {emailEvents.map((ev, i) => {
                      const isBounce = ev.type === "email.bounced";
                      const isComplaint = ev.type === "email.complained";
                      const isDelivered = ev.type === "email.delivered";
                      const isFailed = ev.type === "email.failed";
                      const typeColor = isBounce || isFailed
                        ? "text-[#FF3B30]"
                        : isComplaint
                        ? "text-[#FFCC00]"
                        : isDelivered
                        ? "text-[#22c55e]"
                        : "text-[#a0a0a0]";
                      const when = ev.received_at ? new Date(ev.received_at).toLocaleString() : "—";
                      const recipient = Array.isArray(ev.to) && ev.to.length > 0 ? ev.to[0] : "—";
                      const note = ev.bounce_message || ev.complaint_feedback || ev.bounce_type || "";
                      return (
                        <tr key={`${ev.id}-${ev.type}-${i}`} className="border-b border-[#1a1a1a]">
                          <td className="p-3 text-[#a0a0a0] whitespace-nowrap">{when}</td>
                          <td className={`p-3 overline ${typeColor}`}>{(ev.type || "").replace("email.", "")}</td>
                          <td className="p-3 text-white truncate max-w-[200px]">{recipient}</td>
                          <td className="p-3 text-[#a0a0a0] truncate max-w-[260px]">{ev.subject || "—"}</td>
                          <td className="p-3 text-[#FF3B30] truncate max-w-[240px]" title={note}>{note}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </>
        )}
      </section>

      {/* Customer-facing updates — public landing page reads from here */}
      <section className="mb-10" data-testid="admin-updates-section">
        <div className="cockpit-card p-5">
          <div className="flex items-start justify-between gap-3 flex-wrap mb-4">
            <div>
              <p className="overline text-[#FFCC00] inline-flex items-center gap-2 mb-1">
                <Megaphone size={12} weight="bold" /> // Customer updates — Hannah & Mazaki-san
              </p>
              <p className="font-display text-xl tracking-tighter">Two channels. One panel.</p>
              <p className="text-[#a0a0a0] text-xs mt-1 max-w-2xl">
                <strong className="text-white">Hannah</strong> (yellow accent) is the &ldquo;what shipped&rdquo; feed &mdash; new voices, features, sales, promos. <strong className="text-[#00E5FF]">Mazaki-san</strong> (cyan accent) is the &ldquo;what&rsquo;s coming&rdquo; feed &mdash; experiments, teasers, roadmap. Pick the channel below before publishing. Skip internal stuff (admin work, code refactors, infra).
              </p>
            </div>
          </div>

          <form onSubmit={postUpdate} className="grid grid-cols-1 md:grid-cols-[110px_120px_1fr_auto] gap-2 mb-5" data-testid="admin-update-form">
            <select
              data-testid="admin-update-channel"
              value={newUpdate.channel}
              onChange={(e) => setNewUpdate({ ...newUpdate, channel: e.target.value })}
              className="cockpit-input"
              title="Pick the channel: Hannah (shipped) or Mazaki (future)"
            >
              <option value="hannah">Hannah</option>
              <option value="mazaki">Mazaki-san</option>
            </select>
            <select
              data-testid="admin-update-badge"
              value={newUpdate.badge}
              onChange={(e) => setNewUpdate({ ...newUpdate, badge: e.target.value })}
              className="cockpit-input"
            >
              {(newUpdate.channel === "mazaki"
                ? ["SOON", "IDEA", "EXPERIMENT", "TEASER", "ROADMAP"]
                : ["NEW", "SHIPPED", "VOICES", "REWARDS", "LANGUAGES", "TIP", "PROMO", "FIX"]
              ).map((b) => (
                <option key={b} value={b}>{b}</option>
              ))}
            </select>
            <input
              data-testid="admin-update-title"
              value={newUpdate.title}
              onChange={(e) => setNewUpdate({ ...newUpdate, title: e.target.value })}
              placeholder="Short headline (e.g. Studio tier now unlocks all 11 voices)"
              maxLength={120}
              className="cockpit-input"
            />
            <button
              type="submit"
              data-testid="admin-update-submit"
              disabled={postingUpdate || !newUpdate.title.trim() || !newUpdate.body.trim()}
              className="btn-primary inline-flex items-center gap-2 whitespace-nowrap"
            >
              <Plus size={14} weight="bold" />
              {postingUpdate ? "Publishing…" : "Publish"}
            </button>
            <textarea
              data-testid="admin-update-body"
              value={newUpdate.body}
              onChange={(e) => setNewUpdate({ ...newUpdate, body: e.target.value })}
              placeholder="Plain-English body (1-3 sentences). The customer will read this exactly as-is."
              maxLength={600}
              rows={3}
              className="cockpit-input md:col-span-4"
            />
          </form>

          {updates.length === 0 ? (
            <p className="overline text-[#555]">// No updates published yet</p>
          ) : (
            <ul className="space-y-2" data-testid="admin-updates-list">
              {updates.map((u) => {
                const isMazaki = u.channel === "mazaki";
                const accent = isMazaki ? "#00E5FF" : "#FFCC00";
                return (
                  <li
                    key={u.id}
                    data-testid={`admin-update-row-${u.id}`}
                    className="border border-[#1a1a1a] p-3 grid grid-cols-[auto_auto_1fr_auto] gap-3 items-start"
                  >
                    <span
                      className="overline px-2 py-0.5 whitespace-nowrap mt-1 border"
                      style={{ color: accent, borderColor: `${accent}55` }}
                    >
                      {isMazaki ? "MAZAKI" : "HANNAH"}
                    </span>
                    <span
                      className="overline px-2 py-0.5 whitespace-nowrap mt-1 border"
                      style={{ color: accent, borderColor: `${accent}55` }}
                    >
                      {u.badge || "NEW"}
                    </span>
                    <div className="min-w-0">
                      <p className="font-display text-base tracking-tight">{u.title}</p>
                      <p className="text-[#a0a0a0] text-xs mt-1 leading-relaxed">{u.body}</p>
                      <p className="overline text-[#555] mt-1">
                        Posted {(u.published_at || "").slice(0, 10)} · by {u.created_by_email || "unknown"}
                      </p>
                    </div>
                    <button
                      type="button"
                      data-testid={`admin-update-delete-${u.id}`}
                      onClick={() => removeUpdate(u)}
                      aria-label="Remove update"
                      className="text-[#FF3B30] hover:bg-[#FF3B3014] p-1.5 border border-[#FF3B3044]"
                      title="Remove from the public feed"
                    >
                      <Trash size={14} weight="bold" />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </section>

      {/* Ambient music catalog — admin CRUD */}
      <AmbientMusicAdminPanel />

      {/* Search bar */}
      <section className="mb-6">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            searchUsers(q, showBanned);
          }}
          className="flex flex-wrap items-center gap-2"
          data-testid="admin-search-form"
        >
          <div className="flex-1 min-w-[240px] relative">
            <MagnifyingGlass size={14} weight="bold" className="absolute left-3 top-1/2 -translate-y-1/2 text-[#555]" />
            <input
              data-testid="admin-search-input"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search by email or display name…"
              className="cockpit-input pl-9"
            />
          </div>
          <label className="overline inline-flex items-center gap-2 cursor-pointer text-[#a0a0a0]">
            <input
              type="checkbox"
              data-testid="admin-banned-filter"
              checked={showBanned}
              onChange={(e) => setShowBanned(e.target.checked)}
            />
            Show banned only
          </label>
          <button type="submit" data-testid="admin-search-submit" className="btn-primary">
            Search
          </button>
        </form>
      </section>

      {/* User list */}
      <section data-testid="admin-users-list">
        {loading ? (
          <p className="overline text-[#555]">Loading users…</p>
        ) : rows.length === 0 ? (
          <p className="overline text-[#555]">// No users match</p>
        ) : (
          <div className="space-y-2">
            {rows.map((u) => {
              const isAdmin = u.role === "admin" || u.role === "superadmin";
              return (
                <div
                  key={u.id}
                  data-testid={`admin-user-row-${u.id}`}
                  className={`cockpit-card p-4 grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3 items-center ${u.banned ? "border-[#FF3B3044] bg-[#FF3B300d]" : ""}`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <OnlineDot lastSeenAt={u.last_seen_at} testid={`admin-online-dot-${u.id}`} />
                      <p className="font-display text-lg tracking-tight truncate">{u.display_name || u.email}</p>
                      {u.role === "superadmin" && (
                        <span className="overline text-[#FFCC00] border border-[#FFCC0055] px-2 py-0.5 inline-flex items-center gap-1">
                          <Crown size={10} weight="fill" /> SUPERADMIN
                        </span>
                      )}
                      {u.role === "admin" && (
                        <span className="overline text-[#00E5FF] border border-[#00E5FF55] px-2 py-0.5 inline-flex items-center gap-1">
                          <ShieldCheck size={10} weight="fill" /> ADMIN
                        </span>
                      )}
                      {u.banned && (
                        <span className="overline text-[#FF3B30] border border-[#FF3B3055] px-2 py-0.5 inline-flex items-center gap-1">
                          <Prohibit size={10} weight="fill" /> BANNED
                        </span>
                      )}
                      <span className="overline text-[#555] uppercase">{u.subscription_tier || "free"}</span>
                    </div>
                    <p className="text-[#a0a0a0] text-xs mt-1 truncate">{u.email}</p>
                    <p className="text-[#555] text-[10px] mt-0.5">id {u.id}</p>
                  </div>
                  <div className="flex items-center gap-1 flex-wrap justify-end">
                    {!u.banned ? (
                      <button
                        type="button"
                        data-testid={`admin-ban-btn-${u.id}`}
                        disabled={pending === `${u.id}:ban`}
                        onClick={() => {
                          const reason = window.prompt(`Ban ${u.email}?\n\nOptional reason for audit log:`);
                          if (reason === null) return;
                          action("ban", u, { reason });
                        }}
                        className="btn-danger inline-flex items-center gap-1.5 text-xs"
                      >
                        <Prohibit size={12} weight="bold" /> Ban
                      </button>
                    ) : (
                      <button
                        type="button"
                        data-testid={`admin-unban-btn-${u.id}`}
                        disabled={pending === `${u.id}:unban`}
                        onClick={() => action("unban", u)}
                        className="btn-secondary inline-flex items-center gap-1.5 text-xs"
                      >
                        <ArrowCounterClockwise size={12} weight="bold" /> Unban
                      </button>
                    )}
                    {/* Clear Royce strikes — surfaces only when the user has any.
                        Lifts auto-bans triggered by strike accumulation, leaves
                        manual bans intact. */}
                    {(u.red_flags_total || 0) > 0 && (
                      <>
                        <button
                          type="button"
                          data-testid={`admin-strike-history-btn-${u.id}`}
                          onClick={() => toggleStrikeHistory(u)}
                          className="btn-secondary inline-flex items-center gap-1.5 text-xs"
                          title={`Inspect the last 10 of ${u.red_flags_total} strike(s)`}
                        >
                          <ShieldWarning size={12} weight="bold" /> Strikes ({u.red_flags_total})
                        </button>
                        <button
                          type="button"
                          data-testid={`admin-clear-strikes-btn-${u.id}`}
                          disabled={pending === `${u.id}:clear-strikes`}
                          onClick={() => {
                            if (!window.confirm(
                              `Clear ALL Royce strikes for ${u.email}?\n\n` +
                              `Deletes ${u.red_flags_total} red flag row(s). If they were auto-banned by Mr. Royce, the ban is lifted automatically. Manual bans by another admin are kept.`,
                            )) return;
                            action("clear-strikes", u);
                          }}
                          className="btn-secondary inline-flex items-center gap-1.5 text-xs"
                          title={`Wipe ${u.red_flags_total} Royce strike(s) and lift any auto-ban`}
                        >
                          <ShieldCheck size={12} weight="bold" /> Clear
                        </button>
                      </>
                    )}
                    {isSuperadmin && (
                      u.role === "superadmin" ? (
                        <button
                          type="button"
                          data-testid={`admin-revoke-super-btn-${u.id}`}
                          disabled={pending === `${u.id}:revoke-superadmin` || u.id === user.id}
                          onClick={() => {
                            if (!window.confirm(`Demote ${u.email} from SUPERADMIN to regular user? This cannot be undone without re-promoting.`)) return;
                            action("revoke-superadmin", u);
                          }}
                          className="btn-secondary inline-flex items-center gap-1.5 text-xs"
                          title={u.id === user.id ? "You can't demote yourself — promote another superadmin first" : "Revoke superadmin"}
                        >
                          Demote super
                        </button>
                      ) : isAdmin ? (
                        <>
                          <button
                            type="button"
                            data-testid={`admin-grant-super-btn-${u.id}`}
                            disabled={pending === `${u.id}:grant-superadmin`}
                            onClick={() => {
                              if (!window.confirm(`Promote ${u.email} to SUPERADMIN? They will be able to grant/revoke admin and superadmin roles and access everything you can. Continue?`)) return;
                              action("grant-superadmin", u);
                            }}
                            className="btn-primary inline-flex items-center gap-1.5 text-xs"
                          >
                            <Crown size={12} weight="bold" /> Promote super
                          </button>
                          <button
                            type="button"
                            data-testid={`admin-revoke-btn-${u.id}`}
                            disabled={pending === `${u.id}:revoke-admin`}
                            onClick={() => action("revoke-admin", u)}
                            className="btn-secondary inline-flex items-center gap-1.5 text-xs"
                          >
                            Revoke admin
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          data-testid={`admin-grant-btn-${u.id}`}
                          disabled={pending === `${u.id}:grant-admin`}
                          onClick={() => action("grant-admin", u)}
                          className="btn-primary inline-flex items-center gap-1.5 text-xs"
                        >
                          <Crown size={12} weight="bold" /> Grant admin
                        </button>
                      )
                    )}
                  </div>
                  {/* Strike-history popover — spans the full row width when
                      expanded. Triggered by the Strikes button above. */}
                  {strikeHistoryOpen[u.id] && (
                    <div
                      className="md:col-span-2 border-t border-[#222] mt-2 pt-3"
                      data-testid={`admin-strike-history-${u.id}`}
                    >
                      {strikeHistoryLoading[u.id] && (
                        <p className="text-[#555] text-xs">Loading strike history…</p>
                      )}
                      {!strikeHistoryLoading[u.id] && strikeHistory[u.id] && (
                        <>
                          <p className="overline text-[#FF3B30] mb-2">
                            // Last {(strikeHistory[u.id].strikes || []).length} of {strikeHistory[u.id].total} strikes
                          </p>
                          {(strikeHistory[u.id].strikes || []).length === 0 ? (
                            <p className="text-[#555] text-xs">No strikes recorded.</p>
                          ) : (
                            <div className="space-y-2 max-h-96 overflow-y-auto scroll-stealth">
                              {(strikeHistory[u.id].strikes || []).map((s) => (
                                <div
                                  key={s.id}
                                  className={`border p-3 ${
                                    s.severity === "hard"
                                      ? "border-[#FF3B30] bg-[#FF3B300d]"
                                      : "border-[#FFCC00] bg-[#FFCC000d]"
                                  }`}
                                  data-testid={`admin-strike-row-${s.id}`}
                                >
                                  <div className="flex items-center gap-2 flex-wrap mb-1">
                                    <span
                                      className={`overline px-1.5 py-0.5 border ${
                                        s.severity === "hard"
                                          ? "border-[#FF3B30] text-[#FF3B30]"
                                          : "border-[#FFCC00] text-[#FFCC00]"
                                      }`}
                                    >
                                      {s.severity}
                                    </span>
                                    <span className="overline text-[#a0a0a0]">{s.category || "?"}</span>
                                    {s.source && <span className="overline text-[#555]">· {s.source}</span>}
                                    {s.promoted_from && (
                                      <span className="overline text-[#FF3B30]">· promoted from {s.promoted_from}</span>
                                    )}
                                    <span className="overline text-[#555] ml-auto">
                                      {s.created_at ? new Date(s.created_at).toLocaleString() : "—"}
                                    </span>
                                  </div>
                                  {s.reason && (
                                    <p className="text-white text-xs mb-1">{s.reason}</p>
                                  )}
                                  {s.text && (
                                    <p className="text-[#a0a0a0] text-[11px] italic">&ldquo;{s.text.slice(0, 220)}{s.text.length > 220 ? "…" : ""}&rdquo;</p>
                                  )}
                                </div>
                              ))}
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Mr. Royce — Red-flag dashboard */}
      <section className="mb-10" data-testid="admin-flags-section">
        <div className="cockpit-card p-5">
          <div className="flex items-start justify-between gap-3 flex-wrap mb-4">
            <div>
              <p className="overline text-[#FF3B30] inline-flex items-center gap-2 mb-1">
                <ShieldWarning size={12} weight="bold" /> // Mr. Royce — moderation flags
              </p>
              <p className="font-display text-xl tracking-tighter">Every red flag Royce raises lands here.</p>
              <p className="text-[#a0a0a0] text-xs mt-1 max-w-2xl">
                Three hard flags auto-ban the operator. Soft flags can promote to hard on the third occurrence. Dismiss false-positives to clear them from the open queue without losing the audit trail.
              </p>
            </div>
          </div>

          {flagSummary && (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-5" data-testid="admin-flags-summary">
              <MetricTile testid="flag-summary-open" label="Open · total" value={flagSummary.open_total} accent="text-white" />
              <MetricTile testid="flag-summary-hard" label="Open · hard" value={flagSummary.open_hard} accent="text-[#FF3B30]" />
              <MetricTile testid="flag-summary-soft" label="Open · soft" value={flagSummary.open_soft} accent="text-[#FFCC00]" />
              <MetricTile testid="flag-summary-total" label="All-time" value={flagSummary.total_all_time} accent="text-[#00E5FF]" />
            </div>
          )}

          <div className="flex items-center gap-2 flex-wrap mb-4" data-testid="admin-flags-filters">
            {["all", "hard", "soft"].map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => { setFlagSeverity(s); loadFlags(s, flagDismissedView); }}
                data-testid={`flag-filter-${s}`}
                className={`text-[10px] px-3 py-1.5 border ${
                  flagSeverity === s
                    ? (s === "hard" ? "border-[#FF3B30] text-[#FF3B30]" : s === "soft" ? "border-[#FFCC00] text-[#FFCC00]" : "border-white text-white")
                    : "border-[#333] text-[#a0a0a0] hover:text-white"
                } uppercase tracking-wider`}
              >
                {s}
              </button>
            ))}
            <span className="text-[#333]">·</span>
            <button
              type="button"
              onClick={() => { const next = !flagDismissedView; setFlagDismissedView(next); loadFlags(flagSeverity, next); }}
              data-testid="flag-toggle-dismissed"
              className={`text-[10px] px-3 py-1.5 border ${flagDismissedView ? "border-[#a0a0a0] text-white" : "border-[#333] text-[#a0a0a0] hover:text-white"} uppercase tracking-wider`}
            >
              {flagDismissedView ? "viewing: dismissed" : "viewing: open"}
            </button>
          </div>

          {flags.length === 0 ? (
            <p className="text-sm text-[#555] italic" data-testid="admin-flags-empty">
              {flagDismissedView ? "No dismissed flags." : "No open flags. Royce is napping."}
            </p>
          ) : (
            <div className="space-y-2" data-testid="admin-flags-list">
              {flags.map((f) => {
                const sev = f.severity || "soft";
                const sevColor = sev === "hard" ? "#FF3B30" : "#FFCC00";
                return (
                  <div
                    key={f.id}
                    data-testid={`flag-row-${f.id}`}
                    className="border p-3"
                    style={{ borderColor: f.dismissed ? "#222" : `${sevColor}55`, background: f.dismissed ? "#0a0a0a" : `${sevColor}08` }}
                  >
                    <div className="flex items-start justify-between gap-3 flex-wrap">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap mb-1.5">
                          <span
                            className="overline px-2 py-0.5 border"
                            style={{ color: sevColor, borderColor: sevColor }}
                          >
                            {sev}
                          </span>
                          <span className="text-[10px] uppercase tracking-wider text-[#a0a0a0]">{f.category || "uncategorized"}</span>
                          <span className="text-[#333]">·</span>
                          <span className="text-[10px] text-[#555]">{f.source}</span>
                          {f.promoted_from && (
                            <>
                              <span className="text-[#333]">·</span>
                              <span className="text-[10px] text-[#FF3B30]">promoted from {f.promoted_from}</span>
                            </>
                          )}
                          {f.dismissed && (
                            <>
                              <span className="text-[#333]">·</span>
                              <span className="text-[10px] text-[#a0a0a0] inline-flex items-center gap-1">
                                <CheckCircle size={10} weight="fill" /> dismissed
                              </span>
                            </>
                          )}
                        </div>
                        <p className="text-sm text-white mb-1.5" data-testid={`flag-reason-${f.id}`}>{f.reason || "—"}</p>
                        <p className="text-xs text-[#a0a0a0] italic break-words">&ldquo;{f.text_excerpt}&rdquo;</p>
                        <p className="text-[10px] text-[#555] mt-2 uppercase tracking-wider">
                          {f.user_email} · {new Date(f.ts).toLocaleString()}
                        </p>
                      </div>
                      {!f.dismissed && (
                        <button
                          type="button"
                          onClick={() => dismissFlag(f.id)}
                          data-testid={`flag-dismiss-${f.id}`}
                          className="btn-secondary text-[10px] inline-flex items-center gap-1.5 self-start"
                        >
                          <CheckCircle size={12} weight="bold" /> Dismiss
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

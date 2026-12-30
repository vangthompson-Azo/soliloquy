import React, { useRef, useState } from "react";
import api from "../lib/api";
import { toast } from "sonner";
import { Sparkle, Image as ImageIcon, Trash, X, UploadSimple } from "@phosphor-icons/react";

const PRESETS = Array.from({ length: 12 }, (_, i) => `/avatars/preset/${i + 1}.svg`);

/**
 * Avatar selector — 4 modes:
 *  1. Pick a built-in preset (free for everyone, no LLM cost)
 *  2. Upload from your device (free for profile pics, Pro/Studio for personas
 *     — gating is enforced server-side by the endpoint receiving the avatar)
 *  3. AI-generate via Gemini Nano Banana (paid LLM credits)
 *  4. Clear
 *
 * The "Upload" path reads the file as a base64 data: URL and pushes it through
 * onChange — the backend's `materialise_avatar()` then converts the data URL
 * into a real file under /api/uploads/avatars/. This keeps the picker
 * context-agnostic (works for both the user's profile pic and personas).
 *
 * @param {string}   value          current avatar (preset path OR data: URL)
 * @param {function} onChange       called with new avatar URL (or "" to clear)
 * @param {string}   subject        short description seeded into generator prompt
 * @param {boolean}  allowGenerate  show the AI-generate panel (default true)
 * @param {boolean}  allowUpload    show the Upload tab (default true)
 */
export default function AvatarPicker({ value, onChange, subject = "", allowGenerate = true, allowUpload = true }) {
  const [mode, setMode] = useState("preset");
  const [genPrompt, setGenPrompt] = useState(subject);
  const [generating, setGenerating] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef(null);

  const choose = (url) => onChange(url);
  const clear = () => onChange("");

  const generate = async () => {
    const prompt = (genPrompt || subject || "").trim();
    if (prompt.length < 3) {
      toast.error("Describe the character first (at least a few words)");
      return;
    }
    setGenerating(true);
    try {
      const { data } = await api.post("/avatars/generate", { prompt });
      onChange(data.avatar_url);
      toast.success("Avatar generated");
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Generation failed");
    } finally {
      setGenerating(false);
    }
  };

  const handleFile = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      toast.error("Pick an image file");
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      toast.error("Image too large (8 MB max)");
      return;
    }
    setUploading(true);
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = reader.result;
      if (typeof dataUrl === "string") {
        onChange(dataUrl);
        toast.success("Image loaded — save to commit");
      }
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    };
    reader.onerror = () => {
      toast.error("Could not read file");
      setUploading(false);
    };
    reader.readAsDataURL(file);
  };

  return (
    <div data-testid="avatar-picker">
      <div className="flex items-center gap-4 mb-4">
        <div
          className="w-20 h-20 border border-[#222] bg-[#0a0a0a] flex items-center justify-center shrink-0 overflow-hidden"
          data-testid="avatar-current"
        >
          {value ? (
            <img src={value} alt="Avatar" className="w-full h-full object-cover" />
          ) : (
            <ImageIcon size={28} className="text-[#444]" />
          )}
        </div>
        <div className="flex flex-col gap-1 text-xs text-[#a0a0a0]">
          <p className="overline text-[#555]">// Avatar</p>
          <p className="text-[#a0a0a0]">{value ? "Image set" : "No image — pick a preset or generate one"}</p>
          {value && (
            <button
              type="button"
              data-testid="avatar-clear-btn"
              onClick={clear}
              className="overline text-[#FF3B30] hover:text-white inline-flex items-center gap-1 self-start"
            >
              <Trash size={12} /> Clear
            </button>
          )}
        </div>
      </div>

      <div className="flex gap-1 mb-4 flex-wrap">
        <button
          type="button"
          data-testid="avatar-mode-preset"
          onClick={() => setMode("preset")}
          className={`overline px-3 py-2 border ${mode === "preset" ? "border-[#00E5FF] text-white" : "border-[#222] text-[#a0a0a0]"}`}
        >
          Presets
        </button>
        {allowUpload && (
          <button
            type="button"
            data-testid="avatar-mode-upload"
            onClick={() => setMode("upload")}
            className={`overline px-3 py-2 border inline-flex items-center gap-2 ${mode === "upload" ? "border-[#FFCC00] text-white" : "border-[#222] text-[#a0a0a0]"}`}
          >
            <UploadSimple size={12} weight="bold" /> Upload
          </button>
        )}
        {allowGenerate && (
          <button
            type="button"
            data-testid="avatar-mode-generate"
            onClick={() => setMode("generate")}
            className={`overline px-3 py-2 border inline-flex items-center gap-2 ${mode === "generate" ? "border-[#C77DFF] text-white" : "border-[#222] text-[#a0a0a0]"}`}
          >
            <Sparkle size={12} weight="fill" /> Generate w/ AI
          </button>
        )}
      </div>

      {mode === "preset" && (
        <div className="grid grid-cols-6 gap-2" data-testid="avatar-preset-grid">
          {PRESETS.map((p) => (
            <button
              type="button"
              key={p}
              data-testid={`avatar-preset-${p.split("/").pop().replace(".svg", "")}`}
              onClick={() => choose(p)}
              className={`w-full aspect-square border bg-[#0a0a0a] overflow-hidden transition-all ${value === p ? "border-[#00E5FF]" : "border-[#222] hover:border-[#555]"}`}
            >
              <img src={p} alt="" className="w-full h-full object-cover" />
            </button>
          ))}
        </div>
      )}

      {mode === "upload" && (
        <div className="border border-[#222] p-4 bg-[#0a0a0a]" data-testid="avatar-upload-panel">
          <label className="overline block mb-2 text-[#FFCC00]">// Upload from your device</label>
          <input
            ref={fileInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            onChange={handleFile}
            disabled={uploading}
            data-testid="avatar-upload-input"
            className="text-xs text-[#a0a0a0] file:mr-3 file:border file:border-[#FFCC00] file:bg-[#FFCC0014] file:text-[#FFCC00] file:overline file:px-3 file:py-2 file:cursor-pointer"
          />
          <p className="text-[#555] text-xs mt-3 leading-relaxed">
            PNG / JPG / WEBP / GIF · 8 MB max. Image saves when you click the
            main Save button. For personas: 18+ images require the NSFW flag —
            untagged NSFW content shared publicly is grounds for ban.
          </p>
        </div>
      )}

      {mode === "generate" && (
        <div className="border border-[#222] p-4 bg-[#0a0a0a]" data-testid="avatar-generate-panel">
          <label className="overline block mb-2 text-[#C77DFF]">// Describe the character</label>
          <textarea
            data-testid="avatar-generate-prompt"
            className="cockpit-input"
            rows={3}
            value={genPrompt}
            onChange={(e) => setGenPrompt(e.target.value)}
            placeholder="1940s noir detective, fedora, cigarette, rain-soaked alley, moody chiaroscuro lighting"
            maxLength={600}
          />
          <div className="flex items-center justify-between mt-3 flex-wrap gap-2">
            <p className="text-[#555] text-xs">Powered by Gemini Nano Banana. ~5s per image.</p>
            <button
              type="button"
              data-testid="avatar-generate-btn"
              onClick={generate}
              disabled={generating}
              className="btn-primary inline-flex items-center gap-2"
            >
              <Sparkle size={14} weight="fill" /> {generating ? "Generating…" : "Generate"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

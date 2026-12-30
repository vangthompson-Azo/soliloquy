import React, { useEffect, useState } from "react";
import api from "../lib/api";
import { X, Plus, Sparkle } from "@phosphor-icons/react";

/**
 * Compact multi-select for a persona's languages + a single-select for the language style.
 * - Up to 4 languages, ordered: [primary, secondary, ...]
 * - Style options come from the backend registry.
 */
export default function LanguagePicker({ languages, languageStyle, onChange }) {
  const [registry, setRegistry] = useState({ languages: [], styles: [] });
  const [adding, setAdding] = useState(false);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    api
      .get("/languages")
      .then((r) => {
        setRegistry(r.data || { languages: [], styles: [] });
        setLoaded(true);
      })
      .catch(() => setLoaded(true));
  }, []);

  const langs = (languages || []).filter(Boolean);
  const style = languageStyle || "primary_only";
  const byCode = Object.fromEntries((registry.languages || []).map((l) => [l.code, l]));
  const remaining = (registry.languages || []).filter((l) => !langs.includes(l.code));

  const reorder = (from, to) => {
    const next = langs.slice();
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    onChange({ languages: next, language_style: style });
  };

  const removeAt = (idx) => {
    const next = langs.filter((_, i) => i !== idx);
    onChange({ languages: next.length ? next : ["en"], language_style: style });
  };

  const add = (code) => {
    if (!code || langs.includes(code)) return;
    const next = [...langs, code].slice(0, 4);
    onChange({ languages: next, language_style: style });
    setAdding(false);
  };

  const setStyle = (s) => {
    onChange({ languages: langs.length ? langs : ["en"], language_style: s });
  };

  return (
    <div data-testid="language-picker">
      <div className="grid gap-3">
        <div>
          <label className="overline block mb-2 text-[#a0a0a0]">Languages spoken</label>
          <div className="flex flex-wrap gap-2 mb-2">
            {langs.map((code, idx) => {
              const def = byCode[code];
              if (!def) return null;
              const isPrimary = idx === 0;
              return (
                <div
                  key={code}
                  data-testid={`language-chip-${code}`}
                  className={`inline-flex items-center gap-2 px-3 py-1.5 border ${
                    isPrimary ? "border-[#00E5FF] text-white" : "border-[#222] text-[#a0a0a0]"
                  } bg-[#0a0a0a]`}
                >
                  {def.is_fantasy && <Sparkle size={12} weight="fill" className="text-[#C77DFF]" />}
                  <span className="text-xs font-medium">{def.name}</span>
                  <span className="text-[#555] text-[10px]">{def.native}</span>
                  {isPrimary && <span className="overline text-[#00E5FF] text-[9px]">PRIMARY</span>}
                  {!isPrimary && (
                    <button
                      type="button"
                      data-testid={`language-promote-${code}`}
                      onClick={() => reorder(idx, 0)}
                      title="Make primary"
                      className="overline text-[10px] text-[#555] hover:text-[#00E5FF]"
                    >
                      ↑
                    </button>
                  )}
                  <button
                    type="button"
                    data-testid={`language-remove-${code}`}
                    onClick={() => removeAt(idx)}
                    title="Remove"
                    className="text-[#555] hover:text-[#FF3B30]"
                  >
                    <X size={12} weight="bold" />
                  </button>
                </div>
              );
            })}
            {langs.length < 4 && (
              <button
                type="button"
                data-testid="language-add-btn"
                onClick={() => setAdding((s) => !s)}
                className="inline-flex items-center gap-1 px-3 py-1.5 border border-dashed border-[#333] text-[#a0a0a0] hover:text-white hover:border-[#555] text-xs"
              >
                <Plus size={12} weight="bold" /> Add language
              </button>
            )}
          </div>
          {adding && loaded && (
            <div data-testid="language-add-panel" className="border border-[#222] bg-[#0a0a0a] p-3 mb-2">
              <p className="overline text-[#555] mb-2">// Pick from registry</p>
              <div className="flex flex-wrap gap-1">
                {remaining.map((l) => (
                  <button
                    type="button"
                    key={l.code}
                    data-testid={`language-add-option-${l.code}`}
                    onClick={() => add(l.code)}
                    className="text-xs px-2 py-1 border border-[#222] bg-[#050505] text-[#a0a0a0] hover:text-white hover:border-[#555] inline-flex items-center gap-1.5"
                  >
                    {l.is_fantasy && <Sparkle size={10} weight="fill" className="text-[#C77DFF]" />}
                    {l.name}
                    <span className="text-[#555] text-[10px]">{l.native}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          <p className="text-[#555] text-xs">
            First language = primary. Use ↑ to reorder. Fantasy languages get phonetic TTS — sounds otherworldly.
          </p>
        </div>

        {langs.length >= 2 && (
          <div>
            <label className="overline block mb-2 text-[#a0a0a0]">Language style</label>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5">
              {(registry.styles || []).map((s) => (
                <button
                  type="button"
                  key={s.code}
                  data-testid={`language-style-${s.code}`}
                  onClick={() => setStyle(s.code)}
                  className={`text-left p-3 border ${
                    style === s.code ? "border-[#00E5FF] text-white bg-[#0a0a0a]" : "border-[#222] text-[#a0a0a0]"
                  }`}
                >
                  <p className="overline text-[10px] mb-1">{s.label}</p>
                  <p className="text-xs text-[#a0a0a0] leading-relaxed">{s.desc}</p>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

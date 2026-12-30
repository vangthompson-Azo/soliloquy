import React from "react";

/**
 * Cinematic stage direction — renders the persona's physical actions extracted
 * from her dialogue. Styled like a screenplay direction: dim cyan, centered,
 * framed with hairline corner brackets.
 *
 * @param {string[]} actions  ordered list of action strings
 * @param {string}   [variant]  "block" (default) — full row block | "inline" — small chip
 */
export default function StageDirection({ actions, variant = "block" }) {
  if (!actions || actions.length === 0) return null;

  if (variant === "inline") {
    return (
      <div className="flex flex-wrap gap-1.5 mt-1" data-testid="stage-direction-inline">
        {actions.map((a, i) => (
          <span
            key={i}
            className="text-[10px] uppercase tracking-[0.15em] text-[#00E5FF] bg-[#00E5FF0d] border border-[#00E5FF33] px-2 py-0.5"
          >
            ◆ {a}
          </span>
        ))}
      </div>
    );
  }

  return (
    <div className="my-3 flex justify-center" data-testid="stage-direction-block">
      <div className="relative max-w-[80%] min-w-[60%] py-2 px-6">
        {/* Hairline corner brackets — screenplay-direction feel */}
        <span aria-hidden className="absolute left-0 top-0 w-3 h-3 border-l border-t border-[#00E5FF55]" />
        <span aria-hidden className="absolute right-0 top-0 w-3 h-3 border-r border-t border-[#00E5FF55]" />
        <span aria-hidden className="absolute left-0 bottom-0 w-3 h-3 border-l border-b border-[#00E5FF55]" />
        <span aria-hidden className="absolute right-0 bottom-0 w-3 h-3 border-r border-b border-[#00E5FF55]" />
        <div className="text-center">
          {actions.map((a, i) => (
            <p
              key={i}
              className="text-xs italic text-[#00E5FFcc] tracking-wide leading-relaxed"
              data-testid={`stage-direction-${i}`}
            >
              <span className="text-[#00E5FF66] not-italic mr-1">//</span>
              {a}
            </p>
          ))}
        </div>
      </div>
    </div>
  );
}

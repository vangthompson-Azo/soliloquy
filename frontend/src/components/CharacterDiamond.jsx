import React from "react";

/**
 * Landing-hero character diamond.
 *
 *      [Hannah]        ← top, "back": smallest, lower opacity, soft glow
 *  [Fedora][Geisha]    ← mid: left + right
 *     [Soliloquy]      ← bottom-center, "front": largest, fully opaque, on top
 *
 * Slots into the empty right side of the hero (col-span container). Pure CSS,
 * no extra libs; subtle float animation defined in App.css.
 */
export default function CharacterDiamond() {
  return (
    <div
      data-testid="character-diamond"
      className="relative w-full max-w-[460px] aspect-square mx-auto select-none pointer-events-none"
      aria-hidden="true"
    >
      {/* TOP — Hannah ("back") */}
      <figure
        data-testid="diamond-hannah"
        className="absolute top-0 left-1/2 -translate-x-1/2 w-[42%] aspect-square z-[10] opacity-70 char-float char-float-delay-0"
        style={{
          filter: "drop-shadow(0 0 22px rgba(0, 229, 255, 0.18))",
        }}
      >
        <img
          src="/char-hannah.png"
          alt=""
          className="w-full h-full object-contain"
          loading="eager"
        />
      </figure>

      {/* LEFT — Fedora gentleman */}
      <figure
        data-testid="diamond-fedora"
        className="absolute top-[28%] left-0 w-[52%] aspect-square z-[20] opacity-95 char-float char-float-delay-1"
        style={{
          filter: "drop-shadow(0 12px 28px rgba(0, 0, 0, 0.6))",
        }}
      >
        <img
          src="/char-gentleman.png"
          alt=""
          className="w-full h-full object-contain"
          loading="eager"
        />
      </figure>

      {/* RIGHT — Geisha */}
      <figure
        data-testid="diamond-geisha"
        className="absolute top-[28%] right-0 w-[52%] aspect-square z-[20] opacity-95 char-float char-float-delay-2"
        style={{
          filter: "drop-shadow(0 12px 28px rgba(0, 0, 0, 0.6))",
        }}
      >
        <img
          src="/char-geisha.png"
          alt=""
          className="w-full h-full object-contain"
          loading="eager"
        />
      </figure>

      {/* BOTTOM CENTER — Soliloquy face/logo ("front"). Anchored low against
          the diamond's bottom edge so the SOLILOQUY wordmark below has room.
          Pulled forward (z-40) so it reads as the focal point. No vertical
          drift like the side portraits — only a tight sway + tiny bounce. */}
      <figure
        data-testid="diamond-logo"
        className="absolute bottom-[2%] left-1/2 w-[50%] aspect-square z-[40] char-sway"
        style={{
          filter: "drop-shadow(0 18px 36px rgba(0, 229, 255, 0.32)) drop-shadow(0 0 24px rgba(0, 229, 255, 0.18)) drop-shadow(0 0 1px rgba(255, 255, 255, 0.1))",
        }}
      >
        <span className="block w-full h-full char-bounce-inner">
          <img
            src="/face-logo.png"
            alt=""
            className="w-full h-full object-contain"
            loading="eager"
          />
        </span>
      </figure>
    </div>
  );
}

/**
 * Server-Sent-Events client for the streaming turn endpoint.
 *
 * Parses `data: {...}\n\n` framed events. Calls `onEvent(evt)` for every parsed
 * JSON event. Returns `{ stream }` — call `stream(url, body)` to fire one request
 * and resolve when the stream ends.
 *
 * Uses fetch + credentials:include so the httpOnly auth cookie is sent. No third-
 * party SSE lib — the protocol is trivial.
 */
import { useCallback } from "react";

export default function useSSE() {
  const stream = useCallback(async (url, body, onEvent) => {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify(body || {}),
    });
    if (!res.ok || !res.body) {
      const detailText = (await res.text().catch(() => "")) || `HTTP ${res.status}`;
      // 451 = Mr. Royce hard block. Surface the structured warning via the
      // global custom-event the modal listens for, then throw a soft error so
      // the caller can simply toast or swallow it.
      if (res.status === 451) {
        try {
          const parsed = JSON.parse(detailText);
          const w = parsed?.detail?.royce;
          if (w && typeof window !== "undefined") {
            window.dispatchEvent(new CustomEvent("sl-royce-warning", { detail: w }));
          }
        } catch { /* fall through to generic error */ }
        const err = new Error("blocked_by_moderation");
        err.code = "ROYCE_BLOCKED";
        throw err;
      }
      throw new Error(detailText);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";
      for (const block of blocks) {
        const line = block.trim();
        if (!line.startsWith("data:")) continue;
        const payload = line.slice(5).trim();
        if (!payload) continue;
        let evt;
        try {
          evt = JSON.parse(payload);
        } catch {
          continue;
        }
        try {
          onEvent?.(evt);
        } catch {
          /* keep stream alive even if a handler throws */
        }
      }
    }
  }, []);

  return { stream };
}

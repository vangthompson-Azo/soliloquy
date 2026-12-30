// Centralised normaliser for API error `detail` payloads.
//
// FastAPI returns three different shapes for "detail":
//   1. A plain string  →  HTTPException(detail="Some message")
//   2. An array of validation objects  →  Pydantic 422 errors:
//        [{ type, loc, msg, input, ctx, url }, ...]
//   3. An object  →  e.g. {"royce": "<warning>"} for our moderation block
//
// Toasting (2) or (3) directly with sonner crashes React with
// "Objects are not valid as a React child" (real bug observed when
// uploading an oversized persona avatar). This helper always returns
// a printable string so every call site is safe.
export function detailToMessage(detail, fallback = "Request failed") {
  if (detail == null) return fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // Pydantic validation error list. Show the first issue + count.
    const first = detail[0] || {};
    const field = Array.isArray(first.loc) ? first.loc.filter((p) => p !== "body").join(".") : "";
    const msg = first.msg || first.type || "validation error";
    const suffix = detail.length > 1 ? ` (+${detail.length - 1} more)` : "";
    return field ? `${field}: ${msg}${suffix}` : `${msg}${suffix}`;
  }
  if (typeof detail === "object") {
    // Object-shaped detail (e.g. {royce: "..."}). Prefer a string-valued field.
    for (const v of Object.values(detail)) {
      if (typeof v === "string" && v) return v;
    }
    try {
      return JSON.stringify(detail);
    } catch {
      return fallback;
    }
  }
  return String(detail);
}

// Convenience helper for the common `axios catch (err) → toast` idiom.
export function errorMessage(err, fallback = "Request failed") {
  return detailToMessage(err?.response?.data?.detail, fallback);
}

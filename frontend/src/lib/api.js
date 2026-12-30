import axios from "axios";
import { detailToMessage } from "./errors";

// Production = call the API on the same origin (frontend + backend behind the same domain).
// Preview / localhost = use the REACT_APP_BACKEND_URL env var baked at build time.
const BASE = (() => {
  if (typeof window !== "undefined") {
    const host = window.location.hostname;
    const isPreview = host.includes("preview.emergentagent.com");
    const isLocal = host === "localhost" || host === "127.0.0.1";
    if (!isPreview && !isLocal) {
      return window.location.origin;
    }
  }
  return process.env.REACT_APP_BACKEND_URL || "";
})();

export const API = `${BASE}/api`;

// Auth is now in httpOnly cookies — withCredentials sends them with every same-origin/CORS request.
const api = axios.create({ baseURL: API, withCredentials: true });


// --- Refresh-token rotation -------------------------------------------------
// Single-flight: if a refresh call is in flight, every other 401-driven retry
// awaits the same promise. This prevents N parallel requests after a session
// nap from each minting their own refresh.
let refreshInFlight = null;

async function performRefresh() {
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = axios
    .post(`${API}/auth/refresh`, null, { withCredentials: true })
    .then((r) => r.data)
    .catch((e) => { throw e; })
    .finally(() => { refreshInFlight = null; });
  return refreshInFlight;
}


api.interceptors.response.use(
  (r) => r,
  async (err) => {
    const status = err?.response?.status;
    const original = err?.config;

    // Normalise `detail` to a plain string IMMEDIATELY so every downstream
    // `toast.error(err.response.data.detail || ...)` is safe to render. Without
    // this, a Pydantic 422 (detail = array of objects) crashes React with
    // "Objects are not valid as a React child" and blanks the whole page.
    // The original detail is preserved as `_detailRaw` for the few callers
    // that need the structured form.
    if (err?.response?.data && err.response.data.detail !== undefined) {
      const raw = err.response.data.detail;
      if (typeof raw !== "string") {
        err.response.data._detailRaw = raw;
        err.response.data.detail = detailToMessage(raw, "Request failed");
      }
    }

    // Mr. Royce — 451 Unavailable For Legal Reasons is our hard-block channel.
    if (status === 451) {
      const warning = err?.response?.data?._detailRaw?.royce || err?.response?.data?.detail;
      if (warning && typeof window !== "undefined") {
        try {
          window.dispatchEvent(new CustomEvent("sl-royce-warning", { detail: warning }));
        } catch { /* ignore */ }
      }
    }

    if (status !== 401 || !original || original._refreshRetried) {
      return Promise.reject(err);
    }

    // Don't try to refresh the refresh endpoint itself, or /auth/me probe on
    // a logged-out visitor (public surfaces fire this and expect 401).
    const url = (original.url || "").toString();
    if (url.endsWith("/auth/refresh") || url.endsWith("/auth/login") || url.endsWith("/auth/register")) {
      return Promise.reject(err);
    }

    try {
      await performRefresh();
      original._refreshRetried = true;
      return api.request(original);
    } catch {
      // Refresh failed — treat as a real logout.
      try { localStorage.removeItem("pf_user"); } catch { /* ignore */ }
      if (typeof window !== "undefined" && window.location.pathname.startsWith("/app/")) {
        window.location.href = "/auth";
      }
      return Promise.reject(err);
    }
  },
);

export default api;

/**
 * Shared KangriNAV API client.
 *
 * Production builds default to the public KangriNAV API; local dev/preview
 * talks to the backend on this machine. VITE_API_URL overrides both.
 */
const LOCAL_API = "http://127.0.0.1:7860";
const PUBLIC_API = "https://kangrinav-api.vercel.app";
const isLocalHost =
  typeof window !== "undefined" && /^(localhost|127\.0\.0\.1|\[::1\])$/.test(window.location.hostname);

export const API_URL = (import.meta.env.VITE_API_URL || (isLocalHost ? LOCAL_API : PUBLIC_API)).replace(/\/+$/, "");

function extractError(data, status) {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => `${(d.loc || []).slice(1).join(".") || "request"}: ${d.msg}`)
      .join("; ");
  }
  return `Request failed (HTTP ${status})`;
}

/** fetch() rejects on network failure; tag that case so screens can degrade honestly. */
async function request(url, options) {
  try {
    return await fetch(url, options);
  } catch (e) {
    if (e?.name === "AbortError") throw e;
    const err = new Error("Kangri Core is unreachable right now. Check your connection and try again.");
    err.network = true;
    throw err;
  }
}

/** Every call from this app identifies as the citizen surface. */
export const AUDIENCE_HEADERS = { "X-Kangri-Audience": "citizen" };

export async function getJson(path, signal) {
  const res = await request(`${API_URL}${path}`, { headers: AUDIENCE_HEADERS, signal });
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* non-JSON error body */
  }
  if (!res.ok) throw new Error(extractError(data, res.status));
  return data;
}

export async function postJson(path, body, signal) {
  const res = await request(`${API_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...AUDIENCE_HEADERS },
    body: JSON.stringify(body ?? {}),
    signal,
  });
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* non-JSON error body */
  }
  if (!res.ok) throw new Error(extractError(data, res.status));
  return data;
}

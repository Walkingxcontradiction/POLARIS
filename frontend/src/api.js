/** Backend base URL, baked in at build time. */
export const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:7860").replace(/\/+$/, "");

/** Turn a FastAPI error body (string or validation list) into one line of text. */
export function extractError(data, status) {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => `${(d.loc || []).slice(1).join(".") || "request"}: ${d.msg}`)
      .join("; ");
  }
  return `Request failed (HTTP ${status})`;
}

/** The twin carries Snow Lab, so it calls Core as the research surface. */
export const AUDIENCE_HEADERS = { "X-Kangri-Audience": "research" };

/** POST JSON and parse the response, throwing a readable Error on failure. */
export async function postJson(path, body, signal) {
  const res = await fetch(`${API_URL}${path}`, {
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

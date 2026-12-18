/**
 * On-device natural-language command parser for KangriNAV's navigation bar.
 *
 * This is a small rule-based parser — intents (nearest hospital, nearest
 * clinic, go to a place, where am I, how deep is the snow, how long, reset,
 * help) plus fuzzy entity matching against the mapped places and mapped health
 * facilities the app already holds. It is not a language model and calls no
 * service: the same words always give the same instruction, and it can only
 * choose among things that are actually in the app.
 */

const STOP = new Set([
  "a", "an", "the", "to", "at", "in", "on", "of", "for", "from", "me", "my", "i", "im", "i'm", "am",
  "is", "are", "it", "this", "that", "here", "there", "please", "can", "you", "could", "would",
  "take", "bring", "get", "go", "going", "navigate", "route", "way", "show", "find", "want", "need",
  "how", "do", "does", "what", "which", "where", "s", "let", "us", "lets", "now", "right", "start",
  "drive", "walk", "head", "move", "put", "set", "nearest", "closest", "near", "close", "some",
  "any", "have", "has", "there", "s", "ok", "okay", "hey", "hi", "hello",
]);

/** Words that describe a kind of facility rather than a particular one. */
const GENERIC_HEALTH = new Set([
  "hospital", "hospitals", "clinic", "clinics", "doctor", "doctors", "medical", "health", "healthcare",
  "care", "aid", "first", "emergency", "phc", "chc", "subcentre", "subcenter", "centre", "center",
  "nursing", "home", "sick", "injured", "hurt", "wounded", "treatment", "help",
]);

export function normalize(text) {
  return String(text || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9\s']/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function tokens(text) {
  return normalize(text).split(" ").filter(Boolean);
}

function levenshtein(a, b) {
  if (a === b) return 0;
  if (!a.length) return b.length;
  if (!b.length) return a.length;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    for (let j = 1; j <= b.length; j++) {
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    prev = cur;
  }
  return prev[b.length];
}

/** Does one query word match one name word (exact, prefix, or one typo)? */
function wordMatch(q, n) {
  if (q === n) return 2;
  if (q.length >= 4 && n.length >= 4) {
    if (n.startsWith(q) || q.startsWith(n)) return 1.5;
    if (q.length >= 5 && levenshtein(q, n) <= 1) return 1;
  }
  return 0;
}

/** Mean of the best word match for each query word (0..2), plus the word count. */
function nameScore(qWords, nameWords) {
  if (!qWords.length || !nameWords.length) return { score: 0, covered: 0 };
  let total = 0;
  let covered = 0;
  for (const q of qWords) {
    let best = 0;
    for (const n of nameWords) best = Math.max(best, wordMatch(q, n));
    total += best;
    if (best > 0) covered += 1;
  }
  return { score: total / qWords.length, covered };
}

/**
 * Best fuzzy match for `qWords` among `items` ({name, kind, data}).
 * Accepts only names with every query word matched, or (for a single word)
 * one clear typo-level match, and prefers names with fewer extra words.
 */
export function bestMatch(qWords, items) {
  if (!qWords.length) return null;
  let best = null;
  for (const item of items) {
    const nWords = tokens(item.name);
    const { score, covered } = nameScore(qWords, nWords);
    const full = covered === qWords.length;
    const typoOnly = !full && qWords.length === 1 && qWords[0].length >= 5 && score >= 0.95;
    if (!full && !typoOnly) continue;
    const extra = nWords.length - covered;
    const rank = score * 10 - extra * 0.6;
    if (!best || rank > best.rank) best = { item, rank, extra, full };
  }
  return best;
}

function facilityItems(hubs) {
  return (hubs || []).map((h) => ({
    name: h.name,
    kind: h.type === "Hospital" && !h.nursing_home ? "hospital" : "clinic",
    data: h,
  }));
}

function placeItems(places) {
  return (places || []).map((p) => ({ name: p.name, kind: "place", data: p }));
}

function genericWordsRemoved(qWords) {
  return qWords.filter((w) => !GENERIC_HEALTH.has(w));
}

/**
 * Parse one command.
 *
 * Returns one of:
 *   { type: "sos" }                                   route to the nearest hospital from GPS / your pin
 *   { type: "hospital" }                              route to the nearest mapped hospital
 *   { type: "hub", hub }                              route to a named mapped hospital or clinic
 *   { type: "care" }                                  back to the best mapped place for care
 *   { type: "place", place }                          move "you" to a known place
 *   { type: "locate" } / { type: "depth" } / { type: "eta" } / { type: "reset" } / { type: "help" }
 *   { type: "unknown", suggestions: [string] }
 */
export function interpretNav(text, { places = [], hubs = [], currentName = "" } = {}) {
  const raw = normalize(text);
  if (!raw) return { type: "unknown", suggestions: [] };

  const fac = facilityItems(hubs);
  const plc = placeItems(places);

  // ---- 1. SOS / emergency ------------------------------------------------
  if (/\b(sos|mayday|emergency|accident|rescue)\b/.test(raw) || /\bhelp me\b/.test(raw)) {
    return { type: "sos" };
  }
  // ---- 2. identity / orientation questions --------------------------------
  if (/\bwhere am i\b/.test(raw) || /\blocate me\b/.test(raw) || /\bmy location\b/.test(raw) || /\bwhat place is this\b/.test(raw)) {
    return { type: "locate" };
  }
  // ---- 3. depth / conditions ----------------------------------------------
  if (/\bhow deep\b/.test(raw) || /\bsnow ?depth\b/.test(raw) || /\bhow much snow\b/.test(raw) || /\blaying snow\b/.test(raw) || /\bsnowing\b/.test(raw)) {
    return { type: "depth" };
  }
  // ---- 4. how long / how far ----------------------------------------------
  if (/\bhow long\b/.test(raw) || /\bhow far\b/.test(raw) || /\beta\b/.test(raw) || /\btravel time\b/.test(raw) || /\bhow many minutes\b/.test(raw)) {
    return { type: "eta" };
  }
  // ---- 5. back to the forecast / best care --------------------------------
  if (/^(reset|clear|restart|default|forecast|forecast as issued|as issued|cancel|never mind|nevermind)\b/.test(raw)
    || /\b(back to (the )?forecast|forecast as issued|reset (the )?(depth|snow|what-if|whatif)|as issued|clear what-?if|best care|recommended care)\b/.test(raw)) {
    return { type: "reset" };
  }
  // ---- 6. help -------------------------------------------------------------
  if (/^(help|commands|menu)\b/.test(raw) || /\bwhat can (you|i) (do|say)\b/.test(raw)) {
    return { type: "help" };
  }

  const qWords = tokens(raw).filter((w) => !STOP.has(w));
  const specific = genericWordsRemoved(qWords);
  const saysHospital = /\bhospitals?\b/.test(raw);
  const saysClinic = /\b(clinics?|doctor|first aid|phc|chc|medical|health|care|nursing|subcent(er|re))\b/.test(raw);

  // ---- 7. a specific named health facility --------------------------------
  // The words must identify one facility: either two or more specific words
  // ("sub district hospital"), or one specific word that is not a place name
  // ("sahara", "phc gulmarg"). "hospital near Gulmarg" names a kind, not one.
  const hubHit = specific.length ? bestMatch(specific, fac) : null;
  const hubFull = Boolean(hubHit && hubHit.full);
  const placeHit = qWords.length ? bestMatch(qWords, plc) : null;
  const placeFull = Boolean(placeHit && placeHit.full) && !qWords.every((w) => GENERIC_HEALTH.has(w));

  if (hubFull && (specific.length >= 2 || !placeFull)) {
    // A clinic matched when a hospital was asked for is not the named target:
    // "nearest hospital to Gulmarg" stays a request for the nearest hospital.
    if (!saysHospital || hubHit.item.kind === "hospital") {
      return { type: "hub", hub: hubHit.item.data };
    }
  }
  // ---- 8. a known place ---------------------------------------------------
  if (placeFull && !saysHospital && !saysClinic) return { type: "place", place: placeHit.item.data };

  // ---- 9. nearest hospital / clinic / care --------------------------------
  if (saysHospital) return { type: "hospital" };
  if (saysClinic) return { type: "care" };
  if (placeFull) return { type: "place", place: placeHit.item.data };
  if (hubFull) return { type: "hub", hub: hubHit.item.data };

  // ---- 10. unidentified ---------------------------------------------------
  const guess = bestMatch(qWords, [...plc, ...fac]);
  const suggestions = [];
  if (guess) suggestions.push(guess.item.name);
  for (const p of places.slice(0, 3)) {
    if (!suggestions.includes(p.name)) suggestions.push(p.name);
  }
  suggestions.push("Nearest hospital");
  return { type: "unknown", suggestions: suggestions.slice(0, 4), currentName };
}

/** Straight-line distance in metres between two lat/lng points (for "where am I"). */
export function metresBetween(a, b) {
  const R = 6371000;
  const rad = (d) => (d * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat);
  const dLng = rad(b.lng - a.lng);
  const s =
    Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(s)));
}

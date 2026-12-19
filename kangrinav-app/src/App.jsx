import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getJson, postJson } from "./api.js";
import { basisLine, cacheSituation, forecastLine, fmtUtc, provenanceLine, readCachedSituation } from "./core.js";
import RouteMap from "./RouteMap.jsx";
import NavHero from "./NavHero.jsx";
import { interpretNav, metresBetween } from "./navlang.js";
import { fmtDistance } from "./ui.js";
import {
  AiCard,
  AlternativesList,
  CareCard,
  DelayCard,
  DepthControl,
  ForecastCard,
  LAB_URL,
  NearestHospital,
  OutlookCard,
  PlacePicker,
  TWIN_URL,
} from "./cards.jsx";

/** Accepted area for shared links (same bounds as the KangriNAV twin). */
const BOUNDS = { minLat: 33.92, maxLat: 34.27, minLng: 74.21, maxLng: 74.55 };
const MAX_DEPTH = 100;

/** Which mapped destination the returned route leads to: "care" | "hospital" | hub id. */
const DEFAULT_DEST = "care";

function inArea(lat, lng) {
  return lat >= BOUNDS.minLat && lat <= BOUNDS.maxLat && lng >= BOUNDS.minLng && lng <= BOUNDS.maxLng;
}

/**
 * Rough coordinate check used only to word the "you are not in …" warning for
 * a GPS position outside the mapped study area. It is a bounding box, not a
 * border database — the message says so.
 */
function roughRegion(lat, lng) {
  const inIndia = lat >= 6.5 && lat <= 37.6 && lng >= 68.0 && lng <= 97.5;
  const inJk = lat >= 32.2 && lat <= 37.3 && lng >= 73.4 && lng <= 80.6;
  return { inIndia, inJk };
}

/** Plain-words warning for a real GPS position outside the Gulmarg study area. */
function outsideGpsText(lat, lng) {
  const km = metresBetween({ lat, lng }, { lat: 34.04897, lng: 74.39212 }) / 1000;
  const kmTxt = km >= 10 ? `${Math.round(km).toLocaleString("en-GB")} km` : `${Math.round(km)} km`;
  const { inIndia, inJk } = roughRegion(lat, lng);
  const where = !inIndia
    ? "That is outside India"
    : !inJk
      ? "That is in India but outside Jammu & Kashmir"
      : "That is in Jammu & Kashmir but outside the Gulmarg–Baramulla–Tangmarg study area";
  return `Your device's GPS position is ${lat.toFixed(3)}, ${lng.toFixed(3)}: about ${kmTxt} from Gulmarg Market. ${where} (a rough check from the coordinates), and outside the mapped study area the model covers, so there is no mapped road to route from.`;
}

/** Why the browser could not give a position. */
/** GPS fixes worse than this are routed but flagged: the pin may be on the wrong road. */
const GPS_POOR_ACCURACY_M = 250;

/** Warning sentence for a coarse GPS fix, or "". */
function gpsAccuracyText(acc) {
  if (!Number.isFinite(acc)) return "This device did not report how accurate the GPS fix is, so check the pin on the map.";
  if (acc > GPS_POOR_ACCURACY_M)
    return `GPS accuracy is poor (±${Math.round(acc)} m): the pin may be on the wrong road or slope. Check it on the map and tap your real position if it is off.`;
  return "";
}

function gpsFailText(reason) {
  if (reason === "unsupported") return "This browser has no location (GPS) support.";
  if (reason === "denied") return "Location permission was declined, so GPS could not place you.";
  if (reason === "timeout") return "GPS timed out without a position.";
  return "GPS could not get a position on this device.";
}

/** Read a hand-off from KangriLAB or the twin: ?lat=…&lng=…&cm=… */
function readLink() {
  try {
    const q = new URLSearchParams(window.location.search);
    if (!q.has("cm") && !(q.has("lat") && q.has("lng"))) return null;
    const cmRaw = q.has("cm") ? Number(q.get("cm")) : NaN;
    const cm = Number.isFinite(cmRaw) ? Math.max(0, Math.min(MAX_DEPTH, Math.round(cmRaw))) : null;
    const lat = Number(q.get("lat"));
    const lng = Number(q.get("lng"));
    let point = null;
    if (
      Number.isFinite(lat) &&
      Number.isFinite(lng) &&
      lat >= BOUNDS.minLat &&
      lat <= BOUNDS.maxLat &&
      lng >= BOUNDS.minLng &&
      lng <= BOUNDS.maxLng
    ) {
      point = { lat, lng };
    }
    return { cm, point };
  } catch {
    return null;
  }
}
const LINK = readLink();

function matchesPreset(places, lat, lng) {
  return (places || []).find((p) => Math.abs(p.lat - lat) < 6e-4 && Math.abs(p.lng - lng) < 6e-4) || null;
}

/* --------------------------------------------------------------------- shell */

function Brand() {
  return (
    <span className="flex min-w-0 items-center gap-2.5">
      <span className="brand-mark flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px]" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
          <path d="M3 18.5 9.6 7.2 13.3 13.6 15.8 9.6 21 18.5" stroke="#ffffff" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
          <circle cx="18.4" cy="5.8" r="2" fill="#ffffff" />
        </svg>
      </span>
      <span className="flex min-w-0 flex-col items-start">
        <span className="font-display text-[19px] font-semibold leading-none tracking-[0.04em] text-white">
          Kangri<span className="bg-gradient-to-r from-[#7dd3fc] to-[#38bdf8] bg-clip-text text-transparent">NAV</span>
        </span>
        <span className="mt-1.5 whitespace-nowrap font-mono text-[7.5px] font-medium uppercase leading-none tracking-[0.15em] text-[#8b9cb5]">
          Gulmarg winter help · phone app
        </span>
      </span>
    </span>
  );
}

function Frame({ children, stickyBar }) {
  return (
    <div className="phone-bg relative flex min-h-[100svh] flex-col overflow-x-hidden font-sans text-ink">
      <header className="sticky top-0 z-[900] border-b border-white/[0.07] bg-[#070c18]/90 backdrop-blur-md">
        <div className="mx-auto flex w-full max-w-[520px] items-center justify-between gap-2 px-4 py-2.5">
          <a href="/" aria-label="KangriNAV phone app home" className="flex min-w-0 items-center text-left">
            <Brand />
          </a>
          <a
            href={LAB_URL}
            className="chip min-h-[38px] shrink-0 border-[#c4b5fd]/45 px-3 py-1.5 text-[8px] text-[#e4dcff] transition hover:border-[#c4b5fd] hover:bg-violet hover:text-[#12082b]"
          >
            KangriLAB ↗
          </a>
        </div>
      </header>
      <main className="relative z-10 mx-auto flex w-full max-w-[520px] flex-1 flex-col gap-3 px-3.5 pb-28 pt-3.5 sm:px-4">{children}</main>
      {stickyBar}
    </div>
  );
}

/* ---------------------------------------------------------------------- app */

export default function App() {
  // ---- shared situation (cached forecast + fixed reference places) ----
  const [situation, setSituation] = useState(null);
  const [sitError, setSitError] = useState(null);
  const [sitCached, setSitCached] = useState(null);
  const [sitSeq, setSitSeq] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setSitError(null);
    setSitCached(null);
    getJson("/v1/situation")
      .then((d) => {
        if (cancelled) return;
        if (!d || d.available === false) throw new Error(d?.reason || "Situation is not available");
        setSituation(d);
        cacheSituation(d);
      })
      .catch((e) => {
        if (cancelled) return;
        // Core unreachable: fall back to the last situation cached on this
        // device, clearly labelled. Never fabricate a prediction.
        if (e?.network) {
          const cached = readCachedSituation();
          if (cached) {
            setSituation(cached.data);
            setSitCached({ savedAt: cached.savedAt });
            return;
          }
        }
        setSitError(e.message || "Could not reach Kangri Core");
      });
    return () => {
      cancelled = true;
    };
  }, [sitSeq]);

  const places = situation?.places || [];
  const forecast = situation?.forecast || null;
  const forecastCm = situation ? Math.min(MAX_DEPTH, Math.max(0, Math.round(Number(situation.lying_snow_cm) || 0))) : null;

  // ---- user inputs: place, lying snow depth, hypothetical chains ----
  const [placeId, setPlaceId] = useState("market");
  const [customPoint, setCustomPoint] = useState(null);
  const [depth, setDepth] = useState(null);
  const [fromLink, setFromLink] = useState(false);
  const [chains, setChains] = useState(false);

  // Apply a KangriLAB / twin hand-off once the place list is known.
  useEffect(() => {
    if (!situation) return;
    if (LINK?.cm != null) {
      setDepth((d) => (d == null ? LINK.cm : d));
      setFromLink(true);
    }
    if (LINK?.point) {
      const preset = matchesPreset(places, LINK.point.lat, LINK.point.lng);
      if (preset) setPlaceId(preset.id);
      else {
        setCustomPoint({ id: "shared", name: "Shared point", note: `${LINK.point.lat.toFixed(3)}, ${LINK.point.lng.toFixed(3)} · from a link`, lat: LINK.point.lat, lng: LINK.point.lng });
        setPlaceId("shared");
      }
    }
    setDepth((d) => (d == null ? Math.min(MAX_DEPTH, Math.max(0, Math.round(Number(situation.lying_snow_cm) || 0))) : d));
    // Only when the situation first arrives; later user edits win.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [situation]);

  const allPlaces = useMemo(() => [...places, ...(customPoint ? [customPoint] : [])], [places, customPoint]);
  const place = allPlaces.find((p) => p.id === placeId) || allPlaces[0] || null;
  const effectiveDepth = depth == null ? forecastCm : depth;

  // ---- the map: where you are, mapped health facilities, and the route ----
  const [hubs, setHubs] = useState([]);
  const [navDest, setNavDest] = useState(DEFAULT_DEST);
  const [ask, setAsk] = useState("");
  const [reply, setReply] = useState(null);
  const [view, setView] = useState({ mode: "home", key: 0 });
  const [locating, setLocating] = useState(false);
  const viewSeq = useRef(1);
  const nextView = useCallback((v) => {
    viewSeq.current += 1;
    setView({ ...v, key: viewSeq.current });
  }, []);

  useEffect(() => {
    let cancelled = false;
    getJson("/v1/hubs")
      .then((d) => {
        if (cancelled) return;
        // Only medical facilities are drawn and routable; police posts are not places for care.
        setHubs((d?.hubs || []).filter((h) => h.type === "Hospital" || h.type === "Clinic"));
      })
      .catch(() => {
        /* the map still works without facility dots */
      });
    return () => {
      cancelled = true;
    };
  }, [sitSeq]);

  // ---- simulate: one scenario for the chosen place, depth and destination ----
  const [result, setResult] = useState(null);
  const [simState, setSimState] = useState({ loading: false, error: null });
  const simKey = place && effectiveDepth != null ? `${place.lat}|${place.lng}|${Math.round(effectiveDepth)}|${chains ? 1 : 0}|${navDest}` : null;

  useEffect(() => {
    if (simKey == null) return undefined;
    const ctrl = new AbortController();
    const timer = window.setTimeout(async () => {
      setSimState({ loading: true, error: null });
      try {
        const data = await postJson(
          "/v1/simulate",
          {
            lat: place.lat,
            lng: place.lng,
            snowfall_cm: Math.round(Number(effectiveDepth)),
            has_chains: chains,
            destination: navDest,
          },
          ctrl.signal
        );
        setResult(data);
        setSimState({ loading: false, error: null });
      } catch (e) {
        if (e.name === "AbortError") return;
        // Do not leave a previous scenario's numbers on screen as if they
        // answered this one: clear them and say what happened.
        setResult(null);
        setSimState({ loading: false, error: e.message || "Simulation failed" });
      }
    }, 220);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
    // simKey captures every input to /simulate.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [simKey]);

  // The destination block for the route the user asked for ("care", "hospital"
  // or a named facility id). While a new destination is still loading this is
  // null, so nothing from the previous destination is shown as if it answered.
  const destInfo = result?.destination && result.destination.requested === navDest ? result.destination : null;
  // A pin the user tapped on the map and still has selected: SOS routes from it.
  // (A pin set by "Use my GPS", a shared link or a preset place is not a tapped pin,
  // so SOS reads real GPS instead.)
  const tappedPin = customPoint && customPoint.id === "pin" && customPoint.source === "tap" && placeId === "pin" ? customPoint : null;

  // ---- map + plain-words navigation handlers -------------------------------
  const nearestPlace = useCallback(
    (lat, lng) => {
      let best = null;
      let bestM = Infinity;
      for (const p of places) {
        const m = metresBetween({ lat, lng }, { lat: p.lat, lng: p.lng });
        if (m < bestM) {
          bestM = m;
          best = p;
        }
      }
      return { place: best, metres: bestM };
    },
    [places]
  );

  /** Set "you" to a tapped or GPS point. Returns what was set, or null if outside the mapped area. */
  const acceptPoint = useCallback(
    (lat, lng, source, accuracyM) => {
      if (!inArea(lat, lng)) return null;
      const near = nearestPlace(lat, lng);
      const close = Boolean(near.place && near.metres < 260);
      const name = source === "gps" ? "Your GPS position" : close ? near.place.name : "Tapped on the map";
      const bits = [
        `${lat.toFixed(4)}, ${lng.toFixed(4)}`,
        source === "gps" ? `from this device's GPS${Number.isFinite(accuracyM) ? ` ±${Math.round(accuracyM)} m` : ""}` : "tapped on the map",
      ];
      if (close && near.place) bits.push(`${fmtDistance(near.metres)} from ${near.place.name}`);
      // `source` records HOW the point was set: SOS routes from a point the
      // user tapped, but always re-reads real GPS when there is no tapped pin.
      setCustomPoint({ id: "pin", name, note: bits.join(" · "), lat, lng, source });
      setPlaceId("pin");
      setFromLink(false);
      // Fit the route from this point once the model has answered it; until
      // then leave the view where it is so no stale route is framed.
      nextView({ mode: "route" });
      return { name, near, close };
    },
    [nearestPlace, nextView]
  );

  /**
   * Ask the browser for a position. Calls onOk(info, lat, lng, accuracy) when
   * the device is inside the mapped area, or onFail({ reason, lat, lng }) with
   * reason "outside" | "denied" | "timeout" | "unavailable" | "unsupported".
   */
  const gpsLocate = useCallback(
    (onOk, onFail) => {
      if (typeof navigator === "undefined" || !navigator.geolocation) {
        onFail({ reason: "unsupported" });
        return;
      }
      setLocating(true);
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          setLocating(false);
          const lat = Number(pos.coords.latitude);
          const lng = Number(pos.coords.longitude);
          const acc = Number(pos.coords.accuracy);
          if (!inArea(lat, lng)) {
            onFail({ reason: "outside", lat, lng });
            return;
          }
          const info = acceptPoint(lat, lng, "gps", acc);
          if (info) onOk(info, lat, lng, acc);
          else onFail({ reason: "outside", lat, lng });
        },
        (err) => {
          setLocating(false);
          onFail({ reason: err?.code === 1 ? "denied" : err?.code === 3 ? "timeout" : "unavailable" });
        },
        // maximumAge 0: always ask for the device's current position, never a cached one.
        { enableHighAccuracy: true, timeout: 9000, maximumAge: 0 }
      );
    },
    [acceptPoint]
  );

  const onGps = () => {
    gpsLocate(
      (info, lat, lng, acc) =>
        setReply({
          kind: "info",
          text: `GPS placed you at ${lat.toFixed(4)}, ${lng.toFixed(4)}${
            Number.isFinite(acc) ? ` (±${Math.round(acc)} m)` : ""
          }${info.close ? `, at ${info.near.place.name}` : info.near.place ? `, ${fmtDistance(info.near.metres)} from ${info.near.place.name}` : ""}. The model now routes from there.${
            gpsAccuracyText(acc) ? ` ${gpsAccuracyText(acc)}` : ""
          }`,
        }),
      (fail) =>
        setReply({
          kind: "error",
          text:
            fail.reason === "outside"
              ? `${outsideGpsText(fail.lat, fail.lng)} Tap the map where you are instead.`
              : `${gpsFailText(fail.reason)} Tap the map where you are instead.`,
        })
    );
  };

  const onPick = (latlng) => {
    const { lat, lng } = latlng;
    if (!inArea(lat, lng)) {
      setReply({
        kind: "error",
        text: "That spot is outside the mapped study area (Gulmarg and the Baramulla–Tangmarg corridor), so the model cannot route from it.",
      });
      return;
    }
    const info = acceptPoint(lat, lng, "tap");
    if (!info) return;
    setReply({
      kind: "info",
      text: info.close
        ? `You are at ${info.near.place.name} (${lat.toFixed(4)}, ${lng.toFixed(4)}). The model snaps the pin to the nearest mapped road and routes to the best mapped place for care.`
        : `Tapped point ${lat.toFixed(4)}, ${lng.toFixed(4)}: ${fmtDistance(info.near.metres)} from ${info.near.place.name}. The model snaps the pin to the nearest mapped road and routes to the best mapped place for care.`,
    });
  };

  const gotoHospital = (fromLabel, extra, kind = "sos") => {
    setNavDest("hospital");
    nextView({ mode: "route" });
    setReply({
      kind,
      text: `SOS is routing only: it does not call, alert or dispatch anyone.${extra ? ` ${extra}` : ""} The line on the map is the modelled drive-and-walk route from ${fromLabel} to the nearest mapped hospital under ${Math.round(
        Number(effectiveDepth)
      )} cm of lying snow; times are in Step 4 and Step 5 below. In a real emergency, tap Call 112 above to open your phone's dialler and call the local authorities.`,
    });
  };

  /**
   * SOS routing. A point the user tapped on the map is honoured ("route from
   * that location"); with no tapped pin SOS ALWAYS reads the device's real
   * GPS position. If the device is outside the mapped area (for example not in
   * India, or not in Jammu & Kashmir) SOS says so and leaves the route alone —
   * it does not quietly route from the place shown in Step 2.
   */
  const onSos = () => {
    if (tappedPin) {
      gotoHospital(
        `the point you tapped (${Number(tappedPin.lat).toFixed(4)}, ${Number(tappedPin.lng).toFixed(4)})`,
        ""
      );
      return;
    }
    // The optional follow-up chip names the preset place (Gulmarg Market by
    // default), never "Your GPS position": it is an explicit what-if from a
    // chosen place, not a silent stand-in for the user's real location.
    const fallbackPlace = places.find((p) => p.id === placeId && p.id !== "pin") || places[0];
    const fallback = fallbackPlace ? [`Route from ${fallbackPlace.name} instead`] : [];
    gpsLocate(
      (info, lat, lng, acc) =>
        gotoHospital(
          `your GPS position (${lat.toFixed(4)}, ${lng.toFixed(4)}${Number.isFinite(acc) ? `, ±${Math.round(acc)} m` : ""})`,
          gpsAccuracyText(acc)
        ),
      (fail) => {
        const chipNote = fallbackPlace
          ? `, or route from ${fallbackPlace.name} instead (a what-if from a chosen place, not your location).`
          : ".";
        if (fail.reason === "outside") {
          setReply({
            kind: "sos",
            text: `${outsideGpsText(fail.lat, fail.lng)} SOS has not changed the route. If this is a real emergency, tap Call 112 above to open your phone's dialler (India's ERSS number). You can tap the map where you are, then press SOS again${chipNote}`,
            suggestions: fallback,
          });
          return;
        }
        setReply({
          kind: "sos",
          text: `SOS needs your location to route from where you really are. ${gpsFailText(fail.reason)} Tap the map where you are, then press SOS again${chipNote}`,
          suggestions: fallback,
        });
      }
    );
  };

  const onHub = (h) => {
    setNavDest(h.id);
    nextView({ mode: "route" });
    setReply({
      kind: "info",
      text: `Routing to ${h.name} (${h.nursing_home ? "nursing home, not a hospital" : h.type}), the facility you picked on the map. It is an OpenStreetMap community record (checked against OSM; not proof it is open or staffed); the line is the modelled route under ${Math.round(
        Number(effectiveDepth)
      )} cm of lying snow.`,
    });
  };

  const onAsk = (text) => {
    const command = String(text || "").trim();
    if (!command) return;
    setAsk("");
    // Follow-up chip shown by an SOS GPS warning: "Route from <place> instead".
    const fromMatch = /^route from (.+?) instead$/i.exec(command);
    if (fromMatch) {
      const wanted = fromMatch[1].trim().toLowerCase();
      const target = places.find((p) => p.name.toLowerCase() === wanted);
      if (target) {
        setPlaceId(target.id);
        setNavDest("hospital");
        setFromLink(false);
        nextView({ mode: "route" });
        setReply({
          kind: "info",
          text: `Routing from ${target.name} (the place you selected, not your GPS) to the nearest mapped hospital under ${Math.round(
            Number(effectiveDepth)
          )} cm of lying snow. This is a what-if from a chosen place; SOS itself uses your real position unless you tap a point on the map.`,
        });
        return;
      }
    }
    const res = interpretNav(command, { places, hubs, currentName: place?.name || "" });
    const cm = Math.round(Number(effectiveDepth));
    if (res.type === "sos" || res.type === "hospital") {
      // "Nearest hospital" / SOS: same rule as the button — from a tapped pin
      // if there is one, otherwise from real GPS, never a clinic.
      onSos();
      return;
    }
    if (res.type === "hub") {
      const h = res.hub;
      setNavDest(h.id);
      nextView({ mode: "route" });
      setReply({
        kind: "info",
        text: `Routing to ${h.name} (${h.nursing_home ? "nursing home, not a hospital" : h.type}). It is an OpenStreetMap community record (checked against OSM, but that does not confirm it is open or staffed); the line is the modelled route under ${cm} cm of lying snow.`,
      });
      return;
    }
    if (res.type === "care") {
      setNavDest(DEFAULT_DEST);
      nextView({ mode: "route" });
      setReply({
        kind: "info",
        text: `Routing to the best mapped place for care at ${cm} cm lying snow: the recommendation is in Step 3 below.`,
      });
      return;
    }
    if (res.type === "place") {
      const p = res.place;
      setPlaceId(p.id);
      setNavDest(DEFAULT_DEST);
      setFromLink(false);
      nextView({ mode: "route" });
      setReply({
        kind: "info",
        text: `You are at ${p.name}. The model now routes from there to the best mapped place for care.`,
      });
      return;
    }
    if (res.type === "locate") {
      const onPin = Boolean(customPoint && placeId === customPoint.id);
      const near = nearestPlace(place.lat, place.lng);
      const nearTxt =
        near.place && (!onPin || near.metres > 30)
          ? ` Nearest mapped place: ${near.place.name}, ${fmtDistance(near.metres)} away in a straight line.`
          : "";
      setReply({
        kind: "info",
        text: `You are at ${place.name} (${Number(place.lat).toFixed(4)}, ${Number(place.lng).toFixed(4)}).${nearTxt}${
          onPin && customPoint.name !== "Your GPS position" ? " This point was set by tapping the map, not a preset place." : ""
        }${onPin && customPoint.name === "Your GPS position" ? " This point came from this device's GPS." : ""}`,
      });
      return;
    }
    if (res.type === "depth") {
      const isForecast = forecastCm != null && Math.abs(Number(effectiveDepth) - Number(forecastCm)) < 0.05;
      setReply({
        kind: "info",
        text: `The model is running at ${cm} cm of lying snow: ${
          fromLink
            ? "the depth from a shared KangriLAB link"
            : isForecast
              ? "the current forecast's modelled depth at Gulmarg town (a forecast, not a gauge reading)"
              : "a what-if depth you set"
        }. Change it in Step 2.`,
      });
      return;
    }
    if (res.type === "eta") {
      const target = navDest === DEFAULT_DEST ? result?.recommended_care : destInfo;
      const chosen = target?.hub || target;
      if (chosen?.name && target?.snow_eta_min != null) {
        setReply({
          kind: "info",
          text: `${fmtBig(target.snow_eta_min)} min to ${chosen.name} under ${cm} cm lying snow (free-flow simulation; clear weather ${fmtBig(
            target.clear_eta_min
          )} min). ${target.vehicle_accessible === false ? "No vehicle route at this depth: part of it is walked." : ""}`,
        });
      } else {
        setReply({ kind: "info", text: "The model is still working out the route; ask again in a moment." });
      }
      return;
    }
    if (res.type === "reset") {
      const back = forecastCm != null ? Math.round(Number(forecastCm)) : cm;
      setDepth(forecastCm);
      setChains(false);
      setFromLink(false);
      setNavDest(DEFAULT_DEST);
      nextView({ mode: "route" });
      setReply({
        kind: "info",
        text: `Back to forecast conditions: ${back} cm lying snow at Gulmarg town, chains off, route to the best mapped place for care.`,
      });
      return;
    }
    if (res.type === "help") {
      setReply({
        kind: "info",
        text: "Try: “nearest hospital”, “nearest clinic”, “I am at Gondola Phase 1”, “route to Sub District Hospital”, “where am I”, “how deep is the snow”, “how long”, “reset”, or press SOS to route to the nearest mapped hospital from your position.",
      });
      return;
    }
    setReply({
      kind: "error",
      text: `I could not match “${command}” to a mapped place, a mapped hospital or clinic, or one of the commands. This is a small rule-based parser on this device, not a language model.`,
      suggestions: res.suggestions,
    });
  };

  // ---- share this scenario ----
  const [copied, setCopied] = useState(false);
  const copyTimer = useRef(null);
  useEffect(() => () => window.clearTimeout(copyTimer.current), []);
  const shareLink = useCallback(async () => {
    if (!place || effectiveDepth == null) return;
    const url = `${window.location.origin}${window.location.pathname}?lat=${place.lat}&lng=${place.lng}&cm=${Math.round(Number(effectiveDepth))}`;
    try {
      if (navigator.share) {
        await navigator.share({ title: "KangriNAV · Gulmarg winter help", text: `${place.name} · ${Math.round(Number(effectiveDepth))} cm lying snow`, url });
        return;
      }
      await navigator.clipboard.writeText(url);
    } catch {
      /* share cancelled or clipboard blocked */
    }
    setCopied(true);
    window.clearTimeout(copyTimer.current);
    copyTimer.current = window.setTimeout(() => setCopied(false), 1800);
  }, [place, effectiveDepth]);

  // ---- first load / error states ----
  if (sitError) {
    return (
      <Frame>
        <section className="sheet mt-6 px-5 py-6" data-phone-error>
          <p className="kicker text-signal">KangriNAV cannot reach Kangri Core</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">{sitError}</p>
          <button type="button" onClick={() => setSitSeq((s) => s + 1)} className="btn mt-4 w-full border-glacier bg-glacier text-[#04121e]">
            Try again
          </button>
        </section>
      </Frame>
    );
  }
  if (!situation || !place || effectiveDepth == null) {
    return (
      <Frame>
        <section className="sheet mt-6 px-5 py-6">
          <p className="kicker">KangriNAV · Gulmarg</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">Reaching the shared KangriNAV model…</p>
          <div className="mt-3 h-[3px] w-full overflow-hidden rounded-full bg-white/10" aria-hidden="true">
            <div className="h-full w-1/3 animate-pulse rounded-full bg-glacier" />
          </div>
        </section>
      </Frame>
    );
  }

  const snowingNow = Number(forecast?.current?.snowfall_cm) > 0;
  const careRoute = result?.care_route || null;
  const hub = careRoute?.hub || result?.recommended_care?.hub || null;
  // What the map and Step 4 draw: the route to the active destination.
  const activeRoute = navDest === DEFAULT_DEST ? careRoute : destInfo?.route || null;
  const activeHub = navDest === DEFAULT_DEST ? hub : destInfo?.hub || null;
  const stickyLabel =
    navDest === "hospital"
      ? "SOS route · nearest hospital · simulation"
      : navDest !== DEFAULT_DEST
        ? "Route to the facility you picked · simulation"
        : "Best place for care · simulation";
  const etaText =
    navDest !== DEFAULT_DEST && destInfo
      ? `${fmtBig(destInfo.snow_eta_min)} min to ${destInfo.hub.name}`
      : result?.recommended_care
        ? `${fmtBig(result.recommended_care.snow_eta_min)} min to ${result.recommended_care.hub.name}`
        : sitCached
          ? "Last forecast on this device, no new simulation"
          : simState.error
            ? "No result: Kangri Core unreachable"
            : "Loading the result…";

  return (
    <Frame
      stickyBar={
        <div className="pointer-events-none fixed inset-x-0 bottom-0 z-[950] px-3.5 pb-[max(10px,env(safe-area-inset-bottom))]">
          <div className="pointer-events-auto mx-auto flex w-full max-w-[492px] items-center justify-between gap-2 rounded-[14px] border border-white/12 bg-[#0b1426]/95 px-3 py-2 shadow-[0_18px_40px_-14px_rgba(0,0,0,0.95)] backdrop-blur-md" data-sticky-result>
            <div className="min-w-0">
              <p className="font-mono text-[7.5px] font-medium uppercase tracking-[0.14em] text-ink-mute">{stickyLabel}</p>
              <p className="truncate text-[12.5px] font-semibold text-white" data-sticky-text>
                {etaText}
              </p>
            </div>
            <button
              type="button"
              onClick={shareLink}
              className="btn min-h-[38px] shrink-0 border-glacier bg-glacier px-3 py-1.5 text-[#04121e] hover:bg-white"
              aria-label="Share this scenario link"
            >
              {copied ? "Copied" : "Share"}
            </button>
          </div>
        </div>
      }
    >
      <ForecastCard forecast={forecast} snowingNow={snowingNow} stale={Boolean(forecast?.is_stale)} />

      {sitCached && (
        <section className="sheet border-[#fbbf24]/40 px-4 py-3" data-core-degraded role="status">
          <p className="kicker text-[#fbbf24]">Cached on this device</p>
          <p className="mt-1 text-[12px] leading-relaxed text-ink-soft">
            Kangri Core is unreachable right now, so this is the last situation saved on this device (
            {fmtUtc(sitCached.savedAt)}). The forecast and place numbers may be out of date; no new prediction has been
            made.
          </p>
        </section>
      )}

      <NavHero
        hubs={hubs}
        place={place}
        route={simState.loading ? null : activeRoute}
        routeLoading={simState.loading}
        destHub={activeHub}
        careHub={hub}
        view={view}
        onPick={onPick}
        onHub={onHub}
        locating={locating}
        onGps={onGps}
        onSos={onSos}
        ask={ask}
        setAsk={setAsk}
        onAsk={onAsk}
        reply={reply}
        navDest={navDest}
        destInfo={destInfo}
      />

      <PlacePicker
        places={places}
        value={placeId}
        onChange={(id) => {
          setPlaceId(id);
          setFromLink(false);
          setNavDest(DEFAULT_DEST);
          nextView({ mode: "route" });
        }}
        customPoint={customPoint}
      />

      <DepthControl
        value={effectiveDepth}
        forecastCm={forecastCm}
        onChange={(v) => {
          setDepth(v);
          setFromLink(false);
        }}
        chains={chains}
        onChains={setChains}
        fromLink={fromLink}
      />

      {simState.error && (
        <p className="rounded-[10px] border border-signal/40 bg-signal/10 px-3 py-2 text-[12px] text-[#ffb3a3]" role="alert">
          {simState.error}
        </p>
      )}

      {result && (
        <>
          <CareCard result={result} loading={simState.loading} who="you" />

          <section className="sheet px-4 pb-4 pt-4" data-route-card>
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="kicker text-[#8fd8ff]">
                  Step 5 · The route{navDest === "hospital" ? " · SOS to the nearest hospital" : navDest !== DEFAULT_DEST ? " · to the facility you picked" : ""}
                </p>
                <h2 className="mt-1 font-display text-[19px] font-semibold leading-tight tracking-[-0.01em] text-white">How the model gets there</h2>
              </div>
              {simState.loading && <span className="mt-1 font-mono text-[8px] uppercase tracking-[0.12em] text-glacier">Updating…</span>}
            </div>
            <div className="mt-3">
              <RouteMap
                coords={activeRoute?.route_coords || result.route_coords}
                legs={activeRoute?.route_legs || result.route_legs}
                origin={{ lat: place.lat, lng: place.lng }}
                hub={activeHub}
                fitKey={`${place.id}-${Math.round(Number(effectiveDepth))}-${chains ? 1 : 0}-${navDest}-${activeHub?.id || ""}`}
              />
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
              <span className="flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full bg-glacier" aria-hidden="true" /> You are here</span>
              <span className="flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full bg-signal" aria-hidden="true" /> {activeHub?.name || "Place for care"}</span>
              <span className="flex items-center gap-1"><span className="h-[2px] w-4 rounded bg-glacier" aria-hidden="true" /> driven</span>
              <span className="flex items-center gap-1"><span className="h-[2px] w-4 rounded bg-[#e879f9]" aria-hidden="true" /> walked</span>
              <span className="flex items-center gap-1"><span className="h-[2px] w-4 rounded bg-moss" aria-hidden="true" /> foot approach</span>
            </div>
            <DelayCard careRoute={activeRoute} delayModel={result.delay_model} hubName={activeHub?.name || "the recommended place"} />
          </section>

          <AlternativesList options={result.care_options} penaltyInfo={result.care_choice} />

          <NearestHospital nh={result.nearest_hospital} />

          <OutlookCard valley={result.valley_context} forecastCm={forecastCm} />

          <AiCard result={result} chainsOn={chains} />

          <CoreSource contract={result.contract} />

          <p className="px-1 pb-2 text-[11px] leading-relaxed text-[#5d6f89]">
            {result.disclaimer ||
              "Simulation only. Travel times are free-flow model estimates from mapped roads and assumed speeds, with no traffic, ploughing progress or driver behaviour. Not a guarantee of response time. In an emergency call the local authorities."}
          </p>
        </>
      )}

      {!result && !simState.error && (
        <section className="sheet px-4 py-5">
          <p className="kicker text-[#8fd8ff]">Running the road model</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">Routing from {place.name} at {Math.round(Number(effectiveDepth))} cm lying snow…</p>
          <div className="mt-3 h-[3px] w-full overflow-hidden rounded-full bg-white/10" aria-hidden="true">
            <div className="h-full w-1/3 animate-pulse rounded-full bg-glacier" />
          </div>
        </section>
      )}
    </Frame>
  );
}

/** Provenance block: where the numbers on this screen came from (Kangri Core contract). */
function CoreSource({ contract }) {
  if (!contract) return null;
  const fLine = forecastLine(contract);
  const bLine = basisLine(contract);
  const assumptions = Array.isArray(contract.assumptions) ? contract.assumptions.slice(0, 4) : [];
  return (
    <section className="sheet px-4 py-3" data-core-provenance>
      <p className="kicker text-[#8fd8ff]">Where these numbers come from</p>
      {bLine && (
        <p
          className="mt-1.5 text-[11px] font-semibold leading-relaxed text-ink"
          data-basis
          data-hypothetical={contract.hypothetical === true ? "true" : "false"}
        >
          {bLine}
        </p>
      )}
      <p className="mt-1.5 text-[11px] leading-relaxed text-ink-soft">
        {provenanceLine(contract)}
      </p>
      {fLine && (
        <p className="mt-1 text-[11px] leading-relaxed text-ink-mute">{fLine}</p>
      )}
      {assumptions.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[11px] leading-relaxed text-ink-mute">
          {assumptions.map((a) => (
            <li key={a}>{a}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function fmtBig(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n >= 100 ? String(Math.round(n)) : n.toFixed(1);
}

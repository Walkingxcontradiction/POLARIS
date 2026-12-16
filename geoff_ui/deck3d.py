"""The Manali digital twin: an interactive 3D terrain view built on deck.gl.

Architecture
------------
The terrain is a deck.gl ``TerrainLayer`` fed the Terrain-RGB elevation image
and surface texture that :mod:`geoff.twin.terrain_mesh` prepares. The mesh is
built on the GPU from the image, so the full 699 by 900 DEM is rendered
without a megabyte of vertex data crossing into the browser, and the camera
can move freely without the Python side being involved at all.

deck.gl and its dependencies are vendored under ``geoff_ui/vendor`` and
inlined into the page rather than loaded from a CDN, so the twin renders with
no outbound network access. That is not a convenience: a winter-storm
application that needs the public internet to draw its own map is useless in
exactly the circumstances it exists for.

No base map is used. The surface texture GEOFF renders from the DEM carries
the terrain's appearance, which means there is no tile server to depend on
and no risk of a basemap's styling being mistaken for data.

What is data and what is decoration
-----------------------------------
Every layer here draws something retrieved or computed. The one exception is
the falling-snow animation, which is ornamental; its particle count is driven
by the forecast snowfall rate so it is not actively misleading, but the view
labels it as illustrative, because an animation can never convey an
intensity precisely enough to be read as a measurement.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.ui.deck3d")

VENDOR = Path(__file__).parent / "vendor"

#: Named camera positions. Each is a real vantage point in the valley chosen
#: to answer a question: where the town sits relative to its river, how the
#: Rohtang corridor climbs, what Solang's side valley looks like from above.
CAMERA_PRESETS: dict[str, dict[str, Any]] = {
    # Framing note: the presets fill the frame with terrain rather than
    # showing the study area as a block floating in space. deck.gl's terrain
    # tesselator drops an apron from the mesh edge that cannot be disabled
    # here (any non-zero skirtHeight blanks the mesh entirely in this
    # version), and that apron reads as a texturing fault. Filling the frame
    # is better composition in its own right and keeps the apron out of shot.
    "valley_overview": {
        "label": "Valley overview",
        "longitude": 77.175, "latitude": 32.252, "zoom": 11.05,
        "pitch": 52, "bearing": 8,
        "note": "The whole study area, looking north up the Beas valley.",
    },
    "manali_town": {
        "label": "Manali town",
        "longitude": 77.1892, "latitude": 32.2300, "zoom": 13.1,
        "pitch": 64, "bearing": 25,
        "note": "The town on the valley floor, with the river and the "
                "hospitals that serve the upper valley.",
    },
    "rohtang_corridor": {
        "label": "Rohtang corridor",
        "longitude": 77.2300, "latitude": 32.3250, "zoom": 12.0,
        "pitch": 68, "bearing": 350,
        "note": "The climb to Rohtang Pass at 3,978 m, the single road link "
                "to the settlements beyond it.",
    },
    "solang_valley": {
        "label": "Solang valley",
        "longitude": 77.1600, "latitude": 32.3100, "zoom": 12.5,
        "pitch": 62, "bearing": 45,
        "note": "The Solang side valley, where the exposed accommodation "
                "and the ski slopes are.",
    },
    "plan_view": {
        "label": "Plan view",
        "longitude": 77.175, "latitude": 32.275, "zoom": 10.9,
        "pitch": 0, "bearing": 0,
        "note": "Straight down, for comparing distances without perspective.",
    },
}


def _read_vendor(name: str) -> str:
    path = VENDOR / name
    if not path.exists():
        raise FileNotFoundError(
            f"vendored library {name} is missing from {VENDOR}. The twin "
            f"inlines its libraries rather than loading them from a CDN; "
            f"see geoff_ui/vendor/VERSIONS.txt."
        )
    return path.read_text(encoding="utf-8", errors="replace")


def presets_with_ground(terrain) -> dict[str, dict[str, Any]]:
    """Camera presets annotated with the ground elevation beneath each.

    deck.gl's map camera places itself by zoom alone, measured from sea
    level, and knows nothing about the terrain under it. Over a valley floor
    at 1,900 m, exaggerated 1.5 times to 2,850 m, a close-in preset puts the
    camera *below* the ground and the view ends up inside the mountain. The
    fix is the view state's ``position`` offset, which lifts the whole camera
    frame to the local ground height; it has to be recomputed whenever the
    vertical exaggeration changes, which the component does.
    """
    out: dict[str, dict[str, Any]] = {}
    for key, preset in CAMERA_PRESETS.items():
        entry = dict(preset)
        if terrain is not None:
            z = float(
                terrain.sample_bilinear(preset["longitude"], preset["latitude"])[0]
            )
        else:
            z = 0.0
        entry["groundElevation"] = round(z, 1)
        out[key] = entry
    return out


def build_twin_html(
    textures,
    layers,
    height: int = 720,
    initial_preset: str = "valley_overview",
    snowfall_rate_cm_h: float = 0.0,
    snow_is_illustrative: bool = True,
    caption: str = "",
    data_labels: list[str] | None = None,
    terrain=None,
    risk: dict[str, Any] | None = None,
) -> str:
    """Produce the complete, self-contained HTML document for the twin.

    ``risk`` is an optional :meth:`StormRiskAssessment.to_payload` dict. When
    present the page switches from describing infrastructure to assessing a
    Storm Lab setting: roads shut by the class snow threshold are drawn red,
    settlements take the colour of their risk band, and a scenario banner
    states what the setting does. It is the same terrain and the same
    features either way; only the styling and the words change.
    """
    presets = presets_with_ground(terrain)
    preset = presets.get(initial_preset, presets["valley_overview"])

    payload = {
        "bounds": textures.bounds_for_deck(),
        "elevationImage": textures.elevation_data_url(),
        "surfaceImage": textures.surface_data_url(),
        "elevationDecoder": textures.elevation_decoder,
        "elevationRange": list(textures.elevation_range),
        "points": layers.points,
        "roads": layers.roads,
        "rivers": layers.rivers,
        "counts": layers.counts,
        "disclosures": layers.disclosures,
        "attribution": f"{textures.attribution} {layers.attribution}".strip(),
        "presets": presets,
        "initialPreset": initial_preset,
        "initialView": {
            "longitude": preset["longitude"], "latitude": preset["latitude"],
            "zoom": preset["zoom"], "pitch": preset["pitch"],
            "bearing": preset["bearing"],
            "groundElevation": preset.get("groundElevation", 0.0),
        },
        "snowfallRate": float(snowfall_rate_cm_h),
        "snowIsIllustrative": bool(snow_is_illustrative),
        "overlays": textures.overlays_applied,
        "caption": caption,
        "dataLabels": data_labels or [],
        "risk": risk,
    }

    deck_js = _read_vendor("deck.gl.min.js")
    data_json = json.dumps(payload).replace("</", "<\\/")

    return _TEMPLATE.replace("/*__DECK_GL__*/", deck_js) \
                    .replace("/*__DATA__*/", data_json) \
                    .replace("__HEIGHT__", str(int(height)))


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>GEOFF | Manali Digital Twin</title>
<style>
  :root {
    --ink-900:#070b16; --ink-800:#0b1220; --ink-700:#111b2e; --ink-600:#18243a;
    --line:rgba(140,170,210,.16); --line-bright:rgba(150,200,255,.34);
    --text:#dde6f2; --muted:#8fa3bd; --faint:#64748b;
    --ice:#7dd3fc; --cyan:#22d3ee; --amber:#fbbf24; --warn:#f87171;
    --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
    --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif;
  }
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{height:100%;background:var(--ink-900);color:var(--text);
    font-family:var(--sans);overflow:hidden;
    -webkit-font-smoothing:antialiased}
  #wrap{position:relative;width:100%;height:__HEIGHT__px;overflow:hidden;
    background:radial-gradient(130% 90% at 50% 0%,#132038 0%,#070b16 68%)}
  #deck{position:absolute;inset:0}
  canvas{outline:none!important}

  .panel{position:absolute;background:rgba(9,15,27,.88);
    backdrop-filter:blur(18px) saturate(140%);
    -webkit-backdrop-filter:blur(18px) saturate(140%);
    border:1px solid var(--line);border-radius:3px;
    box-shadow:0 18px 44px rgba(0,0,0,.6),inset 0 1px 0 rgba(255,255,255,.04);
    z-index:10}

  /* ---- title bar ---- */
  #titlebar{top:0;left:0;right:0;border-radius:0;border-left:0;border-right:0;
    border-top:0;display:flex;align-items:center;gap:18px;
    padding:11px 18px;background:linear-gradient(180deg,
      rgba(9,15,27,.96),rgba(9,15,27,.80))}
  #titlebar .mark{font-family:var(--mono);font-size:12.5px;letter-spacing:.26em;
    color:var(--ice);font-weight:600}
  #titlebar .sep{width:1px;height:18px;background:var(--line)}
  #titlebar .sub{font-size:11.5px;color:var(--muted);letter-spacing:.04em}
  #titlebar .spacer{flex:1}
  .chip{font-family:var(--mono);font-size:9.5px;letter-spacing:.13em;
    text-transform:uppercase;padding:3.5px 9px;border-radius:2px;
    border:1px solid var(--line-bright);color:var(--ice);white-space:nowrap}
  .chip.warn{color:var(--amber);border-color:rgba(251,191,36,.38)}

  /* ---- left: layers ---- */
  #layers{top:62px;left:14px;width:224px;padding:13px 0 9px}
  .ptitle{font-family:var(--mono);font-size:9.5px;letter-spacing:.2em;
    text-transform:uppercase;color:var(--faint);padding:0 14px 9px}
  .row{display:flex;align-items:center;gap:10px;padding:6px 14px;
    cursor:pointer;transition:background .12s;user-select:none}
  .row:hover{background:rgba(125,211,252,.07)}
  .sw{width:26px;height:14px;border-radius:7px;flex:none;position:relative;
    background:rgba(120,140,170,.26);transition:background .18s}
  .sw::after{content:"";position:absolute;top:2px;left:2px;width:10px;
    height:10px;border-radius:50%;background:#64748b;transition:.18s}
  .row.on .sw{background:rgba(34,211,238,.34)}
  .row.on .sw::after{left:14px;background:var(--cyan);
    box-shadow:0 0 9px rgba(34,211,238,.85)}
  .row .nm{flex:1;font-size:12px;color:var(--muted)}
  .row.on .nm{color:var(--text)}
  .row .ct{font-family:var(--mono);font-size:10px;color:var(--faint)}
  .dot{width:7px;height:7px;border-radius:50%;flex:none}

  /* ---- sliders ---- */
  .ctl{padding:10px 14px 4px;border-top:1px solid var(--line);margin-top:8px}
  .ctl label{display:flex;justify-content:space-between;font-size:11px;
    color:var(--muted);margin-bottom:7px}
  .ctl label b{font-family:var(--mono);color:var(--ice);font-weight:500}
  input[type=range]{width:100%;height:3px;-webkit-appearance:none;
    appearance:none;background:rgba(120,150,190,.24);border-radius:2px;
    outline:none}
  input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:12px;
    height:12px;border-radius:50%;background:var(--cyan);cursor:pointer;
    box-shadow:0 0 9px rgba(34,211,238,.75)}
  input[type=range]::-moz-range-thumb{width:12px;height:12px;border:0;
    border-radius:50%;background:var(--cyan);cursor:pointer}

  /* ---- right: inspector ---- */
  #inspect{top:62px;right:14px;width:270px;padding:13px 15px 14px;
    max-height:calc(100% - 150px);overflow-y:auto}
  #inspect h3{font-size:14.5px;font-weight:600;letter-spacing:-.01em;
    margin-bottom:3px;line-height:1.3}
  #inspect .kind{font-family:var(--mono);font-size:9.5px;letter-spacing:.14em;
    text-transform:uppercase;color:var(--amber);margin-bottom:11px}
  .kv{display:flex;justify-content:space-between;gap:12px;
    padding:5px 0;border-top:1px solid rgba(140,170,210,.09);font-size:11.5px}
  .kv .k{color:var(--faint)}
  .kv .v{font-family:var(--mono);color:var(--text);text-align:right}
  .note{font-size:10.5px;line-height:1.55;color:var(--faint);margin-top:11px;
    padding-top:10px;border-top:1px solid var(--line)}
  .empty{font-size:11.5px;color:var(--faint);line-height:1.6}

  /* ---- bottom: cameras ---- */
  #cams{bottom:14px;left:14px;display:flex;padding:5px;gap:3px}
  .cam{font-size:11px;padding:7px 13px;border-radius:2px;cursor:pointer;
    color:var(--muted);transition:.14s;white-space:nowrap;border:1px solid transparent}
  .cam:hover{background:rgba(125,211,252,.09);color:var(--text)}
  .cam.on{background:rgba(34,211,238,.14);color:var(--cyan);
    border-color:rgba(34,211,238,.3)}

  /* ---- legend ---- */
  #legend{bottom:14px;right:14px;padding:11px 14px;max-width:290px}
  .lrow{display:flex;align-items:center;gap:8px;font-size:10.5px;
    color:var(--muted);padding:2.5px 0}
  #attrib{font-size:9.5px;color:var(--faint);line-height:1.5;margin-top:9px;
    padding-top:8px;border-top:1px solid var(--line)}

  /* ---- Storm Lab scenario banner ---- */
  #riskbar{top:62px;left:50%;transform:translateX(-50%);
    width:min(540px,calc(100% - 560px));min-width:300px;padding:10px 14px;
    border-color:rgba(251,191,36,.42)}
  #riskbar .rt{font-family:var(--mono);font-size:9.5px;letter-spacing:.16em;
    color:var(--amber);margin-bottom:5px}
  #riskbar .rd{font-size:11px;color:var(--text);line-height:1.45}
  #riskbar .rs{font-size:10.5px;color:var(--muted);margin-top:5px;line-height:1.45}

  /* ---- hover tooltip ---- */
  #tip{position:absolute;pointer-events:none;z-index:40;display:none;
    background:rgba(5,9,18,.95);border:1px solid var(--line-bright);
    border-radius:2px;padding:6px 10px;font-size:11.5px;
    box-shadow:0 10px 26px rgba(0,0,0,.66);max-width:250px}
  #tip .t{color:var(--text);font-weight:500}
  #tip .s{font-family:var(--mono);font-size:10px;color:var(--ice);margin-top:2px}

  #snowcanvas{position:absolute;inset:0;pointer-events:none;z-index:5}
  #loading{position:absolute;inset:0;display:flex;align-items:center;
    justify-content:center;z-index:60;background:var(--ink-900);
    flex-direction:column;gap:14px}
  #loading .bar{width:168px;height:2px;background:rgba(120,150,190,.2);
    overflow:hidden;border-radius:2px}
  #loading .bar i{display:block;width:40%;height:100%;background:var(--cyan);
    animation:slide 1.15s ease-in-out infinite}
  @keyframes slide{0%{transform:translateX(-100%)}100%{transform:translateX(350%)}}
  #loading .msg{font-family:var(--mono);font-size:10px;letter-spacing:.2em;
    text-transform:uppercase;color:var(--faint)}
  #err{position:absolute;inset:0;display:none;z-index:70;padding:34px;
    background:var(--ink-900);flex-direction:column;gap:12px;
    justify-content:center}
  #err h4{color:var(--warn);font-size:14px}
  #err pre{font-family:var(--mono);font-size:10.5px;color:var(--muted);
    white-space:pre-wrap;line-height:1.6;max-height:60%;overflow:auto}
  ::-webkit-scrollbar{width:7px;height:7px}
  ::-webkit-scrollbar-track{background:transparent}
  ::-webkit-scrollbar-thumb{background:rgba(125,160,200,.2);border-radius:4px}
</style>
</head>
<body>
<div id="wrap">
  <div id="deck"></div>
  <canvas id="snowcanvas"></canvas>

  <div id="loading">
    <div class="msg">Building terrain</div>
    <div class="bar"><i></i></div>
  </div>
  <div id="err"><h4>The twin could not start</h4><pre id="errmsg"></pre></div>

  <div class="panel" id="titlebar">
    <span class="mark">G.E.O.F.F.</span>
    <span class="sep"></span>
    <span class="sub">Manali Digital Twin &middot; Upper Beas Valley</span>
    <span class="spacer"></span>
    <span id="labelchips"></span>
  </div>

  <div class="panel" id="layers">
    <div class="ptitle">Layers</div>
    <div id="layerrows"></div>
    <div class="ctl">
      <label>Vertical exaggeration <b id="vxv">1.5&times;</b></label>
      <input type="range" id="vx" min="1" max="4" step="0.1" value="1.5">
    </div>
    <div class="ctl">
      <label>Surface opacity <b id="opv">100%</b></label>
      <input type="range" id="op" min="20" max="100" step="5" value="100">
    </div>
  </div>

  <div class="panel" id="inspect">
    <div id="inspectbody">
      <div class="ptitle" style="padding-left:0">Inspector</div>
      <div class="empty">Click any marker, road or river to inspect it.
        Drag to rotate, scroll to zoom, right-drag or two-finger drag to tilt.</div>
    </div>
  </div>

  <div class="panel" id="riskbar" style="display:none">
    <div class="rt"></div><div class="rd"></div><div class="rs"></div>
  </div>

  <div class="panel" id="cams"></div>
  <div class="panel" id="legend">
    <div class="ptitle" style="padding:0 0 7px">Reading this view</div>
    <div id="legendrows"></div>
    <div id="attrib"></div>
  </div>
  <div id="tip"><div class="t"></div><div class="s"></div></div>
</div>

<script>/*__DECK_GL__*/</script>
<script>
(function(){
"use strict";
const DATA = /*__DATA__*/;

const $ = (s)=>document.querySelector(s);
function fail(e){
  $("#loading").style.display="none";
  $("#err").style.display="flex";
  $("#errmsg").textContent = (e && (e.stack||e.message)) || String(e);
  console.error(e);
}
window.addEventListener("error",(ev)=>fail(ev.error||ev.message));

try {
if(typeof deck === "undefined") throw new Error(
  "deck.gl did not load. The library is vendored in geoff_ui/vendor and "+
  "inlined into this page, so this means the file is missing or truncated.");

const {DeckGL, TerrainLayer, PathLayer, ScatterplotLayer, TextLayer,
       AmbientLight, DirectionalLight, LightingEffect} = deck;

/* ---------- lighting -------------------------------------------------
   Low ambient with a strong directional key from the north-west, the
   convention cartographic relief has used since the 19th century because
   the eye reads top-left lighting as raised rather than sunken. The
   terrain texture already carries baked shading; this adds the response
   to camera movement that makes the surface read as solid.          */
const lighting = new LightingEffect({
  ambient: new AmbientLight({color:[196,214,238], intensity:1.05}),
  sun: new DirectionalLight({
    color:[255,250,240], intensity:1.5, direction:[-0.7,-0.5,-1.0]
  }),
  fill: new DirectionalLight({
    color:[150,185,230], intensity:0.55, direction:[0.8,0.6,-0.4]
  })
});

/* ---------- layer visibility ---------------------------------------- */
const GROUPS = [
  {id:"terrain",  name:"Terrain surface", color:"#9fb4cc", always:true},
  {id:"rivers",   name:"Rivers",          color:"#60a5fa"},
  {id:"primary",  name:"Primary roads",   color:"#ffcc78"},
  {id:"secondary",name:"Secondary roads", color:"#e2e8f0"},
  {id:"local",    name:"Local roads",     color:"#8c9bab"},
  {id:"track",    name:"Tracks and paths",color:"#747d88"},
  {id:"health",   name:"Health facilities",color:"#ffb74d"},
  {id:"emergency",name:"Emergency services",color:"#7dd3fc"},
  {id:"settlement",name:"Settlements",    color:"#cbd5e1"},
  {id:"pass",     name:"Mountain passes", color:"#f8b4d9"},
  {id:"peak",     name:"Peaks",           color:"#94a3b8"},
  {id:"lodging",  name:"Accommodation",   color:"#94a3b8"},
  {id:"snowfx",   name:"Falling snow",    color:"#e8f2ff"}
];
const vis = {terrain:true, rivers:true, primary:true, secondary:true,
  local:false, track:false, health:true, emergency:true, settlement:true,
  pass:true, peak:false, lodging:false,
  snowfx: DATA.snowfallRate > 0.01};

/* Storm Lab scenario, or null when the twin is showing the forecast as
   issued. Every colour and label below is static data computed in Python by
   geoff.scenarios.risk; the browser only looks verdicts up. */
const RISK = DATA.risk || null;
const css = (c)=>Array.isArray(c) ? "rgb("+c.join(",")+")" : c;
function settlementRisk(d){
  return (RISK && d.kind==="settlement" && RISK.settlement_risk)
    ? RISK.settlement_risk[d.name] : null;
}
function roadVerdict(d){
  return (RISK && RISK.road_verdicts) ? RISK.road_verdicts[d.osm_id] : null;
}

const HEALTH = new Set(["hospital","clinic","doctors","pharmacy"]);
const EMERG  = new Set(["police","fire_station","shelter"]);
function groupOfPoint(k){
  if(HEALTH.has(k)) return "health";
  if(EMERG.has(k)) return "emergency";
  if(k==="settlement") return "settlement";
  if(k==="mountain_pass") return "pass";
  if(k==="peak") return "peak";
  if(k==="accommodation") return "lodging";
  return "settlement";
}
const countOf = {
  rivers: DATA.rivers.length,
  primary: DATA.roads.filter(r=>r.tier==="primary").length,
  secondary: DATA.roads.filter(r=>r.tier==="secondary").length,
  local: DATA.roads.filter(r=>r.tier==="local").length,
  track: DATA.roads.filter(r=>r.tier==="track").length,
  health: DATA.points.filter(p=>HEALTH.has(p.kind)).length,
  emergency: DATA.points.filter(p=>EMERG.has(p.kind)).length,
  settlement: DATA.points.filter(p=>p.kind==="settlement").length,
  pass: DATA.points.filter(p=>p.kind==="mountain_pass").length,
  peak: DATA.points.filter(p=>p.kind==="peak").length,
  lodging: DATA.points.filter(p=>p.kind==="accommodation").length
};

let vx = 1.5, surfaceOpacity = 1.0, selected = null;

/* ---------- layer construction ---------------------------------------
   Vertical exaggeration is applied to the TerrainLayer through its
   elevationDecoder and to every draped feature through a matching
   transform of its z coordinate. Both must use the same factor or the
   roads lift off the hillsides they follow.                          */
function decoderFor(f){
  const d = DATA.elevationDecoder;
  return {rScaler:d.rScaler*f, gScaler:d.gScaler*f,
          bScaler:d.bScaler*f, offset:d.offset*f};
}
const liftPath = (path)=>path.map(p=>[p[0],p[1],p[2]*vx]);

function pathLayers(){
  const out = [];
  if(vis.rivers) out.push(new PathLayer({
    id:"rivers", data:DATA.rivers, pickable:true,
    getPath:d=>liftPath(d.path), getColor:d=>d.color,
    getWidth:d=>d.width, widthUnits:"meters",
    widthMinPixels:1, widthMaxPixels:14, capRounded:true, jointRounded:true,
    opacity:0.92, parameters:{depthTest:true},
    updateTriggers:{getPath:vx}
  }));
  const tiers = [["track",vis.track],["local",vis.local],
                 ["secondary",vis.secondary],["primary",vis.primary]];
  for(const [tier,on] of tiers){
    if(!on) continue;
    out.push(new PathLayer({
      id:"roads-"+tier,
      data:DATA.roads.filter(r=>r.tier===tier), pickable:true,
      getPath:d=>liftPath(d.path),
      // Under a Storm Lab scenario a segment the closure threshold shuts is
      // drawn red, bridge or not. Otherwise bridges are drawn brighter:
      // they are the features whose loss severs a corridor, so they must be
      // findable at a glance.
      getColor:d=>{
        const v = roadVerdict(d);
        if(v && v.closed) return RISK.road_closed_color;
        return d.is_bridge?[255,236,180]:d.color;
      },
      getWidth:d=>{
        const v = roadVerdict(d);
        if(v && v.closed) return d.width*1.25;
        return d.is_bridge?d.width*1.35:d.width;
      },
      widthUnits:"meters", widthMinPixels:1, widthMaxPixels:20,
      capRounded:true, jointRounded:true,
      parameters:{depthTest:true}, updateTriggers:{getPath:vx}
    }));
  }
  return out;
}

function pointLayer(){
  const data = DATA.points.filter(p=>vis[groupOfPoint(p.kind)]);
  if(!data.length) return [];
  return [new ScatterplotLayer({
    id:"points", data, pickable:true,
    getPosition:d=>[d.position[0],d.position[1],d.position[2]*vx+40],
    getFillColor:d=>{
      if(selected && selected.osm_id===d.osm_id) return [255,255,255];
      const r = settlementRisk(d);
      return r ? r.color : d.color;
    },
    getLineColor:[8,14,26], getLineWidth:6, lineWidthUnits:"meters",
    stroked:true, filled:true, radiusUnits:"meters",
    // Settlements grow under a scenario so the risk colours read first;
    // the growth is about half again, not a population scale (there is none).
    getRadius:d=>settlementRisk(d) ? d.radius*1.4 : d.radius,
    radiusMinPixels:2.5, radiusMaxPixels:8.5,
    lineWidthMinPixels:0.6, lineWidthMaxPixels:1.6,
    billboard:true, antialiasing:true,
    // Depth testing ON. Disabling it kept every marker visible through the
    // terrain, which sounded helpful and looked broken: markers on the far
    // side of a ridge floated in the sky with nothing under them, and the
    // view stopped reading as three-dimensional at all. Occlusion is what
    // makes the twin believable, and a marker hidden behind a ridge is one
    // rotation away. The camera presets exist partly for this.
    parameters:{depthTest:true},
    updateTriggers:{getPosition:vx, getFillColor:selected}
  })];
}

function labelLayer(){
  // Only the features worth naming at a glance, and only when their group
  // is shown. Labelling all 469 points would be unreadable.
  // label_visible is set by the Python side's greedy spatial thinning, so
  // the seven hospitals within a few hundred metres of Manali contribute
  // one legible label rather than seven overlapping ones.
  const data = DATA.points.filter(p=>
    vis[groupOfPoint(p.kind)] && p.label_visible && p.name);
  if(!data.length) return [];
  return [new TextLayer({
    id:"labels", data,
    getPosition:d=>[d.position[0],d.position[1],d.position[2]*vx+200],
    getText:d=>d.name, getSize:11.5, getColor:[232,241,252],
    getPixelOffset:[0,-15], fontFamily:"-apple-system,Segoe UI,Roboto,sans-serif",
    fontWeight:500, outlineWidth:3, outlineColor:[6,10,20,240],
    fontSettings:{sdf:true}, characterSet:"auto",
    background:true, getBackgroundColor:[7,12,22,170],
    backgroundPadding:[5,2,5,2], billboard:true,
    parameters:{depthTest:true}, updateTriggers:{getPosition:vx}
  })];
}

function buildLayers(){
  const ls = [];
  if(vis.terrain) ls.push(new TerrainLayer({
    id:"terrain",
    elevationData: DATA.elevationImage,
    texture: DATA.surfaceImage,
    bounds: DATA.bounds,
    elevationDecoder: decoderFor(vx),
    // 2 m is a fine-grained mesh tolerance: deck.gl subdivides until the
    // mesh is within this error of the elevation image, so a small value
    // keeps ridge lines crisp. Raise it if the frame rate suffers.
    // 1 m mesh tolerance: at close range a 2 m tolerance left visible
    // facets across the hillsides. The mesh is built once on the GPU, so
    // the extra detail costs load time rather than frame rate.
    meshMaxError: 1,
    // No skirt. deck.gl drops a vertical apron from the mesh edge to hide
    // seams between terrain tiles; with a single untiled grid there are no
    // seams, and the apron rendered as a smear of stretched texture down
    // the sides that looked like a texturing fault.
    loadOptions:{terrain:{skirtHeight:0}},
    opacity: surfaceOpacity,
    material:{ambient:0.42, diffuse:0.66, shininess:16,
              specularColor:[52,66,88]},
    updateTriggers:{elevationDecoder:vx},
    // Surface load failure used to be silent: the roads and rivers drew over
    // an empty background with no indication anything was missing. Report it
    // through the same overlay as any other start-up failure.
    onError: (e)=>fail(e)
  }));
  ls.push(...pathLayers(), ...pointLayer(), ...labelLayer());
  return ls;
}

/* ---------- deck ------------------------------------------------------ */
/* The view state is controlled rather than left to deck.gl, because the
   camera must be lifted to the local ground height. `position` offsets the
   camera frame in metres; without it a close preset over a 1,900 m valley
   floor, exaggerated, puts the eye underneath the terrain and the view
   fills with the inside of a mountain. `groundElevation` travels with each
   preset and is rescaled whenever the exaggeration slider moves. */
/* deck.gl owns the camera; this code only tracks it.

   An earlier version drove the camera with a controlled `viewState` prop so
   that the ground offset could be kept current. That broke every preset
   flight: `onViewStateChange` fires on each interpolated frame, and pushing
   that frame straight back through `setProps` replaced the transition's own
   target, so every flight stopped at its first step and the camera never
   arrived. Tracking the state without writing it back keeps the animation
   intact, and programmatic moves go through `initialViewState`, which
   deck.gl treats as a transition target. */
const VIEW_LIMITS = {maxPitch:80, minZoom:9.4, maxZoom:16};
let groundElevation = DATA.initialView.groundElevation || 0;
let lastView = Object.assign({}, DATA.initialView, VIEW_LIMITS);

const deckgl = new DeckGL({
  container: document.getElementById("deck"),
  initialViewState: Object.assign({}, DATA.initialView, VIEW_LIMITS,
    {position:[0, 0, groundElevation * 1.5]}),
  controller:{dragRotate:true, touchRotate:true, inertia:260,
              scrollZoom:{smooth:true, speed:0.011}},
  effects:[lighting],
  layers: buildLayers(),
  parameters:{clearColor:[0.027,0.043,0.086,1]},
  onLoad: ()=>{ $("#loading").style.display="none"; },
  onViewStateChange: ({viewState:vs})=>{ lastView = vs; },   // track only
  getTooltip: null,
  onHover: (info)=>showTip(info),
  onClick: (info)=>select(info),
  onError: (e)=>fail(e)
});
// Exposed so the automated browser check can read layer state without
// guessing at closures; nothing in the page depends on it.
window.__GEOFF_DECK__ = deckgl;
function refresh(){ deckgl.setProps({layers:buildLayers()}); }

function reapplyGroundOffset(){
  // Called when the exaggeration changes: the camera must rise with the
  // terrain or a close view sinks into the hillside. No transition, so the
  // slider stays responsive.
  deckgl.setProps({initialViewState: Object.assign({}, lastView, VIEW_LIMITS,
    {position:[0, 0, groundElevation * vx], transitionDuration:0})});
}

/* ---------- hover tooltip --------------------------------------------- */
const tip = $("#tip");
function showTip(info){
  if(!info || !info.object || info.layer.id==="terrain"){
    tip.style.display="none"; return;
  }
  const o = info.object;
  let t, s;
  if(o.kind){
    t = o.name || o.kind_label;
    s = o.kind_label + "  " + Math.round(o.elevation_m) + " m";
    const sr = settlementRisk(o);
    if(sr) s += "  ·  " + sr.status;
  } else if(o.road_class){
    t = o.name || ("Unnamed " + o.road_class.replace(/_/g," "));
    s = o.road_class + (o.is_bridge?"  bridge":"") + (o.is_tunnel?"  tunnel":"");
    const rv = roadVerdict(o);
    if(rv) s += "  ·  " + rv.label;
  } else {
    t = o.name || ("Unnamed " + (o.waterway||"watercourse"));
    s = o.waterway || "watercourse";
  }
  tip.querySelector(".t").textContent = t;
  tip.querySelector(".s").textContent = s;
  tip.style.display="block";
  tip.style.left = Math.min(info.x+14, window.innerWidth-262) + "px";
  tip.style.top  = (info.y+14) + "px";
}

/* ---------- inspector -------------------------------------------------- */
function kv(k,v){ return v===null||v===undefined||v===""? ""
  : '<div class="kv"><span class="k">'+k+'</span><span class="v">'+v+'</span></div>'; }

function select(info){
  const body = $("#inspectbody");
  if(!info || !info.object || info.layer.id==="terrain"){
    selected = null;
    body.innerHTML = '<div class="ptitle" style="padding-left:0">Inspector</div>'+
      '<div class="empty">Click any marker, road or river to inspect it. '+
      'Drag to rotate, scroll to zoom, right-drag or two-finger drag to tilt.</div>';
    refresh(); return;
  }
  const o = info.object;
  selected = o;
  let html = "", note = "";
  if(o.kind){
    html = '<h3>'+esc(o.name||o.kind_label)+'</h3>'+
      '<div class="kind">'+esc(o.kind_label)+'</div>'+
      kv("Elevation (DEM)", Math.round(o.elevation_m)+" m")+
      (o.osm_ele? kv("Elevation (OSM tag)", o.osm_ele+" m"):"")+
      kv("Population", o.population? o.population.toLocaleString():null)+
      kv("Beds", o.beds)+
      kv("Longitude", o.position[0].toFixed(5))+
      kv("Latitude", o.position[1].toFixed(5))+
      kv("OSM id", o.osm_id)+
      (settlementRisk(o)
        ? kv("Scenario: access", esc(settlementRisk(o).status))+
          kv("Journey to care by road",
             settlementRisk(o).ttes_min!=null
               ? settlementRisk(o).ttes_min.toFixed(0)+" min" : "no vehicle route")+
          kv("On foot through snow",
             settlementRisk(o).ttes_effective_min!=null
               ? settlementRisk(o).ttes_effective_min.toFixed(0)+" min" : "not connected")
        : "");
    note = "Recorded in OpenStreetMap and <b>not verified</b> by GEOFF. "+
      "Elevation is sampled from the Copernicus DEM, so every feature shares "+
      "one vertical datum.";
    if(o.osm_ele){
      const d = Math.round(o.elevation_m - parseFloat(o.osm_ele));
      note += " The DEM reads "+(d>=0?"+":"")+d+" m against the OSM tag.";
    }
    if(settlementRisk(o)){
      note += " The access figures are a <b>Storm Lab scenario</b>: a "+
        "hypothetical storm input run through the real routing model, not a "+
        "forecast of this journey.";
    }
  } else if(o.road_class){
    const rv = roadVerdict(o);
    html = '<h3>'+esc(o.name||("Unnamed "+o.road_class.replace(/_/g," ")))+'</h3>'+
      '<div class="kind">'+esc(o.road_class)+(o.is_bridge?" &middot; bridge":"")+
      (o.is_tunnel?" &middot; tunnel":"")+'</div>'+
      (rv ? kv("Scenario: road status", esc(rv.label)) : "")+
      (rv && rv.threshold_cm!=null
        ? kv("Closure threshold", rv.threshold_cm.toFixed(0)+" cm (planning assumption)") : "")+
      kv("Lowest point", Math.round(o.min_elevation_m)+" m")+
      kv("Highest point", Math.round(o.max_elevation_m)+" m")+
      kv("Climb along segment",
         Math.round(o.max_elevation_m-o.min_elevation_m)+" m")+
      kv("Vertices", o.path.length)+
      kv("OSM id", o.osm_id);
    note = o.is_bridge
      ? "Tagged as a bridge. Bridges are where a valley corridor is severed "+
        "first, but GEOFF holds no data on condition, load rating or clearance."
      : "Road geometry from OpenStreetMap. GEOFF holds no data on surface "+
        "condition, width or winter maintenance.";
    if(rv){
      note += " The road status is a <b>Storm Lab scenario</b>: closure is "+
        "assumed for a whole road class at one snow depth, using GEOFF's "+
        "planning thresholds, not a road authority's criteria.";
    }
  } else {
    html = '<h3>'+esc(o.name||("Unnamed "+(o.waterway||"watercourse")))+'</h3>'+
      '<div class="kind">'+esc(o.waterway||"watercourse")+'</div>'+
      kv("Vertices", o.path.length)+ kv("OSM id", o.osm_id);
    note = "Watercourse geometry from OpenStreetMap. No discharge, depth or "+
      "flood-extent data is attached.";
  }
  body.innerHTML = html + '<div class="note">'+note+'</div>';
  refresh();
}
function esc(s){ return String(s).replace(/[&<>"]/g,
  c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }

/* ---------- panels ----------------------------------------------------- */
const rows = $("#layerrows");
GROUPS.forEach(g=>{
  const d = document.createElement("div");
  d.className = "row" + (vis[g.id]?" on":"");
  d.innerHTML = '<span class="sw"></span><span class="dot" style="background:'+
    g.color+'"></span><span class="nm">'+g.name+'</span><span class="ct">'+
    (countOf[g.id]!==undefined? countOf[g.id] : "")+'</span>';
  d.onclick = ()=>{
    vis[g.id] = !vis[g.id];
    d.classList.toggle("on", vis[g.id]);
    if(g.id==="snowfx") toggleSnow(); else refresh();
  };
  rows.appendChild(d);
});

const cams = $("#cams");
Object.entries(DATA.presets).forEach(([key,p])=>{
  const b = document.createElement("div");
  b.className = "cam" + (key===DATA.initialPreset?" on":"");
  b.textContent = p.label;
  b.title = p.note;
  b.onclick = ()=>{
    document.querySelectorAll(".cam").forEach(x=>x.classList.remove("on"));
    b.classList.add("on");
    groundElevation = p.groundElevation || 0;
    deckgl.setProps({initialViewState: {
      longitude:p.longitude, latitude:p.latitude, zoom:p.zoom,
      pitch:p.pitch, bearing:p.bearing, ...VIEW_LIMITS,
      position:[0, 0, groundElevation * vx],
      // a timed flight rather than a jump: the eye needs to carry the
      // terrain's orientation across, or every preset looks like a new place
      transitionDuration: 1250,
      transitionInterpolator: new deck.FlyToInterpolator({speed:1.4}),
      transitionEasing: t=>t<0.5? 4*t*t*t : 1-Math.pow(-2*t+2,3)/2
    }});
  };
  cams.appendChild(b);
});

$("#vx").oninput = (e)=>{
  vx = parseFloat(e.target.value);
  $("#vxv").innerHTML = vx.toFixed(1)+"&times;";
  reapplyGroundOffset();
  refresh();
};
$("#op").oninput = (e)=>{
  surfaceOpacity = parseInt(e.target.value,10)/100;
  $("#opv").textContent = e.target.value+"%";
  refresh();
};

/* label chips: what the viewer is looking at, in provenance terms */
const chips = $("#labelchips");
(DATA.dataLabels||[]).forEach(l=>{
  const s = document.createElement("span");
  s.className = "chip" + (/ILLUSTRATIVE|STALE|UNVERIFIED|HYPOTHETICAL/i.test(l)?" warn":"");
  s.textContent = l;
  chips.appendChild(s);
});

/* legend: in scenario mode it is the risk key, so the colours on the map
   and the words explaining them always come from the same payload */
const lr = $("#legendrows");
const legendRows = RISK
  ? RISK.legend.map(x=>[css(x.color), x.text]).concat([
      ["#60a5fa","Rivers and streams"],
      ["#ffb74d","Health facilities, amber: where care is"]
    ])
  : [["#ffb74d","Health facilities, amber: where care is"],
     ["#ffcc78","Primary roads; brighter where a bridge"],
     ["#60a5fa","Rivers and streams"],
     ["#cbd5e1","Settlements, uniform size (see note)"]];
legendRows.forEach(([c,t])=>{
  const d=document.createElement("div"); d.className="lrow";
  d.innerHTML='<span class="dot" style="background:'+c+'"></span>'+esc(t);
  lr.appendChild(d);
});
$("#attrib").innerHTML = esc(DATA.attribution) +
  (DATA.disclosures.length? "<br>"+esc(DATA.disclosures[0]) : "");

/* scenario banner */
if(RISK){
  const bar = $("#riskbar");
  bar.querySelector(".rt").textContent = RISK.title;
  bar.querySelector(".rd").textContent = RISK.description +
    (RISK.valley_peak24_cm>0 ? "  ·  "+RISK.valley_peak24_cm.toFixed(0)+" cm fresh snow in 24 h at the valley band." : "");
  bar.querySelector(".rs").textContent = RISK.headline;
  bar.style.display = "block";
}

/* ---------- falling snow ----------------------------------------------
   Ornament, not data. The particle count scales with the forecast
   snowfall rate so it is not actively misleading, but no animation can
   convey an intensity precisely enough to be read as a measurement, and
   the title bar carries an ILLUSTRATIVE chip whenever this is running. */
const snowCanvas = $("#snowcanvas");
const sctx = snowCanvas.getContext("2d");
let flakes = [], snowRAF = null;
function sizeSnow(){
  snowCanvas.width = snowCanvas.offsetWidth;
  snowCanvas.height = snowCanvas.offsetHeight;
}
function makeFlakes(){
  const rate = Math.max(0, DATA.snowfallRate);
  const n = Math.min(520, Math.round(rate * 170));
  flakes = Array.from({length:n}, ()=>({
    x: Math.random()*snowCanvas.width,
    y: Math.random()*snowCanvas.height,
    r: 0.7 + Math.random()*1.7,
    vy: 16 + Math.random()*34,
    vx: -9 + Math.random()*18,
    a: 0.26 + Math.random()*0.42,
    ph: Math.random()*Math.PI*2
  }));
}
let lastT = 0;
function drawSnow(t){
  const dt = Math.min(0.05,(t-lastT)/1000) || 0.016; lastT = t;
  sctx.clearRect(0,0,snowCanvas.width,snowCanvas.height);
  for(const f of flakes){
    f.ph += dt*1.7;
    f.y += f.vy*dt;
    f.x += (f.vx + Math.sin(f.ph)*11)*dt;
    if(f.y > snowCanvas.height+4){ f.y = -4; f.x = Math.random()*snowCanvas.width; }
    if(f.x < -6) f.x = snowCanvas.width+6;
    if(f.x > snowCanvas.width+6) f.x = -6;
    sctx.globalAlpha = f.a;
    sctx.fillStyle = "#eaf4ff";
    sctx.beginPath(); sctx.arc(f.x,f.y,f.r,0,6.283); sctx.fill();
  }
  sctx.globalAlpha = 1;
  snowRAF = requestAnimationFrame(drawSnow);
}
function toggleSnow(){
  if(vis.snowfx && DATA.snowfallRate > 0.01){
    sizeSnow(); makeFlakes();
    if(!snowRAF) snowRAF = requestAnimationFrame(drawSnow);
  } else {
    if(snowRAF){ cancelAnimationFrame(snowRAF); snowRAF = null; }
    sctx.clearRect(0,0,snowCanvas.width,snowCanvas.height);
  }
}
window.addEventListener("resize",()=>{ sizeSnow(); makeFlakes(); });
sizeSnow(); toggleSnow();

window.__GEOFF_TWIN_READY__ = true;
} catch(e){ fail(e); }
})();
</script>
</body>
</html>
"""

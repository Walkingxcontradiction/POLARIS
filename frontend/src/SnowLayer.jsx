import { useEffect, useMemo, useRef } from "react";
import { buildSnowMask } from "./snowMask.js";

/**
 * Canvas snowfall over the map. The number, speed and size of flakes scale
 * with the snow depth (0-100 cm). Flakes are clipped to the elevation mask
 * (ground above the forecast snowline) so snow never falls over the valley
 * floor or in summer conditions. Purely decorative.
 */
function quietMotion() {
  return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

function SnowCanvas({ intensity, mask, map }) {
  const canvasRef = useRef(null);
  const targetRef = useRef(0);
  const maskRef = useRef(mask);
  const mapRef = useRef(map);
  const redrawRef = useRef(null);
  maskRef.current = mask;
  mapRef.current = map;
  targetRef.current = intensity <= 0 ? 0 : Math.round(30 + intensity * intensity * 520 + intensity * 260);

  // With reduced motion there is no animation loop, so redraw a static frame
  // whenever the depth, the mask or the map view changes.
  useEffect(() => {
    if (quietMotion()) redrawRef.current?.();
  }, [intensity, mask, map]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    if (!ctx) return undefined;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let w = 0;
    let h = 0;
    let dpr = 1;
    let flakes = [];
    let shown = targetRef.current;

    const newFlake = (fromTop) => ({
      x: Math.random() * w,
      y: fromTop ? -6 : Math.random() * h,
      size: 0.7 + Math.random() * 2.1,
      speed: 0.55 + Math.random() * 0.9,
      sway: 0.3 + Math.random() * 0.9,
      freq: 0.008 + Math.random() * 0.014,
      phase: Math.random() * Math.PI * 2,
      alpha: 0.35 + Math.random() * 0.55,
    });

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      dpr = Math.min(2, window.devicePixelRatio || 1);
      w = Math.max(1, rect.width);
      h = Math.max(1, rect.height);
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      shown = reduce ? targetRef.current : 0;
      flakes = [];
    };

    // Keep flakes only where the elevation mask allows snow.
    const applyMask = () => {
      const mk = maskRef.current;
      const m = mapRef.current;
      if (!mk || !m) return false;
      const b = mk.bbox;
      const nw = m.latLngToContainerPoint([b[3], b[0]]);
      const se = m.latLngToContainerPoint([b[1], b[2]]);
      ctx.save();
      ctx.globalCompositeOperation = "destination-in";
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(mk.canvas, nw.x, nw.y, se.x - nw.x, se.y - nw.y);
      ctx.restore();
      return true;
    };

    const draw = (dt) => {
      const target = targetRef.current;
      ctx.clearRect(0, 0, w, h);
      if (!maskRef.current || !mapRef.current) {
        flakes = [];
        return;
      }
      // Ease the visible flake count toward the slider target so dragging the
      // depth slider ramps the snowfall smoothly instead of stepping it.
      shown += (target - shown) * Math.min(1, 0.08 * Math.max(dt, 0.4));
      if (Math.abs(target - shown) < 0.5) shown = target;
      const count = Math.round(shown);
      if (count < 1) {
        flakes = [];
        return;
      }
      const k = Math.min(1, count / 810);
      // A static (reduced-motion) frame scatters flakes across the view;
      // animated flakes enter from the top edge.
      while (flakes.length < count) flakes.push(newFlake(!reduce));
      if (flakes.length > count) flakes.length = count;
      const wind = 0.18 + k * 1.25;
      const speed = (0.45 + k * 2.5) * (dt > 0 ? dt : 1);
      for (const f of flakes) {
        const vy = speed * f.speed * f.size;
        f.y += vy;
        f.x += (Math.sin(f.y * f.freq + f.phase) * f.sway + wind) * (dt > 0 ? dt : 1);
        if (f.y > h + 6) {
          f.y = -6;
          f.x = Math.random() * w;
        }
        if (f.x > w + 8) f.x = -8;
        else if (f.x < -8) f.x = w + 8;
        ctx.globalAlpha = f.alpha * (0.55 + k * 0.4);
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.arc(f.x, f.y, f.size * (0.8 + k * 0.35), 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      applyMask();
    };

    resize();
    const onResize = () => {
      resize();
      if (reduce) draw(0);
    };
    window.addEventListener("resize", onResize);
    const m = mapRef.current;
    const onMapMove = () => {
      if (reduce) draw(0);
    };
    if (m) m.on("moveend zoomend", onMapMove);
    if (reduce) {
      redrawRef.current = () => {
        shown = targetRef.current;
        draw(0);
      };
      draw(0);
    } else {
      redrawRef.current = null;
      let last = performance.now();
      const frame = (now) => {
        const dt = Math.min(40, Math.max(0, now - last)) / 16.67;
        last = now;
        draw(dt);
        raf = requestAnimationFrame(frame);
      };
      raf = requestAnimationFrame(frame);
    }

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
      if (m) m.off("moveend zoomend", onMapMove);
      redrawRef.current = null;
    };
  }, []);

  return <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" aria-hidden="true" />;
}

/**
 * Falling flakes over the map, clipped to ground above the forecast snowline,
 * a frost vignette, and at 100 cm a rubber stamp that announces the extreme
 * state. Ground accumulation itself is drawn inside the map as an overlay.
 */
export default function SnowLayer({ snowfall, snowlineM, grid, snowPossible, map }) {
  const t = Math.max(0, Math.min(1, snowfall / 100));
  const extreme = snowfall >= 100;
  const mask = useMemo(
    () => buildSnowMask(snowPossible ? grid : null, snowlineM),
    [grid, snowlineM, snowPossible]
  );
  const frostOpacity = !mask ? 0 : extreme ? 0.9 : Math.max(0, (t - 0.55) / 0.45) * 0.4;

  return (
    <div className="pointer-events-none absolute inset-0 z-[800] overflow-hidden" aria-hidden="true">
      <SnowCanvas intensity={t} mask={mask} map={map} />
      <div className="snow-frost" style={{ opacity: frostOpacity }} />
      {extreme && (
        <div className="absolute inset-x-0 top-3 z-[30] flex justify-center px-3 sm:top-6">
          <div className="snow-stamp">
            <span className="font-mono text-[9px] font-medium uppercase leading-none tracking-[0.32em] sm:text-[10px]">
              {mask ? "Extreme snowfall" : "What-if scenario"}
            </span>
            <span className="mt-1.5 font-display text-[30px] font-semibold leading-none tracking-[-0.02em] sm:text-[40px]">
              100 cm
            </span>
            <span className="mt-1.5 font-mono text-[8px] font-medium uppercase leading-none tracking-[0.24em] sm:text-[9px]">
              {mask ? "Roads overwhelmed" : "No snow forecast here now"}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

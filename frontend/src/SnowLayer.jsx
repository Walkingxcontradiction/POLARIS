import { useEffect, useRef } from "react";

/**
 * Canvas snowfall over the map. The number, speed and size of flakes scale
 * with the snow depth (0-100 cm); the canvas is purely decorative.
 */
function SnowCanvas({ intensity }) {
  const canvasRef = useRef(null);
  const targetRef = useRef(0);
  targetRef.current = intensity <= 0 ? 0 : Math.round(30 + intensity * intensity * 520 + intensity * 260);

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
    };

    const draw = (dt) => {
      const target = targetRef.current;
      // Ease the visible flake count toward the slider target so dragging the
      // depth slider ramps the snowfall smoothly instead of stepping it.
      shown += (target - shown) * Math.min(1, 0.08 * Math.max(dt, 0.4));
      const count = Math.round(shown);
      ctx.clearRect(0, 0, w, h);
      if (count < 1) {
        flakes = [];
        return;
      }
      const k = Math.min(1, count / 810);
      while (flakes.length < count) flakes.push(newFlake(true));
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
    };

    resize();
    const onResize = () => resize();
    window.addEventListener("resize", onResize);

    if (reduce) {
      // Static frame: a light scatter that still signals falling snow.
      const first = targetRef.current;
      flakes = Array.from({ length: Math.min(first, 140) }, () => newFlake(false));
      const freeze = draw;
      ctx.clearRect(0, 0, w, h);
      for (const f of flakes) {
        ctx.globalAlpha = f.alpha * 0.7;
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.arc(f.x, f.y, f.size, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      void freeze;
    } else {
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
    };
  }, []);

  return <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" aria-hidden="true" />;
}

/**
 * Everything snow-related drawn over the map: white veil + falling flakes +
 * frost edge, and at 100 cm a rubber stamp that announces the extreme state.
 */
export default function SnowLayer({ snowfall }) {
  const t = Math.max(0, Math.min(1, snowfall / 100));
  const extreme = snowfall >= 100;
  const frostOpacity = extreme ? 1 : Math.max(0, (t - 0.5) / 0.5) * 0.6;

  return (
    <div className="pointer-events-none absolute inset-0 z-[800] overflow-hidden" aria-hidden="true">
      <div
        className="snow-veil"
        style={{ opacity: Math.min(1, 0.04 + t * 0.44 + (extreme ? 0.14 : 0)) }}
      />
      <SnowCanvas intensity={t} />
      <div className="snow-frost" style={{ opacity: frostOpacity }} />
      {extreme && (
        <div className="absolute inset-x-0 top-3 z-[30] flex justify-center sm:top-6">
          <div className="snow-stamp">
            <span className="font-mono text-[9px] font-medium uppercase leading-none tracking-[0.32em] sm:text-[10px]">
              Extreme snowfall
            </span>
            <span className="mt-1.5 font-display text-[30px] font-semibold leading-none tracking-[-0.02em] sm:text-[40px]">
              100 cm
            </span>
            <span className="mt-1.5 font-mono text-[8px] font-medium uppercase leading-none tracking-[0.24em] sm:text-[9px]">
              Roads overwhelmed
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

<script lang="ts">
  // Live torque curve on a canvas: cheap to redraw on low-spec PCs, sharp at any DPI.
  import { app, live } from "../lib/store.svelte";

  let { unit = "", lo = null, hi = null, target = null, labels = {} }:
    { unit?: string; lo?: number | null; hi?: number | null; target?: number | null;
      labels?: { lo?: string; hi?: string; target?: string } } = $props();

  /** A round step that gives 4-6 grid lines up to max. */
  function step(max: number): number {
    const raw = max / 5;
    const p = Math.pow(10, Math.floor(Math.log10(raw)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= raw) return m * p;
    return 10 * p;
  }

  let canvas: HTMLCanvasElement;
  let box: HTMLDivElement;
  let size = { w: 0, h: 0, dpr: 1 };
  let reveal = 1;
  let frame = 0;
  let lastFirst = "";

  function niceMax(v: number): number {
    if (!(v > 0)) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    for (const m of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v * 1.08) return m * p;
    return 10 * p;
  }

  function draw() {
    const ctx = canvas?.getContext("2d");
    if (!ctx || !size.w || !size.h) return;
    const css = getComputedStyle(box);
    const ink = css.getPropertyValue("--subtle").trim() || "#3d4f68";
    const grid = css.getPropertyValue("--line-soft").trim() || "#cdd8e7";
    const accent = css.getPropertyValue("--blue-icon").trim() || "#2563eb";
    const okTint = css.getPropertyValue("--green-tint").trim() || "#def3e6";
    const okInk = css.getPropertyValue("--green").trim() || "#137a43";
    const targetInk = css.getPropertyValue("--pink").trim() || "#8a3fd1";
    const font = parseFloat(getComputedStyle(document.documentElement).fontSize) || 14;
    const { w, h, dpr } = size;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const points = live.curve;
    const highest = niceMax(Math.max(0, hi ?? 0, target ?? 0, ...points.map((p) => p[1])));
    const maxT = Math.ceil((highest - 1e-9) / step(highest)) * step(highest);
    const maxX = Math.max(0.1, ...points.map((p) => p[0]));
    const left = font * 2.9, right = font * 1.5, top = font * 0.7, bottom = font * 1.7;
    const pw = Math.max(1, w - left - right), ph = Math.max(1, h - top - bottom);
    const x = (t: number) => left + (t / maxX) * pw;
    const y = (v: number) => top + ph - (v / maxT) * ph;

    ctx.font = `${font * 0.78}px "Segoe UI Variable Text", "Segoe UI", sans-serif`;
    ctx.fillStyle = ink;
    ctx.strokeStyle = grid;
    ctx.lineWidth = 1;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    const yStep = step(maxT);
    const yDec = yStep >= 1 ? 0 : yStep >= 0.1 ? 1 : 2;
    for (let v = 0; v <= maxT + 1e-9; v += yStep) {
      const yy = Math.round(y(v)) + 0.5;
      ctx.setLineDash(v === 0 ? [] : [3, 4]);
      ctx.beginPath();
      ctx.moveTo(left, yy);
      ctx.lineTo(w - right, yy);
      ctx.stroke();
      ctx.fillText(v.toFixed(yDec), left - font * 0.45, yy);
    }
    ctx.setLineDash([]);
    // tolerance window and target
    if (lo !== null && hi !== null && hi > lo) {
      ctx.fillStyle = okTint;
      ctx.globalAlpha = 0.75;
      ctx.fillRect(left, y(hi), pw, y(lo) - y(hi));
      ctx.globalAlpha = 1;
      ctx.strokeStyle = okInk;
      ctx.setLineDash([5, 4]);
      for (const v of [lo, hi]) {
        ctx.beginPath();
        ctx.moveTo(left, Math.round(y(v)) + 0.5);
        ctx.lineTo(left + pw, Math.round(y(v)) + 0.5);
        ctx.stroke();
      }
      ctx.setLineDash([]);
      ctx.fillStyle = okInk;
      ctx.textAlign = "right";
      ctx.textBaseline = "bottom";
      ctx.fillText(`HI ${labels.hi ?? hi}`, left + pw - 4, y(hi) - 3);
      ctx.textBaseline = "top";
      ctx.fillText(`LO ${labels.lo ?? lo}`, left + pw - 4, y(lo) + 3);
    }
    if (target !== null) {
      ctx.strokeStyle = targetInk;
      ctx.lineWidth = 1.5;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      ctx.moveTo(left, Math.round(y(target)) + 0.5);
      ctx.lineTo(left + pw, Math.round(y(target)) + 0.5);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.lineWidth = 1;
      ctx.fillStyle = targetInk;
      ctx.textAlign = "left";
      ctx.textBaseline = "bottom";
      ctx.fillText(`Target ${labels.target ?? target}`, left + 6, y(target) - 3);
    }
    ctx.fillStyle = ink;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let i = 0; i <= 4; i++) {
      const t = (maxX * i) / 4;
      ctx.fillText(t.toFixed(2), x(t), top + ph + font * 0.45);
    }
    if (!points.length) return;

    const shown = Math.max(2, Math.ceil(points.length * reveal));
    const pts = points.slice(0, shown);
    const gradient = ctx.createLinearGradient(0, top, 0, top + ph);
    gradient.addColorStop(0, accent + "55");
    gradient.addColorStop(1, accent + "05");
    ctx.beginPath();
    ctx.moveTo(x(pts[0][0]), y(0));
    for (const [t, v] of pts) ctx.lineTo(x(t), y(v));
    ctx.lineTo(x(pts[pts.length - 1][0]), y(0));
    ctx.closePath();
    ctx.fillStyle = gradient;
    ctx.fill();

    ctx.beginPath();
    pts.forEach(([t, v], i) => (i ? ctx.lineTo(x(t), y(v)) : ctx.moveTo(x(t), y(v))));
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2.4;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.stroke();

    // peak marker
    let peak = pts[0];
    for (const p of pts) if (p[1] > peak[1]) peak = p;
    ctx.beginPath();
    ctx.arc(x(peak[0]), y(peak[1]), 4.5, 0, Math.PI * 2);
    ctx.fillStyle = accent;
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = css.getPropertyValue("--surface").trim() || "#fff";
    ctx.stroke();
  }

  function animate() {
    cancelAnimationFrame(frame);
    if (!app.motion) {
      reveal = 1;
      draw();
      return;
    }
    const start = performance.now();
    const step = (now: number) => {
      reveal = Math.min(1, (now - start) / 380);
      draw();
      if (reveal < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  }

  $effect(() => {
    const points = live.curve;
    void app.dark;
    void lo;
    void hi;
    void target;
    const first = points.length ? `${points[0][0]},${points[0][1]}` : "";
    // a new tightening redraws with a short sweep; samples of the same one just extend it
    if (first !== lastFirst && points.length > 2) {
      lastFirst = first;
      animate();
    } else {
      lastFirst = first;
      if (reveal >= 1) draw();
    }
  });

  $effect(() => {
    const observer = new ResizeObserver(() => {
      const dpr = window.devicePixelRatio || 1;
      const w = box.clientWidth, h = box.clientHeight;
      size = { w, h, dpr };
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      draw();
    });
    observer.observe(box);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  });
</script>

<div class="chart" bind:this={box} role="img" aria-label="Torque curve{unit ? ` in ${unit}` : ''}">
  <canvas bind:this={canvas}></canvas>
  {#if !live.curve.length}
    <div class="empty">Waiting for torque samples</div>
  {/if}
</div>

<style>
  .chart {
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 8rem;
  }
  canvas {
    position: absolute;
    inset: 0;
  }
  .empty {
    position: absolute;
    left: 50%;
    top: 45%;
    transform: translate(-50%, -50%);
    padding: 0.45rem 0.9rem;
    border-radius: var(--r-pill);
    background: var(--inner);
    border: 1px solid var(--line-soft);
    color: var(--subtle);
    font-size: 0.88rem;
    white-space: nowrap;
    animation: breathe 2.4s ease-in-out infinite;
  }
  @keyframes breathe {
    50% { opacity: 0.6; }
  }
</style>

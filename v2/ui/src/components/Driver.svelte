<script lang="ts">
  // The screwdriver: turns while a tightening runs, drives the screw into the part and stops
  // with the result. The controller may send the whole curve in one burst just before the
  // result, so each tightening is replayed over its real duration (at least 0.9 s): the
  // torque shown climbs along the real curve.
  import { app, live, metric, verdictText, type Verdict } from "../lib/store.svelte";

  type Phase = "idle" | "run" | "done";
  let phase = $state<Phase>("idle");
  let turn = $state(0); // rotation phase, in turns of the knurl pattern
  let progress = $state(0); // 0..1 through the replay
  let shown = $state<number | null>(null);
  let outcome = $state<Verdict>("neutral");
  let label = $state("");
  let rpm = $state(0);
  let doneAt = $state(0);

  let frame = 0;
  let runStart = 0;
  let runMs = 900;
  let resultSeen = false;
  let lastPulse = app.pulse;
  let lastFirst = "";
  let replay: [number, number][] = [];

  function finish() {
    cancelAnimationFrame(frame);
    const row = app.last;
    phase = "done";
    progress = 1;
    rpm = 0;
    outcome = row?.kind ?? "neutral";
    label = row ? verdictText(row.status) : "";
    const v = row ? parseFloat(row.torque) : NaN;
    shown = Number.isFinite(v) ? v : shown;
    doneAt = performance.now();
    app.running = false;
    app.runTorque = null;
  }

  function start() {
    cancelAnimationFrame(frame);
    replay = live.curve.slice();
    const seconds = parseFloat(metric("time").value);
    runMs = Math.min(2400, Math.max(900, Number.isFinite(seconds) ? seconds * 1000 : 900));
    runStart = performance.now();
    phase = "run";
    app.running = app.motion;
    progress = 0;
    shown = 0;
    if (!app.motion) {
      if (resultSeen) finish();
      return;
    }
    let last = runStart;
    const step = (now: number) => {
      // rAF time stamps can be a little earlier than runStart: clamp to 0..1
      const p = Math.max(0, Math.min(1, (now - runStart) / runMs));
      progress = p;
      const speed = 1 - 0.75 * p * p; // slows as torque builds
      turn += (Math.max(0, now - last) / 1000) * 9 * speed;
      last = Math.max(last, now);
      rpm = Math.round(980 * speed);
      // replay the real curve if there is one, else an S-shaped climb to the result
      const final = parseFloat(app.last?.torque ?? "");
      if (replay.length > 1) {
        const i = Math.max(0, Math.min(replay.length - 1, Math.floor(p * (replay.length - 1))));
        shown = replay[i]?.[1] ?? shown;
      } else if (Number.isFinite(final)) {
        shown = final * Math.pow(p, 2.6);
      }
      app.runTorque = shown;
      if (p >= 1 && resultSeen) {
        finish();
        return;
      }
      if (p >= 1 && now - runStart > runMs + 6000) {
        // the result never came: stop turning
        phase = "idle";
        rpm = 0;
        app.running = false;
        app.runTorque = null;
        return;
      }
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  }

  // a new curve: the tool started
  $effect(() => {
    const c = live.curve;
    const first = c.length ? `${c[0][0]},${c[0][1]}` : "";
    if (first && first !== lastFirst && phase !== "run") {
      lastFirst = first;
      resultSeen = false;
      start();
    } else if (first !== lastFirst) {
      lastFirst = first;
      replay = c.slice();
    } else if (phase === "run") {
      replay = c.slice(); // more samples of the same tightening
    }
  });

  // a result arrived
  $effect(() => {
    const pulse = app.pulse;
    if (pulse === lastPulse) return;
    lastPulse = pulse;
    resultSeen = true;
    if (phase !== "run") start(); // no curve for this one: still show it turning
    else if (progress >= 1 || !app.motion) finish();
  });

  $effect(() => () => {
    cancelAnimationFrame(frame);
    app.running = false;
    app.runTorque = null;
  });

  const unit = $derived(metric("torque").detail || metric("unit").value.replace("—", ""));
  const ease = (x: number) => 1 - Math.pow(1 - x, 3);
  const sink = $derived(phase === "idle" ? 0 : 52 * ease(progress));
  const lift = $derived(phase === "idle" ? 30 : Math.max(0, 30 * (1 - progress * 8)));
  const knurl = $derived(Array.from({ length: 7 }, (_, k) => 108 + ((k * 7 + turn * 21) % 49)));
  const threads = $derived(Array.from({ length: 16 }, (_, k) => -8 + k * 7 + ((turn * 10.5) % 7)));
  const glowing = $derived(phase === "done");
</script>

<div class="driver {phase} {outcome}">
  <svg viewBox="0 -30 260 360" aria-hidden="true">
    <defs>
      <clipPath id="drv-ck"><rect x="108" y="0" width="44" height="38" rx="6" /></clipPath>
      <clipPath id="drv-sh"><rect x="119" y="0" width="22" height="120" /></clipPath>
      <clipPath id="drv-above"><rect x="0" y="-40" width="260" height="292" /></clipPath>
      <pattern id="drv-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <line x1="0" y1="0" x2="0" y2="8" class="hatch" />
      </pattern>
      <linearGradient id="drv-cyl" x1="0" x2="1">
        <stop offset="0" class="m2" /><stop offset=".45" class="m1" /><stop offset="1" class="m2" />
      </linearGradient>
    </defs>

    <g clip-path="url(#drv-above)">
      <g transform="translate(0 {200 + sink})">
        <g clip-path="url(#drv-sh)">
          <rect x="119" y="0" width="22" height="120" fill="url(#drv-cyl)" />
          <g class="thread">
            {#each threads as y, i (i)}<line x1="119" y1={y} x2="141" y2={y + 5} />{/each}
          </g>
        </g>
        <rect x="106" y="-12" width="48" height="14" rx="5" fill="url(#drv-cyl)" class="edge" />
      </g>
    </g>
    {#if glowing}
      <circle class="glow" cx="130" cy={196 + sink} r="34" />
    {/if}

    <rect x="14" y="262" width="232" height="60" rx="10" class="plate" />
    <rect x="14" y="262" width="232" height="60" rx="10" fill="url(#drv-hatch)" opacity=".6" />
    <rect x="14" y="250" width="232" height="14" rx="5" class="plate-top" />

    <g transform="translate(0 {sink - lift})">
      <rect x="84" y="-30" width="92" height="150" rx="22" class="body" />
      <rect x="84" y="20" width="92" height="22" class="band" />
      <g class="ribs">
        <line x1="102" y1="62" x2="102" y2="104" /><line x1="118" y1="62" x2="118" y2="104" />
        <line x1="142" y1="62" x2="142" y2="104" /><line x1="158" y1="62" x2="158" y2="104" />
      </g>
      <circle cx="130" cy="0" r="9" class="led" />
      <g transform="translate(0 122)">
        <rect x="108" y="0" width="44" height="38" rx="6" fill="url(#drv-cyl)" />
        <g clip-path="url(#drv-ck)" class="knurl">
          {#each knurl as x, i (i)}<line x1={x} y1="0" x2={x - 6} y2="38" />{/each}
        </g>
      </g>
      <rect x="124" y="160" width="12" height="28" fill="url(#drv-cyl)" class="edge" />
      <path d="M124 188 L130 197 L136 188 Z" class="tip" />
      {#if phase === "run"}
        <g class="arrow">
          <path d="M 96 168 A 40 11 0 0 0 164 168" stroke-dasharray="10 8" stroke-dashoffset={-turn * 40} />
          <path d="M 160 162 L 166 168 L 158 172" />
        </g>
      {/if}
    </g>
  </svg>

  <div class="read">
    <span class="val num">{shown === null ? "—" : shown.toFixed(3)}<small>{unit}</small></span>
    {#if phase === "run"}
      <span class="chip run">Tightening · {rpm} rpm</span>
    {:else if phase === "done" && label}
      {#key doneAt}<span class="chip {outcome}">{label}</span>{/key}
    {:else}
      <span class="chip">Ready</span>
    {/if}
  </div>
</div>

<style>
  .driver {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.3rem;
    min-width: 0;
    --metal: #c7ced9;
    --metal2: #8e99aa;
    --body: #24324a;
    --body2: #33476b;
    --plate: #dfe4ec;
    --plate2: #b9c2cf;
    --hatch: #c7ced9;
    --tone: var(--ok);
  }
  :global(:root[data-theme="dark"]) .driver {
    --metal: #6f7c90;
    --metal2: #3c4656;
    --body: #2a3a58;
    --body2: #3b5280;
    --plate: #202836;
    --plate2: #323d4f;
    --hatch: #2b3545;
  }
  .fail { --tone: var(--ng); }
  .batch { --tone: #0d9488; }
  .reverse { --tone: #d97706; }
  svg {
    width: 100%;
    max-height: 100%;
    flex: 1;
    min-height: 0;
  }
  .m1 { stop-color: var(--metal); }
  .m2 { stop-color: var(--metal2); }
  .hatch { stroke: var(--hatch); stroke-width: 3; }
  .thread line { stroke: var(--metal2); stroke-width: 2.2; }
  .knurl line { stroke: var(--metal2); stroke-width: 2.5; }
  .edge { stroke: var(--metal2); }
  .tip { fill: var(--metal2); }
  .plate { fill: var(--plate); stroke: var(--plate2); }
  .plate-top { fill: var(--plate2); }
  .body { fill: var(--body); }
  .band { fill: var(--body2); }
  .ribs line { stroke: var(--body2); stroke-width: 4; stroke-linecap: round; }
  .led {
    fill: var(--body2);
    transition: fill var(--t-med);
  }
  .run .led { fill: var(--accent); animation: blink 0.5s steps(2) infinite; }
  .done .led { fill: var(--tone); }
  @keyframes blink { 50% { opacity: 0.55; } }
  .arrow {
    fill: none;
    stroke: var(--accent);
    stroke-width: 2.4;
    stroke-linecap: round;
  }
  .glow {
    fill: none;
    stroke: var(--tone);
    stroke-width: 3.5;
    transform-box: fill-box;
    transform-origin: center;
    animation: glow 1.4s var(--ease) forwards;
  }
  @keyframes glow {
    0% { opacity: 1; transform: scale(0.7); }
    100% { opacity: 0.35; transform: scale(1.15); }
  }
  .read {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.6rem;
    width: 100%;
  }
  .val {
    font-size: 1.35rem;
    font-weight: 650;
  }
  .val small {
    margin-left: 0.3rem;
    font-size: 0.8rem;
    color: var(--subtle);
    font-weight: 500;
  }
  .chip {
    padding: 0.2rem 0.6rem;
    border-radius: var(--r-sm);
    font-size: 0.78rem;
    font-weight: 700;
    white-space: nowrap;
    background: var(--inner);
    color: var(--subtle);
    border: 1px solid var(--line);
  }
  .chip.run {
    background: var(--blue-tint);
    color: var(--blue);
    border-color: transparent;
  }
  .chip.pass, .chip.batch, .chip.fail, .chip.reverse {
    background: var(--tone);
    color: #fff;
    border-color: transparent;
    animation: pop 0.4s var(--ease-spring);
  }
  @keyframes pop { from { transform: scale(0.8); opacity: 0; } }
</style>

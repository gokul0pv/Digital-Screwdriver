<script lang="ts">
  import { fly } from "svelte/transition";
  import { cubicOut } from "svelte/easing";
  import Icon from "../components/Icon.svelte";
  import Driver from "../components/Driver.svelte";
  import Rolling from "../components/Rolling.svelte";
  import TorqueChart from "../components/TorqueChart.svelte";
  import { app, ask, linkStatus, live, log, metric, st, verdictText } from "../lib/store.svelte";
  import { send } from "../lib/bridge";
  import { ms } from "../lib/appearance";

  // ---- scanning ---------------------------------------------------------------------------
  let code = $state("");
  let input: HTMLInputElement;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function submit() {
    clearTimeout(timer);
    const value = code.trim();
    code = "";
    if (value) send({ action: "scan", code: value });
  }
  function typed() {
    clearTimeout(timer);
    if (!code) return;
    const expected = Number(app.st["barcode_length"] ?? 0) || 0;
    // a scanner finishes in milliseconds; a person typing a short code gets more time
    timer = setTimeout(submit, code.length < expected ? 1800 : 150);
  }
  function key(e: KeyboardEvent) {
    if ((e.key === "Enter" || e.key === "Tab") && code) {
      e.preventDefault();
      submit();
    }
  }
  $effect(() => {
    const blocked = app.signIn || app.confirm || app.ask;
    if (!blocked) requestAnimationFrame(() => input?.focus({ preventScroll: true }));
    return () => clearTimeout(timer);
  });

  // ---- values ----------------------------------------------------------------------------
  const num = (v: string) => {
    const x = parseFloat(v);
    return Number.isFinite(x) ? x : null;
  };
  const setp = $derived(metric("setpoint"));
  const target = $derived(num(setp.value));
  const hiText = $derived(/HI ([-\d.]+)/.exec(setp.detail)?.[1] ?? "");
  const loText = $derived(/LO ([-\d.]+)/.exec(setp.detail)?.[1] ?? "");
  const hi = $derived(num(hiText));
  const lo = $derived(num(loText));
  const torque = $derived(metric("torque"));
  const running = $derived(app.running);
  const torqueValue = $derived(running ? app.runTorque : num(torque.value));
  const torqueText = $derived(running ? (app.runTorque ?? 0).toFixed(3) : torque.value);
  const unit = $derived(torque.detail || setp.detail.split("  ·  ")[0] || "");
  const verdict = $derived(st("verdict"));
  const kind = $derived(running ? "running" : app.last?.kind ?? "neutral");
  const status = $derived(linkStatus());

  // where the torque sits in the LO..HI window (the bar spans 0 .. HI x 1.3)
  const span = $derived(Math.max(hi ?? 0, torqueValue ?? 0, target ?? 0) * 1.3 || 1);
  const pct = (v: number | null) => (v === null ? 0 : Math.max(0, Math.min(100, (v / span) * 100)));

  const screws = $derived.by(() => {
    const m = /^(\d+)\s*\/\s*(\d+)$/.exec(metric("screw").value);
    if (!m || !Number(m[2]) || Number(m[2]) > 60) return null;
    const [rem, total] = [Number(m[1]), Number(m[2])];
    const done = metric("screw").detail === "done" ? rem : total - rem;
    return { total, done: Math.max(0, Math.min(total, done)) };
  });

  const counts = $derived((app.st["counts"] as { OK: number; NG: number; OKALL: number }) ?? { OK: 0, NG: 0, OKALL: 0 });
  const total = $derived(counts.OK + counts.NG);

  async function reset() {
    if (await ask({ title: "Reset counters?", text: "OK, NG and OK ALL go back to 0. Saved results stay in the results log.", icon: "Reset", primary: "Reset", danger: true }))
      send({ action: "reset" });
  }

  const rows = $derived.by(() => {
    void app.resultVersion;
    return log.rows.slice(-60).reverse();
  });
  const scanNote = $derived.by(() => {
    const note = st("scan_note", "Scan a barcode to start a part.");
    return note.startsWith("Logging →") ? `Recording to ${note.slice("Logging →".length).trim()}` : note;
  });
  const noteBad = $derived(/needs|must|failed|Cannot/.test(scanNote));
  const peak = $derived(live.curve.length ? Math.max(...live.curve.map((p) => p[1])) : null);
</script>

<div class="live">
  <!-- last result + screwdriver -->
  <section class="box result">
    <h3><span>LAST RESULT</span><span class="num">{app.last ? `#${app.last.no} · ${app.last.time.split(" ").pop()}` : ""}</span></h3>
    <div class="result-body">
      <div class="tool"><Driver /></div>
      <div class="facts">
        <div class="res">
          {#key `${app.pulse}-${running}`}
            <span class="badge {kind}" in:fly={{ y: 8, duration: ms(300), easing: cubicOut }}>
              {running ? "RUNNING" : verdict ? verdictText(verdict) : status === "online" ? "READY" : "—"}
            </span>
          {/key}
          <span class="val num">{torqueText}<small>{unit}</small></span>
        </div>
        <div class="limits" aria-hidden="true">
          {#if lo !== null && hi !== null}
            <span class="win" style="left: {pct(lo)}%; width: {pct(hi) - pct(lo)}%"></span>
          {/if}
          {#if target !== null}<span class="tgt" style="left: {pct(target)}%"></span>{/if}
          {#if torqueValue !== null}<span class="mk {kind}" style="left: {pct(torqueValue)}%"></span>{/if}
        </div>
        <div class="lims num"><span>LO {loText || "—"}</span><span>TARGET {target !== null ? setp.value : "—"}</span><span>HI {hiText || "—"}</span></div>
        <dl>
          <dt>Time</dt><dd class="num">{metric("time").value === "—" ? "—" : `${metric("time").value} s`}</dd>
          <dt>Thread</dt><dd class="num">{metric("thread").value === "—" ? "—" : `${metric("thread").value} turns`}</dd>
          <dt>Unit</dt><dd>{metric("unit").value}</dd>
          <dt>Tool</dt><dd class="mono">{app.last?.tool || st("device/Tool SN", "—")}</dd>
        </dl>
      </div>
    </div>
  </section>

  <!-- part -->
  <section class="box part">
    <h3><span>PART</span><span>{screws ? `SCREW ${Math.min(screws.done + 1, screws.total)} / ${screws.total}` : ""}</span></h3>
    {#key st("barcode")}
      <div class="code mono" in:fly={{ y: 8, duration: ms(280) }}>{st("barcode") || "—"}</div>
    {/key}
    <div class="scan">
      <Icon name="Barcode" size="1rem" />
      <input bind:this={input} bind:value={code} oninput={typed} onkeydown={key} placeholder="Scan barcode" aria-label="Scan barcode" autocomplete="off" spellcheck="false" />
    </div>
    <p class="hint-line" class:bad={noteBad}>{scanNote}</p>
    {#if screws}
      <div class="seq">
        {#each Array.from({ length: screws.total }, (_, i) => i) as i (i)}
          <i class:d={i < screws.done} class:n={i === screws.done}>{i + 1}</i>
        {/each}
      </div>
    {/if}
    <dl class="counts">
      <dt>OK</dt><dd class="num ok"><Rolling value={counts.OK} /></dd>
      <dt>NG</dt><dd class="num ng"><Rolling value={counts.NG} /></dd>
      <dt>OK ALL</dt><dd class="num oa"><Rolling value={counts.OKALL} /></dd>
      <dt>Yield</dt><dd class="num">{total ? `${((counts.OK / total) * 100).toFixed(1)} %` : "—"}</dd>
    </dl>
    <button class="reset" type="button" onclick={reset}><Icon name="Reset" size="0.85rem" /> Reset counters</button>
  </section>

  <!-- log -->
  <section class="box log">
    <h3><span>RESULT LOG</span><span class="num">{log.rows.length}</span></h3>
    <div class="table">
      <table>
        <thead><tr><th>TIME</th><th>TORQUE</th><th>SCREW</th><th>STATUS</th></tr></thead>
        <tbody>
          {#each rows as r (r.key)}
            <tr in:fly={{ y: -10, duration: ms(260) }}>
              <td class="num">{r.time.split(" ").pop()}</td>
              <td class="num">{Number.isFinite(parseFloat(r.torque)) ? parseFloat(r.torque).toFixed(3) : r.torque}</td>
              <td class="num">{r.screw}</td>
              <td><span class="s {r.kind}">{verdictText(r.status)}</span></td>
            </tr>
          {:else}
            <tr><td colspan="4" class="empty">Results appear here.</td></tr>
          {/each}
        </tbody>
      </table>
    </div>
  </section>

  <!-- trace -->
  <section class="box trace">
    <h3><span>TORQUE TRACE{unit ? ` · ${unit.toUpperCase()}` : ""}</span><span class="num">{peak !== null ? `PEAK ${peak.toFixed(3)}` : ""}</span></h3>
    <div class="plot"><TorqueChart {unit} {lo} {hi} {target} labels={{ lo: loText, hi: hiText, target: setp.value }} /></div>
  </section>
</div>

<style>
  .live {
    height: 100%;
    display: grid;
    gap: 0.6rem;
    padding: 0.6rem clamp(0.5rem, 1vw, 0.8rem);
    grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr) minmax(16rem, 0.95fr);
    grid-template-rows: auto minmax(0, 1fr);
    grid-template-areas: "result part log" "trace trace log";
    overflow: hidden;
  }
  .result { grid-area: result; }
  .part { grid-area: part; }
  .log { grid-area: log; }
  .trace { grid-area: trace; }

  .box {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
    padding: 0.75rem 0.9rem;
    border-radius: var(--r-xl);
    background: var(--surface);
    border: 1px solid var(--line);
    box-shadow: var(--shadow);
    animation: box-in var(--t-slow) var(--ease) both;
  }
  .part { animation-delay: 60ms; }
  .log { animation-delay: 120ms; }
  .trace { animation-delay: 180ms; }
  @keyframes box-in {
    from { opacity: 0; transform: translateY(8px); }
  }
  h3 {
    display: flex;
    justify-content: space-between;
    gap: 0.5rem;
    margin: 0 0 0.6rem;
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.12em;
    color: var(--faint);
  }

  /* result */
  .result-body {
    flex: 1;
    display: grid;
    grid-template-columns: minmax(7.5rem, 0.8fr) minmax(0, 1.2fr);
    gap: 1rem;
    min-height: 0;
  }
  .tool {
    display: flex;
    min-height: 0;
    max-height: 17rem;
  }
  .tool :global(.driver) {
    width: 100%;
  }
  .facts {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .res {
    display: flex;
    align-items: center;
    gap: 0.8rem;
    flex-wrap: wrap;
  }
  .badge {
    padding: 0.45rem 0.9rem;
    border-radius: var(--r-md);
    font-size: 1.5rem;
    font-weight: 800;
    letter-spacing: 0.06em;
    color: #fff;
    background: var(--faint);
  }
  .badge.pass { background: var(--ok); }
  .badge.fail { background: var(--ng); }
  .badge.batch { background: #0d8076; }
  .badge.reverse { background: #b45309; }
  .badge.running { background: var(--accent); animation: breathe 1s ease-in-out infinite; }
  @keyframes breathe { 50% { opacity: 0.7; } }
  .val {
    font-size: clamp(1.8rem, 3vw, 2.7rem);
    font-weight: 600;
    line-height: 1.1;
  }
  .val small {
    margin-left: 0.35rem;
    font-size: 0.95rem;
    color: var(--faint);
    font-weight: 500;
  }
  .limits {
    position: relative;
    height: 0.65rem;
    margin: 0.9rem 0 0.35rem;
    border-radius: var(--r-pill);
    background: var(--inner);
    border: 1px solid var(--line-soft);
  }
  .win {
    position: absolute;
    top: 0;
    bottom: 0;
    border-radius: var(--r-pill);
    background: color-mix(in srgb, var(--ok) 45%, transparent);
    transition: left var(--t-slow) var(--ease), width var(--t-slow) var(--ease);
  }
  .tgt {
    position: absolute;
    top: -0.3rem;
    bottom: -0.3rem;
    width: 2px;
    margin-left: -1px;
    background: var(--pink);
  }
  .mk.running { background: var(--accent); transition: none; }
  .mk {
    position: absolute;
    top: 50%;
    width: 0.95rem;
    height: 0.95rem;
    margin: -0.475rem 0 0 -0.475rem;
    border-radius: 50%;
    background: var(--ink);
    border: 3px solid var(--surface);
    box-shadow: 0 1px 4px rgb(0 0 0 / 0.35);
    transition: left var(--t-slow) var(--ease-spring);
  }
  .mk.pass { background: var(--ok); }
  .mk.fail { background: var(--ng); }
  .lims {
    display: flex;
    justify-content: space-between;
    font-size: 0.74rem;
    color: var(--faint);
    letter-spacing: 0.04em;
  }
  dl {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 0.35rem 1rem;
    margin: 0.8rem 0 0;
    font-size: 0.9rem;
  }
  dt {
    color: var(--faint);
  }
  dd {
    margin: 0;
    text-align: right;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .mono {
    font-family: var(--mono);
  }

  /* part */
  .code {
    font-size: clamp(1.3rem, 2.2vw, 1.9rem);
    font-weight: 600;
    letter-spacing: 0.04em;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .scan {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    margin-top: 0.55rem;
    padding: 0 0.7rem;
    border-radius: var(--r-md);
    border: 1px solid var(--line);
    background: var(--inner);
    color: var(--faint);
    transition: border-color var(--t-fast), box-shadow var(--t-med);
  }
  .scan:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 22%, transparent);
    color: var(--accent);
  }
  .scan input {
    flex: 1;
    min-width: 0;
    min-height: 2.3rem;
    border: 0;
    outline: none;
    background: transparent;
    color: var(--ink);
    letter-spacing: 0.03em;
  }
  .hint-line {
    margin-top: 0.35rem;
    font-size: 0.8rem;
    color: var(--faint);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .hint-line.bad {
    color: var(--red);
    font-weight: 600;
  }
  .seq {
    display: flex;
    flex-wrap: wrap;
    gap: 0.3rem;
    margin-top: 0.7rem;
  }
  .seq i {
    display: grid;
    place-items: center;
    width: 1.7rem;
    height: 1.7rem;
    border-radius: var(--r-sm);
    background: var(--inner);
    border: 1px solid var(--line-soft);
    font-style: normal;
    font-size: 0.72rem;
    font-weight: 700;
    color: var(--faint);
    transition: background-color var(--t-med), color var(--t-med), border-color var(--t-med);
  }
  .seq i.d {
    background: var(--green-tint);
    color: var(--green);
    border-color: color-mix(in srgb, var(--green) 30%, transparent);
  }
  .seq i.n {
    border: 2px solid var(--green);
    color: var(--ink);
    animation: nextup 1.4s ease-in-out infinite;
  }
  @keyframes nextup {
    50% { border-color: transparent; }
  }
  .counts {
    margin-top: auto;
    padding-top: 0.7rem;
  }
  .counts dd {
    font-weight: 700;
  }
  .ok { color: var(--green); }
  .ng { color: var(--red); }
  .oa { color: var(--teal); }
  .reset {
    align-self: flex-start;
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    margin-top: 0.55rem;
    padding: 0.2rem 0.55rem;
    border-radius: var(--r-sm);
    border: 1px solid var(--line);
    background: transparent;
    color: var(--faint);
    font-size: 0.78rem;
    font-weight: 600;
  }
  .reset:hover {
    color: var(--red);
    border-color: var(--red);
  }

  /* log */
  .table {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
  }
  table {
    width: 100%;
    border-collapse: collapse;
  }
  th {
    position: sticky;
    top: 0;
    background: var(--surface);
    text-align: left;
    font-size: 0.68rem;
    letter-spacing: 0.1em;
    color: var(--faint);
    font-weight: 700;
    padding: 0 0.4rem 0.4rem;
  }
  td {
    padding: 0.38rem 0.4rem;
    border-top: 1px solid var(--line-soft);
    font-size: 0.86rem;
    white-space: nowrap;
  }
  tr:first-child td {
    border-top-color: var(--line);
  }
  .s {
    padding: 0.08rem 0.45rem;
    border-radius: 0.3rem;
    font-size: 0.72rem;
    font-weight: 700;
  }
  .s.pass { background: var(--green-tint); color: var(--green); }
  .s.fail { background: var(--red-tint); color: var(--red); }
  .s.batch { background: var(--teal-tint); color: var(--teal); }
  .s.reverse, .s.neutral { background: var(--amber-tint); color: var(--amber); }
  .empty {
    color: var(--faint);
    text-align: center;
    padding: 1.5rem 0;
  }

  /* trace */
  .plot {
    flex: 1;
    min-height: 7rem;
  }

  /* smaller windows */
  @media (max-width: 1100px) {
    .live {
      grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr);
      grid-template-rows: auto minmax(14rem, 1fr) minmax(14rem, 22rem);
      grid-template-areas: "result part" "trace trace" "log log";
      overflow-y: auto;
    }
  }
  @media (max-width: 680px) {
    .live {
      grid-template-columns: minmax(0, 1fr);
      grid-template-rows: auto auto minmax(14rem, 1fr) minmax(14rem, 22rem);
      grid-template-areas: "result" "part" "trace" "log";
    }
  }
</style>

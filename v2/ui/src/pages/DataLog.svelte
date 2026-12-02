<script lang="ts">
  import { fly, slide } from "svelte/transition";
  import Button from "../components/Button.svelte";
  import Toggle from "../components/Toggle.svelte";
  import Icon from "../components/Icon.svelte";
  import { app, ask, log, st, verdictText, type Row } from "../lib/store.svelte";
  import { host, send } from "../lib/bridge";
  import { ms } from "../lib/appearance";

  const COLS: { key: keyof Row; label: string; w: string; num?: boolean }[] = [
    { key: "no", label: "#", w: "4rem", num: true },
    { key: "time", label: "Time", w: "11.5rem", num: true },
    { key: "status", label: "Status", w: "6.5rem" },
    { key: "torque", label: "Torque", w: "6.5rem", num: true },
    { key: "unit", label: "Unit", w: "4.8rem" },
    { key: "ftime", label: "Time s", w: "6rem", num: true },
    { key: "thread", label: "Thread", w: "5.5rem", num: true },
    { key: "screw", label: "Screw", w: "5rem", num: true },
    { key: "barcode", label: "Barcode", w: "minmax(9rem, 1fr)" },
    { key: "job", label: "Job", w: "3.6rem", num: true },
    { key: "seq", label: "Seq", w: "3.6rem", num: true },
    { key: "prog", label: "Prog", w: "3.8rem", num: true },
    { key: "count", label: "Device count", w: "8.5rem", num: true },
  ];
  const template = COLS.map((c) => c.w).join(" ");

  let viewport: HTMLDivElement;
  let scrollTop = $state(0);
  let height = $state(400);
  let rowH = $state(36);
  let follow = $state(true);
  let selected = $state<Row | null>(null);
  let filter = $state<"all" | "fail">("all");

  const rows = $derived.by(() => {
    void app.resultVersion;
    return filter === "fail" ? log.rows.filter((r) => r.kind === "fail") : log.rows.slice();
  });
  const start = $derived(Math.max(0, Math.floor(scrollTop / rowH) - 6));
  const end = $derived(Math.min(rows.length, Math.ceil((scrollTop + height) / rowH) + 6));
  const visible = $derived(rows.slice(start, end));
  const autosave = $derived(app.st["csv_autosave"] !== false);
  const fails = $derived.by(() => {
    void app.resultVersion;
    return log.rows.reduce((n, r) => n + (r.kind === "fail" ? 1 : 0), 0);
  });

  $effect(() => {
    const measure = () => {
      rowH = Math.round(parseFloat(getComputedStyle(document.documentElement).fontSize) * 2.55) || 36;
      if (viewport) height = viewport.clientHeight;
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(viewport);
    return () => observer.disconnect();
  });

  // follow new results while the view sits at the bottom
  $effect(() => {
    void rows.length;
    if (follow && viewport) requestAnimationFrame(() => {
      if (viewport) viewport.scrollTop = viewport.scrollHeight; // gone if the screen changed
    });
  });

  function scrolled(e: Event) {
    scrollTop = (e.currentTarget as HTMLElement).scrollTop;
  }

  async function exportAs(ext: "csv" | "xml") {
    if (!log.rows.length) {
      send({ action: `export_${ext}`, path: "" });
      return;
    }
    const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, "").replace("T", "-");
    const reply = await host({ host: "pick_save", ext, name: `KL-TCG-${stamp}` });
    if (typeof reply.path === "string" && reply.path) send({ action: `export_${ext}`, path: reply.path });
  }

  async function clear() {
    if (await ask({ title: "Clear the data log?", text: "The view is emptied. Files already saved on disk stay.", icon: "Clear", primary: "Clear", danger: true })) {
      selected = null;
      send({ action: "clear_results" });
    }
  }

  function keyNav(e: KeyboardEvent) {
    if (!viewport || !rows.length || !["ArrowDown", "ArrowUp"].includes(e.key)) return;
    e.preventDefault();
    const i = selected ? rows.indexOf(selected) : -1;
    const next = rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))];
    selected = next;
    const idx = rows.indexOf(next);
    if (idx * rowH < viewport.scrollTop) viewport.scrollTop = idx * rowH;
    else if ((idx + 1) * rowH > viewport.scrollTop + height - rowH) viewport.scrollTop = (idx + 2) * rowH - height;
  }
</script>

<div class="page log">
  <div class="page-head">
    <div>
      <h1 class="page-title">Data log</h1>
      <p class="page-sub">Tightening results of this session. Auto-saved files are kept on disk.</p>
    </div>
    <div class="row">
      <Button variant="accent" icon="ExportCsv" onclick={() => exportAs("csv")}>Export CSV</Button>
      <Button icon="ExportXml" onclick={() => exportAs("xml")}>Export XML</Button>
      <Button variant="danger" icon="Clear" onclick={clear}>Clear view</Button>
    </div>
  </div>

  <div class="bar">
    <div class="stats">
      <span class="stat"><strong class="num">{rows.length === log.rows.length ? log.rows.length.toLocaleString() : `${rows.length.toLocaleString()} / ${log.rows.length.toLocaleString()}`}</strong> results</span>
      <span class="stat fail"><strong class="num">{fails}</strong> NG</span>
      <span class="stat"><Icon name="Barcode" size="1rem" /> {st("barcode", "No active part")}</span>
    </div>
    <div class="row">
      <div class="chips" role="radiogroup" aria-label="Show">
        <button type="button" role="radio" aria-checked={filter === "all"} onclick={() => (filter = "all")}>All</button>
        <button type="button" role="radio" aria-checked={filter === "fail"} onclick={() => (filter = "fail")}>NG only</button>
      </div>
      <Toggle label="Follow new" bind:checked={follow} />
      <Toggle label="Auto-save CSV" checked={autosave} onchange={(on) => send({ action: "csv_autosave", enabled: on })} />
    </div>
  </div>

  <div class="card table" style="--cols: {template}">
    <div class="scroller">
      <div class="head" role="row">
        {#each COLS as c (c.key)}<span role="columnheader" class:num={c.num}>{c.label}</span>{/each}
      </div>
      <div class="viewport" bind:this={viewport} onscroll={scrolled} tabindex="0" role="grid" aria-rowcount={rows.length} onkeydown={keyNav}>
        {#if !rows.length}
          <div class="empty" in:fly={{ y: 8, duration: ms(260) }}>
            <Icon name="DataLog" size="2.4rem" />
            <p>{filter === "fail" ? "No NG results." : "Results appear here as tightenings finish."}</p>
          </div>
        {:else}
          <div class="spacer" style="height: {rows.length * rowH}px">
            {#each visible as r, i (r.key)}
              <div
                class="tr {r.kind}"
                class:sel={selected === r}
                class:fresh={r === app.last}
                role="row"
                tabindex="-1"
                style="transform: translateY({(start + i) * rowH}px); height: {rowH}px"
                onclick={() => (selected = selected === r ? null : r)}
                onkeydown={() => {}}
              >
                {#each COLS as c (c.key)}
                  {#if c.key === "status"}
                    <span role="gridcell"><span class="pill {r.kind}">{verdictText(r.status)}</span></span>
                  {:else}
                    <span role="gridcell" class:num={c.num} title={String(r[c.key])}>{r[c.key] || "—"}</span>
                  {/if}
                {/each}
              </div>
            {/each}
          </div>
        {/if}
      </div>
    </div>
  </div>

  {#if selected}
    <div class="card detail" transition:slide={{ duration: ms(220) }}>
      <span class="pill {selected.kind}">{verdictText(selected.status)}</span>
      <div class="facts">
        <span><b>Result</b> #{selected.no} · {selected.time}</span>
        <span><b>Torque</b> {selected.torque} {selected.unit}</span>
        <span><b>Time</b> {selected.ftime} s</span>
        <span><b>Thread</b> {selected.thread} turns</span>
        <span><b>Screws</b> {selected.screw} {selected.incdec}</span>
        <span><b>Job / Seq / Program</b> {selected.job} / {selected.seq} / {selected.prog}</span>
        <span><b>Device count</b> {selected.count}</span>
        <span><b>Tool</b> {selected.tool || "—"}</span>
        <span><b>Barcode</b> {selected.barcode || "—"}</span>
      </div>
      <Button variant="quiet" size="sm" icon="Close" title="Close details" onclick={() => (selected = null)} />
    </div>
  {/if}
</div>

<style>
  .log {
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem var(--gap);
    margin-bottom: 0.75rem;
  }
  .stats {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }
  .stat {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.3rem 0.8rem;
    border-radius: var(--r-pill);
    background: var(--surface);
    border: 1px solid var(--line);
    font-size: 0.9rem;
    color: var(--subtle);
  }
  .stat strong {
    color: var(--ink);
  }
  .stat.fail strong {
    color: var(--red);
  }
  .chips {
    display: inline-flex;
    padding: 0.2rem;
    gap: 0.2rem;
    border-radius: var(--r-pill);
    background: var(--inner);
    border: 1px solid var(--line);
  }
  .chips button {
    padding: 0.3rem 0.8rem;
    border: 0;
    border-radius: var(--r-pill);
    background: transparent;
    color: var(--subtle);
    font-weight: 560;
    transition: background-color var(--t-fast), color var(--t-fast);
  }
  .chips button[aria-checked="true"] {
    background: var(--surface);
    color: var(--ink);
    box-shadow: var(--shadow);
  }
  .table {
    flex: 1;
    min-height: 12rem;
    padding: 0;
    overflow: hidden;
  }
  .scroller {
    height: 100%;
    overflow-x: auto;
    display: flex;
    flex-direction: column;
  }
  .head,
  .tr {
    display: grid;
    grid-template-columns: var(--cols);
    align-items: center;
    gap: 0.6rem;
    padding: 0 1rem;
  }
  .head {
    flex: none;
    min-width: 88rem;
    min-height: 2.6rem;
    background: var(--inner);
    border-bottom: 1px solid var(--line);
    font-size: 0.82rem;
    font-weight: 700;
    letter-spacing: 0.03em;
    text-transform: uppercase;
    color: var(--subtle);
  }
  .viewport {
    position: relative;
    flex: 1;
    overflow-y: auto;
    overflow-x: hidden;
    min-width: 88rem;
    outline: none;
  }
  .spacer {
    position: relative;
  }
  .tr {
    position: absolute;
    left: 0;
    right: 0;
    border-bottom: 1px solid var(--line-soft);
    cursor: pointer;
    font-size: 0.93rem;
    transition: background-color var(--t-fast);
  }
  .tr span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tr:hover {
    background: var(--inner);
  }
  .tr.fail {
    background: color-mix(in srgb, var(--red-tint) 35%, transparent);
  }
  .tr.sel {
    background: color-mix(in srgb, var(--accent) 16%, var(--surface));
    box-shadow: inset 0.25rem 0 0 var(--accent);
  }
  .tr.fresh {
    animation: fresh 1.4s var(--ease);
  }
  @keyframes fresh {
    from { background: color-mix(in srgb, var(--accent) 28%, transparent); }
  }
  .empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.6rem;
    padding: 3.5rem 1rem;
    color: var(--faint);
  }
  .detail {
    display: flex;
    align-items: flex-start;
    gap: 0.9rem;
    margin-top: 0.75rem;
  }
  .facts {
    flex: 1;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr));
    gap: 0.35rem 1rem;
    font-size: 0.92rem;
  }
  .facts b {
    color: var(--subtle);
    font-weight: 600;
    margin-right: 0.3rem;
  }
</style>

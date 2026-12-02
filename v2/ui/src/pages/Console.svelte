<script lang="ts">
  import { flip } from "svelte/animate";
  import { scale } from "svelte/transition";
  import Button from "../components/Button.svelte";
  import Field from "../components/Field.svelte";
  import Toggle from "../components/Toggle.svelte";
  import { app, linkStatus, log } from "../lib/store.svelte";
  import { send } from "../lib/bridge";
  import { ms } from "../lib/appearance";

  // the options live in the service; remembered here for this window session
  const saved = (window as unknown as { __consoleOpts?: { hide: boolean; pause: boolean; passive: boolean } }).__consoleOpts;
  let command = $state("CMD151");
  let fieldsText = $state("");
  let hide = $state(saved?.hide ?? true);
  let pause = $state(saved?.pause ?? false);
  let passive = $state(saved?.passive ?? false);
  let output: HTMLPreElement;
  let follow = true;

  function options() {
    (window as unknown as { __consoleOpts: object }).__consoleOpts = { hide, pause, passive };
    send({ action: "console_options", hide, pause, passive });
  }

  const lines = $derived.by(() => {
    void app.consoleVersion;
    return log.console.slice(-250);
  });

  function clear() {
    log.console.length = 0;
    app.consoleVersion++;
  }

  $effect(() => {
    void lines;
    if (follow && output) requestAnimationFrame(() => {
      if (output) output.scrollTop = output.scrollHeight; // gone if the screen changed
    });
  });

  function scrolled(e: Event) {
    const el = e.currentTarget as HTMLElement;
    follow = el.scrollTop >= el.scrollHeight - el.clientHeight - 24;
  }

  function sendFrame(e?: Event) {
    e?.preventDefault();
    send({ action: "console", command, fields: fieldsText });
  }

  const headers = $derived(Object.entries(app.headers));
  const online = $derived(linkStatus() === "online");
  const tone = (line: string) => (line.includes("TX [") ? "tx" : line.includes("<TRUNCATED") ? "warn" : line.includes("  RX {") ? "rx" : "info");
</script>

<div class="page con">
  <div class="page-head">
    <div>
      <h1 class="page-title">Frame console</h1>
      <p class="page-sub">KL-TCG traffic as it happens. Raw frames are confirmed before they are sent.</p>
    </div>
  </div>

  <form class="card send" onsubmit={sendFrame}>
    <div class="cmd"><Field label="Command" bind:value={command} mono /></div>
    <div class="fields"><Field label="Comma-separated fields" bind:value={fieldsText} mono placeholder="e.g. 1,2,0,0" /></div>
    <Button variant="accent" icon="Send" type="submit" disabled={!online}>Send frame</Button>
  </form>

  <div class="bar">
    <div class="row">
      <Toggle label="Hide heartbeats" bind:checked={hide} onchange={options} />
      <Toggle label="Pause" bind:checked={pause} onchange={options} />
      <Toggle label="No acknowledgements" bind:checked={passive} onchange={options} />
    </div>
    <Button size="sm" icon="Clear" onclick={clear}>Clear</Button>
  </div>

  {#if headers.length}
    <div class="headers">
      {#each headers as [name, n] (name)}
        <span class="chip" animate:flip={{ duration: ms(200) }} in:scale={{ duration: ms(200) }}><b>{name}</b> <span class="num">{n}</span></span>
      {/each}
    </div>
  {/if}

  <div class="card out">
    <pre bind:this={output} onscroll={scrolled}>{#each lines as line, i (i)}<span class={tone(line)}>{line}
</span>{/each}{#if !lines.length}<span class="info">No frames yet.</span>{/if}</pre>
  </div>
</div>

<style>
  .con {
    display: flex;
    flex-direction: column;
    overflow: hidden;
    gap: 0.75rem;
  }
  .con .page-head {
    margin-bottom: 0;
  }
  .send {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: 0.75rem;
  }
  .cmd {
    width: 10rem;
  }
  .fields {
    flex: 1;
    min-width: 14rem;
  }
  .bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
  }
  .headers {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
  }
  .chip {
    padding: 0.2rem 0.7rem;
    border-radius: var(--r-pill);
    background: var(--violet-tint);
    color: var(--violet);
    font-size: 0.82rem;
  }
  .out {
    flex: 1;
    min-height: 10rem;
    padding: 0;
    overflow: hidden;
  }
  pre {
    margin: 0;
    height: 100%;
    overflow: auto;
    padding: 0.9rem 1rem;
    font-family: var(--mono);
    font-size: 0.84rem;
    line-height: 1.5;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .tx {
    color: var(--blue);
  }
  .rx {
    color: var(--ink);
  }
  .warn {
    color: var(--amber);
  }
  .info {
    color: var(--subtle);
  }
</style>

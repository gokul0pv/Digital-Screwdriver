<script lang="ts">
  import Icon from "./Icon.svelte";

  let {
    options,
    value = $bindable(""),
    label = "",
    onchange,
  }: {
    options: { value: string; label: string; icon?: string }[];
    value?: string;
    label?: string;
    onchange?: (value: string) => void;
  } = $props();

  let host: HTMLDivElement;
  let pill = $state({ left: 0, width: 0, ready: false });

  function measure() {
    const active = host?.querySelector<HTMLButtonElement>("button[aria-checked='true']");
    if (active) pill = { left: active.offsetLeft, width: active.offsetWidth, ready: true };
  }

  $effect(() => {
    void value;
    void options;
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    return () => observer.disconnect();
  });

  function pick(v: string) {
    if (v === value) return;
    value = v;
    onchange?.(v);
  }

  function key(e: KeyboardEvent) {
    const i = options.findIndex((o) => o.value === value);
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = options[(i + step + options.length) % options.length];
    pick(next.value);
    requestAnimationFrame(() => host.querySelector<HTMLButtonElement>("button[aria-checked='true']")?.focus());
  }
</script>

<div class="seg" role="radiogroup" aria-label={label || undefined} bind:this={host} onkeydown={key} tabindex="-1">
  <span class="pill" class:ready={pill.ready} style="transform: translateX({pill.left}px); width: {pill.width}px"></span>
  {#each options as o (o.value)}
    <button
      type="button"
      role="radio"
      aria-checked={o.value === value}
      tabindex={o.value === value ? 0 : -1}
      onclick={() => pick(o.value)}
    >
      {#if o.icon}<Icon name={o.icon} />{/if}
      <span>{o.label}</span>
    </button>
  {/each}
</div>

<style>
  .seg {
    position: relative;
    display: inline-flex;
    flex-wrap: nowrap;
    max-width: 100%;
    overflow-x: auto;
    scrollbar-width: none;
    padding: 0.25rem;
    gap: 0.15rem;
    border-radius: var(--r-lg);
    background: var(--inner);
    border: 1px solid var(--line);
  }
  .seg:focus {
    outline: none;
  }
  .pill {
    position: absolute;
    top: 0.25rem;
    bottom: 0.25rem;
    left: 0;
    border-radius: var(--r-md);
    background: var(--surface);
    border: 1px solid var(--line);
    box-shadow: var(--shadow);
    opacity: 0;
  }
  .pill.ready {
    opacity: 1;
    transition: transform var(--t-med) var(--ease), width var(--t-med) var(--ease);
  }
  button {
    position: relative;
    z-index: 1;
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    padding: 0.45rem 0.95rem;
    min-height: 2.2rem;
    border: 0;
    border-radius: var(--r-md);
    background: transparent;
    color: var(--subtle);
    font-weight: 560;
    white-space: nowrap;
    transition: color var(--t-fast) var(--ease);
  }
  button:hover,
  button[aria-checked="true"] {
    color: var(--ink);
  }
</style>

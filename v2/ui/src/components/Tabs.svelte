<script lang="ts">
  import Icon from "./Icon.svelte";
  import { app, allowed, go, type Page } from "../lib/store.svelte";

  const ITEMS: { page: Page; label: string; icon: string }[] = [
    { page: "dashboard", label: "Live", icon: "Dashboard" },
    { page: "log", label: "Results", icon: "DataLog" },
    { page: "torque", label: "Torque", icon: "TorqueSetup" },
    { page: "engineering", label: "Controller", icon: "Controller" },
    { page: "connection", label: "Link", icon: "Connection" },
    { page: "console", label: "Frames", icon: "Console" },
    { page: "preferences", label: "Settings", icon: "Preferences" },
  ];

  let host: HTMLElement;
  let mark = $state({ left: 0, width: 0, ready: false });

  $effect(() => {
    void app.page;
    const measure = () => {
      const el = host?.querySelector<HTMLElement>("[aria-current='page']");
      if (el) mark = { left: el.offsetLeft, width: el.offsetWidth, ready: true };
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    return () => observer.disconnect();
  });
</script>

<nav class="tabs" aria-label="Screens" bind:this={host}>
  <span class="mark" class:ready={mark.ready} style="transform: translateX({mark.left}px); width: {mark.width}px"></span>
  {#each ITEMS as it, i (it.page)}
    <button type="button" aria-current={app.page === it.page ? "page" : undefined} title="{it.label} (Alt+{i + 1})" onclick={() => go(it.page)}>
      <Icon name={it.icon} size="1.05rem" />
      <span class="label">{it.label}</span>
      {#if !allowed(it.page)}<span class="lock"><Icon name="Lock" size="0.7rem" /></span>{/if}
    </button>
  {/each}
</nav>

<style>
  .tabs {
    position: relative;
    display: flex;
    align-items: center;
    gap: 0.2rem;
    height: 3rem;
    padding: 0 clamp(0.5rem, 1.2vw, 1rem);
    background: var(--surface);
    border-top: 1px solid var(--line);
    overflow-x: auto;
    scrollbar-width: none;
  }
  .mark {
    position: absolute;
    top: 0.4rem;
    bottom: 0.4rem;
    left: 0;
    border-radius: var(--r-md);
    background: var(--blue-tint);
    border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent);
    opacity: 0;
  }
  .mark.ready {
    opacity: 1;
    transition: transform var(--t-med) var(--ease), width var(--t-med) var(--ease);
  }
  button {
    position: relative;
    z-index: 1;
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    min-height: 2.2rem;
    padding: 0.3rem 0.95rem;
    border: 0;
    border-radius: var(--r-md);
    background: transparent;
    color: var(--subtle);
    font-size: 0.9rem;
    font-weight: 600;
    white-space: nowrap;
    transition: color var(--t-fast);
  }
  button:hover {
    color: var(--ink);
  }
  button[aria-current="page"] {
    color: var(--blue);
  }
  .lock {
    display: grid;
    color: var(--faint);
  }
  @media (max-width: 760px) {
    .label { display: none; }
    button[aria-current="page"] .label { display: inline; }
  }
</style>

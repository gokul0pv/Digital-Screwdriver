<script lang="ts">
  import type { Snippet } from "svelte";
  import { fade, scale } from "svelte/transition";
  import { cubicOut } from "svelte/easing";
  import Icon from "./Icon.svelte";
  import { ms } from "../lib/appearance";

  let {
    title,
    icon = "",
    tone = "accent",
    width = "30rem",
    onclose,
    children,
    actions,
  }: {
    title: string;
    icon?: string;
    tone?: "accent" | "danger" | "warning";
    width?: string;
    onclose: () => void;
    children: Snippet;
    actions?: Snippet;
  } = $props();

  let panel: HTMLDivElement;
  const before = document.activeElement as HTMLElement | null;

  const FOCUSABLE = "button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea, [tabindex]:not([tabindex='-1'])";

  $effect(() => {
    // focus the first input, else the last (primary) button
    const items = [...panel.querySelectorAll<HTMLElement>(FOCUSABLE)];
    const first = items.find((el) => el.matches("input, select, textarea")) ?? items[items.length - 1];
    requestAnimationFrame(() => first?.focus());
    return () => before?.focus?.();
  });

  function key(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onclose();
      return;
    }
    if (e.key !== "Tab") return;
    const items = [...panel.querySelectorAll<HTMLElement>(FOCUSABLE)];
    if (!items.length) return;
    const [first, last] = [items[0], items[items.length - 1]];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }
</script>

<div class="scrim" transition:fade={{ duration: ms(180) }} onclick={onclose} aria-hidden="true"></div>
<div class="wrap" onkeydown={key} role="presentation">
  <div
    class="panel"
    role="dialog"
    aria-modal="true"
    aria-label={title}
    style="--w: {width}"
    bind:this={panel}
    transition:scale={{ duration: ms(240), start: 0.94, opacity: 0, easing: cubicOut }}
  >
    <header>
      {#if icon}<span class="badge {tone}"><Icon name={icon} size="1.25rem" /></span>{/if}
      <h2>{title}</h2>
      <button class="close" type="button" aria-label="Close" onclick={onclose}><Icon name="Close" /></button>
    </header>
    <div class="body">{@render children()}</div>
    {#if actions}<footer>{@render actions()}</footer>{/if}
  </div>
</div>

<style>
  .scrim {
    position: fixed;
    inset: 0;
    z-index: 60;
    background: var(--scrim);
    backdrop-filter: blur(3px);
  }
  :global(:root[data-motion="off"]) .scrim {
    backdrop-filter: none;
  }
  .wrap {
    position: fixed;
    inset: 0;
    z-index: 61;
    display: grid;
    place-items: center;
    padding: calc(var(--edge, 0px) + 1rem);
    pointer-events: none;
  }
  .panel {
    pointer-events: auto;
    width: min(var(--w), 100%);
    max-height: calc(100vh - 2rem - 2 * var(--edge, 0px));
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--r-xl);
    box-shadow: var(--shadow-lift), 0 0 0 1px color-mix(in srgb, var(--ink) 4%, transparent);
    overflow: hidden;
  }
  header {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 1.1rem 1.1rem 0.4rem 1.25rem;
  }
  h2 {
    flex: 1;
    font-size: 1.22rem;
    font-weight: 640;
  }
  .badge {
    display: grid;
    place-items: center;
    width: 2.3rem;
    height: 2.3rem;
    border-radius: var(--r-md);
    color: #fff;
    background: var(--blue-icon);
  }
  .badge.danger {
    background: var(--red);
  }
  .badge.warning {
    background: var(--amber-icon);
  }
  .close {
    display: grid;
    place-items: center;
    width: 2.2rem;
    height: 2.2rem;
    border: 0;
    border-radius: var(--r-pill);
    background: transparent;
    color: var(--subtle);
    transition: background-color var(--t-fast), transform var(--t-fast) var(--ease);
  }
  .close:hover {
    background: var(--inner);
    transform: rotate(90deg);
  }
  .body {
    padding: 0.6rem 1.25rem 1rem;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
  }
  footer {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 0.55rem;
    padding: 0.85rem 1.25rem 1.1rem;
    border-top: 1px solid var(--line-soft);
    background: var(--inner);
  }
</style>

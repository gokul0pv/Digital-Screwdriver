<script lang="ts">
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";

  let {
    icon = "",
    variant = "plain",
    size = "md",
    disabled = false,
    busy = false,
    title = "",
    type = "button",
    onclick,
    children,
  }: {
    icon?: string;
    variant?: "accent" | "plain" | "ghost" | "danger" | "quiet";
    size?: "sm" | "md" | "lg";
    disabled?: boolean;
    busy?: boolean;
    title?: string;
    type?: "button" | "submit";
    onclick?: (e: MouseEvent) => unknown;
    children?: Snippet;
  } = $props();

  let running = $state(false);

  async function click(e: MouseEvent) {
    if (running || disabled || busy) return;
    const result = onclick?.(e);
    if (result instanceof Promise) {
      running = true;
      try {
        await result;
      } finally {
        running = false;
      }
    }
  }
</script>

<button
  {type}
  class="btn {variant} {size}"
  class:busy={busy || running}
  disabled={disabled || busy || running}
  title={title || undefined}
  aria-label={title && !children ? title : undefined}
  onclick={click}
>
  {#if busy || running}
    <span class="spin" aria-hidden="true"></span>
  {:else if icon}
    <Icon name={icon} />
  {/if}
  {#if children}<span class="label">{@render children()}</span>{/if}
</button>

<style>
  .btn {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.5rem;
    min-height: 2.45rem;
    padding: 0.45rem 0.95rem;
    border-radius: var(--r-md);
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
    font-weight: 560;
    white-space: nowrap;
    user-select: none;
    transition: transform var(--t-fast) var(--ease), background-color var(--t-fast) var(--ease),
      border-color var(--t-fast) var(--ease), box-shadow var(--t-fast) var(--ease), opacity var(--t-fast);
  }
  .btn:hover:not(:disabled) {
    background: var(--inner);
    border-color: color-mix(in srgb, var(--accent) 45%, var(--line));
    transform: translateY(-1px);
    box-shadow: var(--shadow);
  }
  .btn:active:not(:disabled) {
    transform: translateY(0) scale(0.97);
    box-shadow: none;
  }
  .btn:disabled {
    opacity: 0.55;
    cursor: default;
  }
  .btn.busy {
    opacity: 0.85;
  }
  .accent {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .accent:hover:not(:disabled) {
    background: var(--accent-hover);
    border-color: var(--accent-hover);
  }
  .danger {
    color: var(--red);
    border-color: color-mix(in srgb, var(--red) 45%, var(--line));
  }
  .danger:hover:not(:disabled) {
    background: var(--red-tint);
    border-color: var(--red);
  }
  .ghost,
  .quiet {
    background: transparent;
    border-color: transparent;
  }
  .ghost:hover:not(:disabled) {
    background: var(--inner);
    border-color: var(--line-soft);
    box-shadow: none;
  }
  .quiet:hover:not(:disabled) {
    background: color-mix(in srgb, var(--ink) 7%, transparent);
    box-shadow: none;
  }
  .sm {
    min-height: 2rem;
    padding: 0.3rem 0.7rem;
    font-size: 0.9rem;
    border-radius: var(--r-sm);
  }
  .lg {
    min-height: 2.9rem;
    padding: 0.6rem 1.2rem;
    font-size: 1.04rem;
  }
  .label {
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .spin {
    width: 1em;
    height: 1em;
    border-radius: 50%;
    border: 2px solid currentColor;
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to { transform: rotate(360deg); }
  }
</style>

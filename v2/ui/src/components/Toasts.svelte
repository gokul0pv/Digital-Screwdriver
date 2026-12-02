<script lang="ts">
  import { fly } from "svelte/transition";
  import { flip } from "svelte/animate";
  import { cubicOut } from "svelte/easing";
  import Icon from "./Icon.svelte";
  import { app, dismiss } from "../lib/store.svelte";
  import { ms } from "../lib/appearance";

  const ICON = { error: "Warning", success: "Pass", info: "Info", warning: "Warning" } as const;
</script>

<div class="stack" aria-live="polite">
  {#each app.toasts as t (t.id)}
    <div
      class="toast {t.level}"
      role={t.level === "error" ? "alert" : "status"}
      in:fly={{ x: 40, duration: ms(320), easing: cubicOut }}
      out:fly={{ x: 40, duration: ms(200) }}
      animate:flip={{ duration: ms(240) }}
    >
      <span class="badge"><Icon name={ICON[t.level]} /></span>
      <div class="text">
        <strong>{t.title}</strong>
        {#if t.text}<span>{t.text}</span>{/if}
      </div>
      <button type="button" aria-label="Dismiss" onclick={() => dismiss(t.id)}><Icon name="Close" size="1rem" /></button>
      <span class="timer"></span>
    </div>
  {/each}
</div>

<style>
  .stack {
    position: fixed;
    top: calc(var(--edge, 0px) + 4.2rem);
    right: calc(var(--edge, 0px) + 1rem);
    z-index: 70;
    display: flex;
    flex-direction: column;
    gap: 0.55rem;
    width: min(26rem, calc(100vw - 2rem - 2 * var(--edge, 0px)));
    pointer-events: none;
  }
  .toast {
    position: relative;
    pointer-events: auto;
    display: flex;
    align-items: flex-start;
    gap: 0.7rem;
    padding: 0.8rem 0.7rem 0.8rem 0.85rem;
    border-radius: var(--r-lg);
    background: var(--surface);
    border: 1px solid var(--line);
    border-left: 0.3rem solid var(--tone);
    box-shadow: var(--shadow-lift);
    overflow: hidden;
    --tone: var(--blue);
    --tint: var(--blue-tint);
  }
  .error { --tone: var(--red); --tint: var(--red-tint); }
  .success { --tone: var(--green); --tint: var(--green-tint); }
  .warning { --tone: var(--amber); --tint: var(--amber-tint); }
  .badge {
    display: grid;
    place-items: center;
    flex: none;
    width: 1.9rem;
    height: 1.9rem;
    border-radius: var(--r-sm);
    background: var(--tint);
    color: var(--tone);
  }
  .text {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 0.1rem;
    min-width: 0;
  }
  .text span {
    color: var(--subtle);
    font-size: 0.9rem;
    overflow-wrap: anywhere;
    white-space: pre-line;
    max-height: 9.5em;
    overflow-y: auto;
  }
  button {
    display: grid;
    place-items: center;
    flex: none;
    width: 1.8rem;
    height: 1.8rem;
    border: 0;
    border-radius: var(--r-pill);
    background: transparent;
    color: var(--subtle);
  }
  button:hover {
    background: var(--inner);
  }
  .timer {
    position: absolute;
    left: 0;
    bottom: 0;
    height: 2px;
    width: 100%;
    background: var(--tone);
    opacity: 0.45;
    transform-origin: left;
    animation: drain 4.5s linear forwards;
  }
  .error .timer { animation-duration: 12s; }
  .warning .timer { animation-duration: 8s; }
  @keyframes drain {
    to { transform: scaleX(0); }
  }
</style>

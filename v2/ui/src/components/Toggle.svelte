<script lang="ts">
  let {
    label,
    checked = $bindable(false),
    hint = "",
    onchange,
  }: { label: string; checked?: boolean; hint?: string; onchange?: (checked: boolean) => void } = $props();
</script>

<label class="toggle">
  <input type="checkbox" role="switch" bind:checked onchange={() => onchange?.(checked)} />
  <span class="track" aria-hidden="true"><span class="thumb"></span></span>
  <span class="text">
    <span>{label}</span>
    {#if hint}<span class="hint">{hint}</span>{/if}
  </span>
</label>

<style>
  .toggle {
    position: relative;
    display: flex;
    align-items: center;
    gap: 0.7rem;
    cursor: pointer;
    min-height: 2.45rem;
    user-select: none;
  }
  input {
    position: absolute;
    opacity: 0;
    width: 1px;
    height: 1px;
  }
  .track {
    flex: none;
    position: relative;
    width: 2.6rem;
    height: 1.45rem;
    border-radius: var(--r-pill);
    background: var(--inner);
    border: 1.5px solid var(--subtle);
    transition: background-color var(--t-med) var(--ease), border-color var(--t-med) var(--ease);
  }
  .thumb {
    position: absolute;
    top: 50%;
    left: 0.2rem;
    width: 0.85rem;
    height: 0.85rem;
    border-radius: 50%;
    background: var(--subtle);
    transform: translateY(-50%);
    transition: left var(--t-med) var(--ease-spring), width var(--t-fast) var(--ease),
      background-color var(--t-med) var(--ease);
  }
  .toggle:active .thumb {
    width: 1.1rem;
  }
  input:checked + .track {
    background: var(--accent);
    border-color: var(--accent);
  }
  input:checked + .track .thumb {
    left: calc(100% - 1.05rem);
    background: #fff;
  }
  .toggle:active input:checked + .track .thumb {
    left: calc(100% - 1.3rem);
  }
  input:focus-visible + .track {
    outline: 2px solid var(--focus);
    outline-offset: 2px;
  }
  .text {
    display: flex;
    flex-direction: column;
  }
  .hint {
    font-size: 0.8rem;
    color: var(--faint);
  }
</style>

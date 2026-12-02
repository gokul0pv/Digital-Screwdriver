<script lang="ts">
  let {
    label,
    value = $bindable(""),
    choices = [],
    type = "text",
    placeholder = "",
    hint = "",
    suffix = "",
    mono = false,
    disabled = false,
    list = "",
    autocomplete = "off",
    oninput,
    onchange,
    onkeydown,
    ref = $bindable(),
  }: {
    label: string;
    value?: string;
    choices?: string[];
    type?: string;
    placeholder?: string;
    hint?: string;
    suffix?: string;
    mono?: boolean;
    disabled?: boolean;
    list?: string;
    autocomplete?: AutoFill;
    oninput?: (e: Event) => void;
    onchange?: (value: string) => void;
    onkeydown?: (e: KeyboardEvent) => void;
    ref?: HTMLInputElement | HTMLSelectElement;
  } = $props();

  const id = `f${Math.random().toString(36).slice(2, 9)}`;
  // a value the service sent that is not in the list is still shown
  const options = $derived(choices.includes(value) || !value ? choices : [value, ...choices]);
</script>

<label class="field" class:disabled for={id}>
  <span class="label">{label}</span>
  <span class="box">
    {#if choices.length}
      <select {id} bind:value bind:this={ref} {disabled} onchange={() => onchange?.(value)}>
        {#each options as option (option)}
          <option value={option}>{option}</option>
        {/each}
      </select>
      <span class="chev" aria-hidden="true"></span>
    {:else}
      <input
        {id}
        {type}
        bind:value
        bind:this={ref}
        {placeholder}
        {disabled}
        {autocomplete}
        list={list || undefined}
        class:mono
        spellcheck="false"
        {oninput}
        {onkeydown}
        onchange={() => onchange?.(value)}
      />
      {#if suffix}<span class="suffix">{suffix}</span>{/if}
    {/if}
  </span>
  {#if hint}<span class="hint">{hint}</span>{/if}
</label>

<style>
  .field {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    min-width: 0;
  }
  .label {
    font-size: 0.86rem;
    font-weight: 600;
    color: var(--subtle);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .box {
    position: relative;
    display: flex;
    align-items: center;
    border-radius: var(--r-md);
    background: var(--inner);
    border: 1px solid var(--line);
    transition: border-color var(--t-fast) var(--ease), box-shadow var(--t-fast) var(--ease),
      background-color var(--t-fast) var(--ease);
  }
  .box:hover {
    border-color: color-mix(in srgb, var(--accent) 50%, var(--line));
  }
  .box:focus-within {
    border-color: var(--accent);
    background: var(--surface);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 22%, transparent);
  }
  input,
  select {
    width: 100%;
    min-width: 0;
    min-height: 2.45rem;
    padding: 0.42rem 0.8rem;
    border: 0;
    outline: none;
    background: transparent;
    border-radius: inherit;
  }
  input:focus-visible,
  select:focus-visible {
    outline: none;
  }
  select {
    appearance: none;
    padding-right: 2.2rem;
    cursor: pointer;
  }
  select option {
    background: var(--surface);
    color: var(--ink);
  }
  .chev {
    position: absolute;
    right: 0.9rem;
    width: 0.5rem;
    height: 0.5rem;
    border-right: 2px solid var(--subtle);
    border-bottom: 2px solid var(--subtle);
    transform: translateY(-25%) rotate(45deg);
    pointer-events: none;
    transition: transform var(--t-fast) var(--ease);
  }
  .box:focus-within .chev {
    transform: translateY(10%) rotate(225deg);
  }
  .suffix {
    padding-right: 0.8rem;
    color: var(--subtle);
    font-size: 0.9rem;
    white-space: nowrap;
  }
  .mono {
    font-family: var(--mono);
  }
  .hint {
    font-size: 0.8rem;
    color: var(--faint);
  }
  .disabled {
    opacity: 0.6;
  }
</style>

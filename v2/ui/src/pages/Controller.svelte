<script lang="ts">
  import { fly, slide } from "svelte/transition";
  import { cubicOut } from "svelte/easing";
  import Button from "../components/Button.svelte";
  import Field from "../components/Field.svelte";
  import Segmented from "../components/Segmented.svelte";
  import Icon from "../components/Icon.svelte";
  import { app, linkStatus, st } from "../lib/store.svelte";
  import { send } from "../lib/bridge";
  import { fields, loadProfile, read, saveProfile, write } from "../lib/forms";
  import { ms } from "../lib/appearance";

  let section = $state("device");
  let rawOpen = $state(false);
  const online = $derived(linkStatus() === "online");

  const SECTIONS = [
    { value: "device", label: "Device info", icon: "Info" },
    { value: "controller", label: "Settings", icon: "Preferences" },
    { value: "step", label: "Tightening step", icon: "SetTorque" },
    { value: "program", label: "Program", icon: "TorqueSetup" },
    { value: "job", label: "Job sequence", icon: "ScrewCount" },
  ];
  const ABOUT: Record<string, string> = {
    controller: "Read the current settings before writing. Output Select controls the controller's output mode.",
    step: "Read the step you want to edit. Torque values use the controller's current unit.",
    program: "Read the program first: a write carries the controller's calibration formula back unchanged.",
    job: "Read the job to load all 50 program and repeat pairs, then write both halves.",
  };

  const deviceKeys = $derived(Object.keys(app.st).filter((k) => k.startsWith("device/")));
  const main = (form: string) => fields(form).filter((f) => !f.label.startsWith("Slot ") && f.label !== "Read index" && !f.label.startsWith("Seq "));
  const slots = (form: string) => fields(form).filter((f) => f.label.startsWith("Slot "));
  const seqs = Array.from({ length: 50 }, (_, i) => String(i + 1).padStart(2, "0"));

  function noteTone(note: string) {
    if (/^Loaded|^Formula read|acknowledged/.test(note)) return "good";
    if (/^Reading/.test(note)) return "busy";
    return "";
  }
</script>

<div class="page">
  <div class="wrap">
    <div class="page-head">
      <div>
        <h1 class="page-title">Controller</h1>
        <p class="page-sub">Read, edit and write the controller's parameters. Every write is checked before it is sent and asks for confirmation.</p>
      </div>
    </div>

    <div class="tabs"><Segmented label="Controller section" bind:value={section} options={SECTIONS} /></div>

    {#key section}
      <div class="stack" in:fly={{ x: 18, duration: ms(260), easing: cubicOut }}>
        {#if section === "device"}
          <section class="card">
            <div class="facts">
              {#each deviceKeys as key, i (key)}
                <div class="fact" style="--delay: {i * 25}ms">
                  <span class="caption">{key.slice(7)}</span>
                  {#key st(key)}<strong in:fly={{ y: 6, duration: ms(220) }}>{st(key, "—")}</strong>{/key}
                </div>
              {/each}
            </div>
          </section>
          <div class="row">
            <Button icon="Limits" disabled={!online} onclick={() => send({ action: "limits" })}>Read tool limits</Button>
            <span class="caption">{st("tool_limits", "Tool limits have not been read.")}</span>
          </div>
        {:else}
          {@const form = section}
          <section class="card stack">
            <p class="caption">{ABOUT[form]}</p>
            <div class="row">
              {#if form === "step" || form === "program"}
                <div class="index"><Field label={form === "step" ? "Step number" : "Program number"} bind:value={app.drafts[`${form}/Read index`]} /></div>
              {:else if form === "job"}
                <div class="index"><Field label="Job number" bind:value={app.drafts["job/Job number"]} /></div>
              {/if}
              <div class="row actions">
                <Button variant="accent" icon="Read" disabled={!online} onclick={() => read(form)}>Read from controller</Button>
                <Button icon="Write" disabled={!online} onclick={() => write(form)}>Write to controller</Button>
                {#if form === "step" || form === "program"}
                  <Button variant="ghost" icon="Save" onclick={() => saveProfile(form, form === "step" ? "Tightening step" : "Program")}>Save profile</Button>
                  <Button variant="ghost" icon="Load" onclick={() => loadProfile(form)}>Load profile</Button>
                {/if}
              </div>
            </div>
            {#key st(`${form}/note`)}
              <div class="note {noteTone(st(`${form}/note`))}">
                <Icon name={noteTone(st(`${form}/note`)) === "good" ? "Pass" : "Info"} />
                <span>{st(`${form}/note`, "Read from the controller before writing.")}</span>
              </div>
            {/key}
            {#if form === "step" && st("step/unit_note")}<p class="caption">{st("step/unit_note")}</p>{/if}
          </section>

          {#if form === "job"}
            <section class="card stack">
              <div class="grid-fields">
                {#each main("job").filter((f) => f.label !== "Job number") as f (f.label)}
                  <Field label={f.label} bind:value={app.drafts[`job/${f.label}`]} choices={f.choices} />
                {/each}
              </div>
            </section>
            <section class="card">
              <div class="seq-grid">
                {#each [0, 1] as half (half)}
                  <div class="seq-half">
                    <div class="seq-row head"><span>Seq</span><span>Program</span><span>Repeat</span></div>
                    {#each seqs.slice(half * 25, half * 25 + 25) as n (n)}
                      <div class="seq-row" class:used={app.drafts[`job/Seq ${n} · Program`] !== "0"}>
                        <span class="num">{n}</span>
                        <input aria-label="Sequence {n} program" class="num" bind:value={app.drafts[`job/Seq ${n} · Program`]} />
                        <input aria-label="Sequence {n} repeat" class="num" bind:value={app.drafts[`job/Seq ${n} · Repeat`]} />
                      </div>
                    {/each}
                  </div>
                {/each}
              </div>
            </section>
          {:else}
            <section class="card">
              <div class="grid-fields">
                {#each main(form) as f (f.label)}
                  <Field label={f.label} bind:value={app.drafts[`${form}/${f.label}`]} choices={f.choices} />
                {/each}
              </div>
            </section>
            {#if slots(form).length}
              <section class="card raw">
                <button type="button" class="raw-head" aria-expanded={rawOpen} onclick={() => (rawOpen = !rawOpen)}>
                  <span class="chev" class:open={rawOpen}><Icon name="Chevron" /></span>
                  <span class="section-title">Raw controller fields</span>
                  <span class="caption">Every write slot, as read from the controller</span>
                </button>
                {#if rawOpen}
                  <div class="grid-fields raw-grid" transition:slide={{ duration: ms(240) }}>
                    {#each slots(form) as f (f.label)}
                      <Field label={f.label} bind:value={app.drafts[`${form}/${f.label}`]} mono />
                    {/each}
                  </div>
                {/if}
              </section>
            {/if}
          {/if}
        {/if}
      </div>
    {/key}
  </div>
</div>

<style>
  .wrap {
    max-width: 82rem;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: var(--gap);
  }
  .wrap .page-head {
    margin-bottom: 0;
  }
  .tabs {
    position: sticky;
    top: calc(-1 * var(--pad));
    z-index: 5;
    padding: 0.3rem 0;
    background: linear-gradient(var(--canvas) 70%, transparent);
  }
  .facts {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 13rem), 1fr));
    gap: 0.7rem;
  }
  .fact {
    display: flex;
    flex-direction: column;
    gap: 0.1rem;
    padding: 0.65rem 0.85rem;
    border-radius: var(--r-md);
    background: var(--inner);
    border: 1px solid var(--line-soft);
    animation: pop var(--t-med) var(--ease) both;
    animation-delay: var(--delay);
    min-width: 0;
  }
  .fact strong {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  @keyframes pop {
    from { opacity: 0; transform: scale(0.97); }
  }
  .index {
    width: 10rem;
  }
  .actions {
    align-self: flex-end;
  }
  .note.good {
    color: var(--green);
    background: var(--green-tint);
    border-color: color-mix(in srgb, var(--green) 30%, transparent);
  }
  .note.busy {
    color: var(--blue);
    background: var(--blue-tint);
  }
  .raw {
    padding: 0;
    overflow: hidden;
  }
  .raw-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem;
    width: 100%;
    padding: var(--pad);
    border: 0;
    background: transparent;
    text-align: left;
  }
  .raw-head:hover {
    background: var(--inner);
  }
  .chev {
    display: grid;
    transition: transform var(--t-med) var(--ease);
  }
  .chev.open {
    transform: rotate(90deg);
  }
  .raw-grid {
    padding: 0 var(--pad) var(--pad);
  }
  .seq-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr));
    gap: 0.4rem 1.6rem;
  }
  .seq-row {
    display: grid;
    grid-template-columns: 3rem 1fr 1fr;
    align-items: center;
    gap: 0.5rem;
    padding: 0.12rem 0.3rem;
    border-radius: var(--r-sm);
    transition: background-color var(--t-fast);
  }
  .seq-row.head {
    font-size: 0.8rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--subtle);
    padding-bottom: 0.4rem;
  }
  .seq-row.used {
    background: color-mix(in srgb, var(--amber-tint) 55%, transparent);
  }
  .seq-row span.num {
    font-weight: 650;
    color: var(--subtle);
    text-align: center;
  }
  .seq-row input {
    min-width: 0;
    min-height: 2.1rem;
    padding: 0.25rem 0.6rem;
    border-radius: var(--r-sm);
    border: 1px solid var(--line);
    background: var(--inner);
    outline: none;
    transition: border-color var(--t-fast), box-shadow var(--t-fast);
  }
  .seq-row input:focus {
    border-color: var(--accent);
    background: var(--surface);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 20%, transparent);
  }
</style>

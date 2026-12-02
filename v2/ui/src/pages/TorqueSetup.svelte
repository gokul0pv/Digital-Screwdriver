<script lang="ts">
  import Button from "../components/Button.svelte";
  import Field from "../components/Field.svelte";
  import Icon from "../components/Icon.svelte";
  import { app, linkStatus, st } from "../lib/store.svelte";
  import { convertTorque, loadProfile, read, saveProfile, write } from "../lib/forms";

  const FORM = "torque";
  const TORQUE = ["Set Torque", "HI Torque", "LO Torque"];
  const unitChoices = $derived(app.forms[FORM]?.find((f) => f.label === "Unit")?.choices ?? []);
  let lastUnit = $state(app.drafts[`${FORM}/Unit`] ?? "kgf.cm");

  // the service sets the unit when it loads the step: follow it without converting
  $effect(() => {
    const u = app.st[`${FORM}/Unit`];
    if (typeof u === "string") lastUnit = u;
  });

  function unitChanged(unit: string) {
    convertTorque(FORM, TORQUE, lastUnit, unit);
    lastUnit = unit;
  }

  const unit = $derived(app.drafts[`${FORM}/Unit`] ?? "");
  const online = $derived(linkStatus() === "online");
  const note = $derived(st(`${FORM}/note`, "Load the running step from the controller before changing it."));
  const good = $derived(note.startsWith("Loaded") || note.startsWith("Write sent"));
  const bad = $derived(/first|Connect|Waiting|blocked/.test(note));

  // where the set torque sits between LO and HI
  const band = $derived.by(() => {
    const [set, hi, lo] = ["Set Torque", "HI Torque", "LO Torque"].map((l) => parseFloat(app.drafts[`${FORM}/${l}`] ?? ""));
    if (![set, hi, lo].every(Number.isFinite) || hi <= lo) return null;
    return { pos: Math.max(0, Math.min(1, (set - lo) / (hi - lo))), ok: set >= lo && set <= hi };
  });
</script>

<div class="page">
  <div class="wrap">
    <div class="page-head">
      <div>
        <h1 class="page-title">Torque setup</h1>
        <p class="page-sub">Change the set torque, limits and speed of the step the controller is running now.</p>
      </div>
    </div>

    <section class="card target">
      <span class="t-badge"><Icon name="TorqueSetup" size="1.6rem" /></span>
      <div>
        <span class="caption">Running step</span>
        <strong>{st(`${FORM}/target`, "Not loaded yet")}</strong>
      </div>
      <span class="spacer"></span>
      <Button variant="accent" size="lg" icon="Read" disabled={!online} onclick={() => read(FORM)}>Load from controller</Button>
    </section>

    <div class="note" class:good class:bad>
      <Icon name={good ? "Pass" : bad ? "Warning" : "Info"} />
      <span>{note}</span>
    </div>

    <section class="card">
      <div class="grid">
        <Field label="Torque unit" bind:value={app.drafts[`${FORM}/Unit`]} choices={unitChoices} onchange={unitChanged} />
        <Field label="Set torque" bind:value={app.drafts[`${FORM}/Set Torque`]} suffix={unit} />
        <Field label="HI torque" bind:value={app.drafts[`${FORM}/HI Torque`]} suffix={unit} />
        <Field label="LO torque" bind:value={app.drafts[`${FORM}/LO Torque`]} suffix={unit} />
        <Field label="RPM" bind:value={app.drafts[`${FORM}/RPM`]} suffix="rpm" />
      </div>

      {#if band}
        <div class="band" class:out={!band.ok} aria-hidden="true">
          <span class="lo">LO</span>
          <span class="track"><span class="mark" style="left: {band.pos * 100}%"></span></span>
          <span class="hi">HI</span>
        </div>
      {/if}

      <div class="actions">
        <Button variant="accent" icon="Write" disabled={!online} onclick={() => write(FORM)}>Write to controller</Button>
        <Button icon="Save" onclick={() => saveProfile(FORM, "Torque setup")}>Save profile</Button>
        <Button icon="Load" onclick={() => loadProfile(FORM)}>Load profile</Button>
      </div>
    </section>

    {#if st("tool_limits")}
      <p class="caption limits"><Icon name="Limits" size="1rem" /> Tool limits: {st("tool_limits")}</p>
    {/if}
  </div>
</div>

<style>
  .wrap {
    max-width: 62rem;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: var(--gap);
  }
  .wrap .page-head {
    margin-bottom: 0;
  }
  .target {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.9rem;
    background: var(--pink-tint);
    border-color: color-mix(in srgb, var(--pink) 30%, var(--line));
  }
  .target strong {
    display: block;
    font-size: 1.15rem;
  }
  .t-badge {
    display: grid;
    place-items: center;
    width: 3rem;
    height: 3rem;
    border-radius: var(--r-lg);
    background: var(--pink-icon);
    color: #fff;
  }
  .spacer {
    flex: 1;
  }
  .note.good {
    color: var(--green);
    background: var(--green-tint);
    border-color: color-mix(in srgb, var(--green) 30%, transparent);
  }
  .note.bad {
    color: var(--red);
    background: var(--red-tint);
    border-color: color-mix(in srgb, var(--red) 30%, transparent);
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 13rem), 1fr));
    gap: 0.9rem var(--gap);
  }
  .band {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    margin-top: 1.1rem;
    font-size: 0.78rem;
    font-weight: 700;
    color: var(--subtle);
  }
  .track {
    position: relative;
    flex: 1;
    height: 0.5rem;
    border-radius: var(--r-pill);
    background: linear-gradient(90deg, var(--amber-tint), var(--green-tint) 30%, var(--green-tint) 70%, var(--amber-tint));
    border: 1px solid var(--line-soft);
  }
  .mark {
    position: absolute;
    top: 50%;
    width: 1.05rem;
    height: 1.05rem;
    border-radius: 50%;
    background: var(--green);
    border: 3px solid var(--surface);
    box-shadow: var(--shadow);
    transform: translate(-50%, -50%);
    transition: left var(--t-slow) var(--ease-spring), background-color var(--t-med);
  }
  .band.out .mark {
    background: var(--red);
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.55rem;
    margin-top: 1.2rem;
  }
  .limits {
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
</style>

<script lang="ts">
  import { onDestroy } from "svelte";
  import Button from "../components/Button.svelte";
  import Field from "../components/Field.svelte";
  import Toggle from "../components/Toggle.svelte";
  import Segmented from "../components/Segmented.svelte";
  import Dialog from "../components/Dialog.svelte";
  import Icon from "../components/Icon.svelte";
  import { app, text, toast } from "../lib/store.svelte";
  import { host, hostNotify, savePreferences, send } from "../lib/bridge";
  import { applyAppearance } from "../lib/appearance";

  const p = app.preferences;
  const flag = (v: unknown, d = true) => (v === undefined || v === null ? d : v !== false && v !== "false");

  let length = $state(text(p.barcode_len));
  let prefix = $state(text(p.barcode_prefix));
  let enforce = $state(flag(p.barcode_enforce));
  let upper = $state(flag(p.barcode_upper));
  let folder = $state(text(p.xml_dir));
  let xml = $state(flag(p.xml_enabled));
  let unassigned = $state(flag(p.xml_unassigned));
  let csv = $state(flag(app.st["csv_autosave"] ?? p.csv_autosave));
  let theme = $state(text(app.st["theme"] ?? p.theme) || "system");
  let motion = $state(flag(p.ui_motion));
  const scaleLabel = (v: string) => (/^\d+$/.test(v) ? `${v}%` : "Auto");
  let scale = $state(scaleLabel(text(p.ui_scale)));
  const scaleValue = (label: string) => (label === "Auto" ? "auto" : label.replace("%", ""));
  let margin = $state(Number(text(p.ui_margin)) || 0);
  let saved = false;

  const SCALES = ["Auto", "80%", "90%", "100%", "110%", "125%", "150%"];

  // appearance previews live; leaving without saving puts it back
  $effect(() => {
    applyAppearance({ theme, ui_motion: motion, ui_scale: scaleValue(scale), ui_margin: String(margin) });
  });
  onDestroy(() => {
    if (!saved) applyAppearance(app.preferences);
  });

  function save() {
    const len = length.trim() || "0";
    if (!/^\d+$/.test(len)) {
      toast("Check the barcode length", "Enter a whole number, or 0 for any length.", "error");
      return;
    }
    saved = true;
    savePreferences({
      barcode_len: len, barcode_prefix: prefix.trim(), barcode_enforce: enforce, barcode_upper: upper,
      xml_dir: folder.trim(), xml_enabled: xml, xml_unassigned: unassigned, csv_autosave: csv,
      theme, ui_motion: motion, ui_scale: scaleValue(scale), ui_margin: String(margin),
    });
  }

  async function browse() {
    const reply = await host({ host: "pick_folder", start: folder });
    if (typeof reply.path === "string" && reply.path) folder = reply.path;
  }

  // ---- password -------------------------------------------------------------------------
  let pwOpen = $state(false);
  let account = $state("Operator");
  let current = $state("");
  let next = $state("");
  let again = $state("");

  function openPassword() {
    account = "Operator";
    current = next = again = "";
    pwOpen = true;
  }

  function changePassword(e?: Event) {
    e?.preventDefault();
    if (next !== again) {
      toast("Passwords differ", "Enter the same new password in both fields.", "error");
      return;
    }
    if (next.length < 4) {
      toast("Password too short", "Use at least four characters.", "error");
      return;
    }
    send({ action: "password", role: account.toLowerCase(), current, password: next });
    pwOpen = false;
  }
</script>

<div class="page">
  <div class="wrap">
    <div class="page-head">
      <div>
        <h1 class="page-title">Preferences</h1>
        <p class="page-sub">Barcode rules, result files and how the window looks on this station.</p>
      </div>
      <div class="row">
        <Button icon="Password" onclick={openPassword}>Change password</Button>
        <Button variant="accent" icon="Save" onclick={save}>Save preferences</Button>
      </div>
    </div>

    <div class="cols">
      <section class="card stack">
        <h2 class="section-title"><Icon name="Barcode" /> Barcodes</h2>
        <div class="grid-fields">
          <Field label="Barcode length" bind:value={length} hint="0 allows any length" />
          <Field label="Required prefix" bind:value={prefix} placeholder="None" />
        </div>
        <Toggle label="Check barcodes before a part starts" bind:checked={enforce} />
        <Toggle label="Change barcodes to upper case" bind:checked={upper} />
      </section>

      <section class="card stack">
        <h2 class="section-title"><Icon name="Folder" /> Result files</h2>
        <div class="folder">
          <Field label="XML folder" bind:value={folder} />
          <Button icon="Browse" onclick={browse}>Browse</Button>
          <Button variant="ghost" icon="Folder" title="Open the folder" onclick={() => hostNotify({ host: "open_folder", path: folder })} />
        </div>
        <Toggle label="Save one XML file per part" hint="<barcode>.xml in the vendor layout" bind:checked={xml} />
        <Toggle label="Keep results without a barcode" hint="in NO-BARCODE.xml" bind:checked={unassigned} />
        <Toggle label="Auto-save every result to CSV" bind:checked={csv} />
      </section>

      <section class="card stack wide">
        <h2 class="section-title"><Icon name="Appearance" /> Appearance and display</h2>
        <div class="appearance">
          <div class="stack tight">
            <span class="label">Theme</span>
            <Segmented label="Theme" bind:value={theme} options={[
              { value: "system", label: "System", icon: "SystemTheme" },
              { value: "light", label: "Light", icon: "LightTheme" },
              { value: "dark", label: "Dark", icon: "DarkTheme" },
            ]} />
          </div>
          <Toggle label="Animations" hint="Turn off on very slow PCs" bind:checked={motion} />
          <Field label="Display size" bind:value={scale} choices={SCALES} hint="Auto fits the text to the window" />
          <div class="stack tight">
            <label class="label" for="edge">Screen edge margin · <span class="num">{margin}px</span></label>
            <input id="edge" type="range" min="0" max="48" step="2" bind:value={margin} />
            <span class="hint">Raise it if a TV-style screen cuts off the window's edges when maximized.</span>
          </div>
        </div>
      </section>
    </div>
  </div>
</div>

{#if pwOpen}
  <Dialog title="Change password" icon="Password" onclose={() => (pwOpen = false)} width="26rem">
    <form class="stack" onsubmit={changePassword}>
      <Field label="Account" bind:value={account} choices={["Operator", "Engineer"]} />
      {#if account === "Engineer"}
        <Field label="Current engineer password" type="password" bind:value={current} autocomplete="current-password" />
      {/if}
      <Field label="New password" type="password" bind:value={next} autocomplete="new-password" />
      <Field label="Confirm new password" type="password" bind:value={again} autocomplete="new-password" />
      <button type="submit" hidden aria-hidden="true"></button>
    </form>
    {#snippet actions()}
      <Button variant="ghost" onclick={() => (pwOpen = false)}>Cancel</Button>
      <Button variant="accent" icon="Save" onclick={() => changePassword()}>Save</Button>
    {/snippet}
  </Dialog>
{/if}

<style>
  .wrap {
    max-width: 82rem;
    margin: 0 auto;
  }
  .cols {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 26rem), 1fr));
    gap: var(--gap);
  }
  .wide {
    grid-column: 1 / -1;
  }
  .section-title {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  .folder {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto auto;
    align-items: end;
    gap: 0.5rem;
  }
  .appearance {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr));
    gap: 1rem var(--gap);
    align-items: start;
  }
  .tight {
    gap: 0.35rem;
  }
  .label {
    font-size: 0.86rem;
    font-weight: 600;
    color: var(--subtle);
  }
  .hint {
    font-size: 0.8rem;
    color: var(--faint);
  }
  input[type="range"] {
    width: 100%;
    accent-color: var(--accent);
    height: 2.2rem;
  }
</style>

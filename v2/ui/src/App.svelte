<script lang="ts">
  import { fly } from "svelte/transition";
  import { cubicOut } from "svelte/easing";
  import Header from "./components/Header.svelte";
  import Tabs from "./components/Tabs.svelte";
  import Toasts from "./components/Toasts.svelte";
  import Dialog from "./components/Dialog.svelte";
  import Button from "./components/Button.svelte";
  import Field from "./components/Field.svelte";
  import Live from "./pages/Live.svelte";
  import DataLog from "./pages/DataLog.svelte";
  import TorqueSetup from "./pages/TorqueSetup.svelte";
  import Connection from "./pages/Connection.svelte";
  import Controller from "./pages/Controller.svelte";
  import Console from "./pages/Console.svelte";
  import Preferences from "./pages/Preferences.svelte";
  import { app, allowed, go, role, type Role } from "./lib/store.svelte";
  import { send } from "./lib/bridge";
  import { ms } from "./lib/appearance";

  // ---- sign-in ----------------------------------------------------------------------------
  let signRole = $state("Engineer");
  let password = $state("");

  $effect(() => {
    if (app.signIn) {
      signRole = app.signIn.required === "operator" ? "Operator" : "Engineer";
      password = "";
    }
  });

  // after a sign-in, open the page that asked for it
  $effect(() => {
    const r = role();
    const pending = app.pendingPage;
    if (pending && r && allowed(pending)) {
      app.pendingPage = null;
      app.page = pending;
    }
    if (!allowed(app.page)) app.page = "dashboard";
  });

  function submitSignIn(e?: Event) {
    e?.preventDefault();
    send({ action: "sign_in", role: signRole.toLowerCase(), password });
    password = "";
    app.signIn = null;
  }

  function cancelSignIn() {
    app.signIn = null;
    app.pendingPage = null;
  }

  // ---- service confirmations ----------------------------------------------------------------
  function answer(accept: boolean) {
    const c = app.confirm;
    app.confirm = null;
    if (c) send({ action: "confirm", id: c.id, accept });
  }

  function answerAsk(ok: boolean) {
    const a = app.ask;
    app.ask = null;
    a?.resolve(ok);
  }

  // ---- barcode scanner anywhere -----------------------------------------------------------
  // A scanner types fast and ends with Enter/Tab (or just stops); typing into a field is left alone.
  let buffer = "";
  let lastKey = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function dialogOpen() {
    return !!(app.signIn || app.confirm || app.ask || app.drawer);
  }

  function editing(target: EventTarget | null) {
    const el = target as HTMLElement | null;
    return !!el && (el.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName));
  }

  function flush() {
    clearTimeout(timer);
    const code = buffer.trim();
    buffer = "";
    if (code) send({ action: "scan", code });
  }

  function globalKey(e: KeyboardEvent) {
    if (dialogOpen() || editing(e.target) || e.ctrlKey || e.altKey || e.metaKey) return;
    if ((e.key === "Enter" || e.key === "Tab") && buffer) {
      e.preventDefault();
      flush();
      return;
    }
    if (e.key.length !== 1) return;
    const now = performance.now();
    buffer = now - lastKey < 1000 ? buffer + e.key : e.key;
    lastKey = now;
    clearTimeout(timer);
    timer = setTimeout(flush, 150);
  }

  const PAGES = { dashboard: Live, log: DataLog, torque: TorqueSetup, connection: Connection,
                  engineering: Controller, console: Console, preferences: Preferences };
  const Current = $derived(PAGES[app.page] ?? Live);

  function keys(e: KeyboardEvent) {
    // Alt+1..7 switch pages
    if (e.altKey && !e.ctrlKey && /^[1-7]$/.test(e.key)) {
      e.preventDefault();
      go((["dashboard", "log", "torque", "engineering", "connection", "console", "preferences"] as const)[Number(e.key) - 1]);
      return;
    }
    if (e.key === "Escape" && app.page !== "dashboard" && !dialogOpen()) {
      e.preventDefault();
      app.page = "dashboard";
      return;
    }
    globalKey(e);
  }
  const roleLabel = (r: Role) => (r === "operator" ? "Operator" : "Engineer");
</script>

<svelte:window onkeydown={keys} />

<div class="shell">
  <Header />
  <main>
    {#key app.page}
      <div class="view" in:fly={{ y: 10, duration: ms(260), easing: cubicOut }}>
        <Current />
      </div>
    {/key}
  </main>
  <Tabs />
</div>

<Toasts />

{#if app.signIn}
  <Dialog title="Sign in" icon="Lock" onclose={cancelSignIn} width="25rem">
    <form class="stack" onsubmit={submitSignIn}>
      {#if app.signIn.required}
        <p class="caption">This page needs the {roleLabel(app.signIn.required)} account.</p>
      {/if}
      <Field label="Account" bind:value={signRole} choices={app.signIn.required === "engineer" ? ["Engineer"] : ["Operator", "Engineer"]} />
      <Field label="Password" type="password" bind:value={password} autocomplete="current-password" />
      <button type="submit" hidden aria-hidden="true"></button>
    </form>
    {#snippet actions()}
      <Button variant="ghost" onclick={cancelSignIn}>Cancel</Button>
      <Button variant="accent" icon="Unlock" onclick={() => submitSignIn()}>Sign in</Button>
    {/snippet}
  </Dialog>
{/if}

{#if app.confirm}
  <Dialog title={app.confirm.title} icon="Write" tone="warning" onclose={() => answer(false)} width="40rem">
    <pre class="frame">{app.confirm.text}</pre>
    {#snippet actions()}
      <Button variant="ghost" onclick={() => answer(false)}>Cancel</Button>
      <Button variant="accent" icon="Send" onclick={() => answer(true)}>Send</Button>
    {/snippet}
  </Dialog>
{/if}

{#if app.ask}
  <Dialog title={app.ask.title} icon={app.ask.icon} tone={app.ask.danger ? "danger" : "accent"} onclose={() => answerAsk(false)}>
    {#if app.ask.mono}<pre class="frame">{app.ask.text}</pre>{:else}<p class="caption">{app.ask.text}</p>{/if}
    {#snippet actions()}
      <Button variant="ghost" onclick={() => answerAsk(false)}>Cancel</Button>
      <Button variant={app.ask?.danger ? "danger" : "accent"} icon={app.ask?.icon ?? ""} onclick={() => answerAsk(true)}>{app.ask?.primary}</Button>
    {/snippet}
  </Dialog>
{/if}

<style>
  .shell {
    position: fixed;
    inset: var(--edge, 0px);
    display: flex;
    flex-direction: column;
    overflow: hidden;
    border-radius: calc(min(var(--edge, 0px), 1px) * 16);
  }
  main {
    position: relative;
    flex: 1;
    min-height: 0;
  }
  .view {
    position: absolute;
    inset: 0;
  }
  .frame {
    margin: 0;
    padding: 0.85rem 1rem;
    border-radius: var(--r-md);
    background: var(--inner);
    border: 1px solid var(--line-soft);
    font-family: var(--mono);
    font-size: 0.86rem;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    max-height: 50vh;
    overflow-y: auto;
  }
</style>

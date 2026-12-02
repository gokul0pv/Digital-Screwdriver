<script lang="ts">
  import { slide } from "svelte/transition";
  import Button from "../components/Button.svelte";
  import Field from "../components/Field.svelte";
  import Toggle from "../components/Toggle.svelte";
  import Segmented from "../components/Segmented.svelte";
  import Icon from "../components/Icon.svelte";
  import { app, linkStatus, linkText, text } from "../lib/store.svelte";
  import { send } from "../lib/bridge";
  import { ms } from "../lib/appearance";

  const SERIAL = "Serial (RS-232)";
  const LAN = "Ethernet (TCP)";
  const c = app.connection;
  let mode = $state(text(c.conn_mode) === LAN ? "lan" : "serial");
  let port = $state(text(c.conn_port));
  let baud = $state(text(c.conn_baud) || "115200");
  let hostName = $state(text(c.conn_host));
  let tcpPort = $state(text(c.conn_tcpport));
  let auto = $state(c.auto_connect !== false);

  const status = $derived(linkStatus());
  const STATUS_ICON: Record<string, string> = { online: "Link", error: "LinkError", searching: "LinkWaiting", off: "LinkOff" };

  $effect(() => {
    send({ action: "list_ports" });
  });

  function connect() {
    const values = {
      conn_mode: mode === "lan" ? LAN : SERIAL,
      conn_port: port.trim(),
      conn_baud: baud.trim(),
      conn_host: hostName.trim(),
      conn_tcpport: tcpPort.trim(),
      auto_connect: auto,
    };
    app.connection = { ...app.connection, ...values };
    send({ action: "connect", values });
  }
</script>

<div class="page">
  <div class="wrap">
    <div class="page-head">
      <div>
        <h1 class="page-title">Connection</h1>
        <p class="page-sub">How this station talks to the KL-TCG controller. Only the saved default link is tried.</p>
      </div>
    </div>

    <section class="card status {status}">
      <span class="s-badge"><Icon name={STATUS_ICON[status] ?? "LinkOff"} size="1.5rem" /></span>
      <div class="s-text">
        <span class="caption">Status</span>
        <strong>{linkText()}</strong>
      </div>
      {#if status === "searching"}<span class="spinner" aria-hidden="true"></span>{/if}
    </section>

    <section class="card stack">
      <div class="row between">
        <h2 class="section-title">Default connection</h2>
        <Segmented label="Connection type" bind:value={mode} options={[
          { value: "serial", label: "RS-232", icon: "Connection" },
          { value: "lan", label: "LAN", icon: "Link" },
        ]} />
      </div>

      {#if mode === "serial"}
        <div class="grid-fields" transition:slide={{ duration: ms(220) }}>
          <Field label="COM port" bind:value={port} list="kltcg-ports" placeholder="Automatic" hint="Leave empty to find the controller on any port." />
          <Field label="Baud rate" bind:value={baud} list="kltcg-bauds" />
          <datalist id="kltcg-bauds">
            {#each ["9600", "19200", "38400", "57600", "115200"] as b (b)}<option value={b}></option>{/each}
          </datalist>
          <datalist id="kltcg-ports">
            {#each app.ports as p (p)}<option value={p}></option>{/each}
          </datalist>
        </div>
        {#if app.ports.length}
          <div class="ports" transition:slide={{ duration: ms(200) }}>
            <span class="caption">Found:</span>
            {#each app.ports as p (p)}
              <button type="button" class="port" class:on={port === p} onclick={() => (port = p)}>{p}</button>
            {/each}
            <button type="button" class="port" class:on={!port} onclick={() => (port = "")}>Automatic</button>
            <Button variant="quiet" size="sm" icon="Refresh" title="Look for ports again" onclick={() => send({ action: "list_ports" })} />
          </div>
        {/if}
      {:else}
        <div class="stack" transition:slide={{ duration: ms(220) }}>
          <div class="grid-fields">
            <Field label="Controller address" bind:value={hostName} placeholder="192.168.1.50" />
            <Field label="TCP port" bind:value={tcpPort} placeholder="4001" />
          </div>
          <p class="caption">Use the TCP endpoint that carries the KL-TCG protocol. For a serial-to-LAN bridge, enter the bridge's address and port. The controller's own Output Select setting is never changed here.</p>
        </div>
      {/if}

      <Toggle label="Connect at start and reconnect if the link drops" bind:checked={auto} />

      <div class="row">
        <Button variant="accent" icon="Connection" onclick={connect}>Save and connect</Button>
        <Button icon="LinkOff" disabled={status === "off"} onclick={() => send({ action: "disconnect" })}>Disconnect</Button>
      </div>
    </section>
  </div>
</div>

<style>
  .wrap {
    max-width: 56rem;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: var(--gap);
  }
  .wrap .page-head {
    margin-bottom: 0;
  }
  .status {
    display: flex;
    align-items: center;
    gap: 0.9rem;
    --tone: var(--subtle);
    --tint: var(--inner);
    background: var(--tint);
    border-color: color-mix(in srgb, var(--tone) 35%, var(--line));
    transition: background-color var(--t-slow) var(--ease), border-color var(--t-slow) var(--ease);
  }
  .status.online { --tone: var(--green); --tint: var(--green-tint); }
  .status.error { --tone: var(--red); --tint: var(--red-tint); }
  .status.searching { --tone: var(--blue); --tint: var(--blue-tint); }
  .s-badge {
    display: grid;
    place-items: center;
    flex: none;
    width: 3rem;
    height: 3rem;
    border-radius: var(--r-lg);
    background: var(--tone);
    color: var(--surface);
    transition: background-color var(--t-slow);
  }
  .s-text {
    flex: 1;
    min-width: 0;
  }
  .s-text strong {
    display: block;
    font-size: 1.12rem;
    overflow-wrap: anywhere;
  }
  .spinner {
    width: 1.6rem;
    height: 1.6rem;
    border-radius: 50%;
    border: 3px solid color-mix(in srgb, var(--tone) 25%, transparent);
    border-top-color: var(--tone);
    animation: spin 0.9s linear infinite;
  }
  @keyframes spin {
    to { transform: rotate(360deg); }
  }
  .between {
    justify-content: space-between;
  }
  .ports {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
  }
  .port {
    padding: 0.3rem 0.8rem;
    border-radius: var(--r-pill);
    border: 1px solid var(--line);
    background: var(--inner);
    font-weight: 560;
    transition: background-color var(--t-fast), border-color var(--t-fast), transform var(--t-fast) var(--ease);
  }
  .port:hover {
    transform: translateY(-1px);
    border-color: var(--accent);
  }
  .port.on {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
</style>

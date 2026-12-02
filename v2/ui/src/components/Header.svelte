<script lang="ts">
  import Icon from "./Icon.svelte";
  import logo from "../lib/logo.svg?raw";
  import { app, go, linkStatus, linkText, role, st } from "../lib/store.svelte";
  import { send } from "../lib/bridge";
  import { applyAppearance } from "../lib/appearance";

  let clock = $state("");
  $effect(() => {
    const tick = () => (clock = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  });

  const status = $derived(linkStatus());
  const who = $derived(role());
  const jobseq = $derived(st("jobseq").split(" / "));
  const ORDER = ["system", "light", "dark"];
  // the click shows at once; the service confirms it a moment later
  let picked = $state<string | null>(null);
  const saved = $derived(st("theme", String(app.preferences.theme ?? "system")));
  const theme = $derived(picked ?? saved);
  $effect(() => {
    if (picked !== null && saved === picked) picked = null;
  });

  function cycleTheme() {
    const next = ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length];
    picked = next;
    applyAppearance({ theme: next });
    send({ action: "appearance", theme: next });
  }

  function signInOut() {
    if (who) send({ action: "sign_out" });
    else app.signIn = { required: "" };
  }
  const LABEL: Record<string, string> = { online: "ONLINE", searching: "CONNECTING", error: "NO LINK", off: "OFFLINE" };
</script>

<header class="head">
  <button class="brand" type="button" onclick={() => go("dashboard")} aria-label="Live">
    <span class="logo">{@html logo}</span>
    <b>KL-TCG STUDIO</b>
  </button>
  <span class="k sep">JOB {jobseq[0] || "—"} · SEQ {jobseq[1] || "—"} · PRG {st("program", "—")}</span>
  <span class="k hide-s">DEVICE {st("device_id", "—")}</span>
  <span class="sp"></span>
  <button class="led {status}" type="button" onclick={() => go("connection")} title={linkText()}>
    <i></i><span class="led-text">{app.fatal ? "SERVICE OFFLINE" : LABEL[status] ?? status.toUpperCase()}</span>
    <span class="led-where hide-s">{linkText().replace(/^Connected · /, "")}</span>
  </button>
  <button class="k btn" type="button" onclick={cycleTheme} title="Theme: {theme}">
    <Icon name={theme === "dark" ? "DarkTheme" : theme === "light" ? "LightTheme" : "SystemTheme"} size="1rem" />
  </button>
  <button class="k btn user" class:on={!!who} type="button" onclick={signInOut}>
    <Icon name={who ? "Unlock" : "Lock"} size="0.95rem" />
    <span class="hide-s">{who ? `${who.toUpperCase()} · SIGN OUT` : "SIGN IN"}</span>
  </button>
  <span class="k clock num hide-xs">{clock}</span>
</header>

<style>
  .head {
    position: relative;
    z-index: 30;
    display: flex;
    align-items: center;
    gap: 0.9rem;
    height: 3.2rem;
    padding: 0 clamp(0.6rem, 1.4vw, 1.2rem);
    background: var(--surface);
    border-bottom: 1px solid var(--line);
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    border: 0;
    background: transparent;
    padding: 0;
    letter-spacing: 0.05em;
    font-size: 0.95rem;
  }
  .logo :global(svg) {
    display: block;
    width: 1.8rem;
    height: 1.8rem;
  }
  .k {
    color: var(--faint);
    font-size: 0.8rem;
    font-weight: 600;
    letter-spacing: 0.06em;
    white-space: nowrap;
  }
  .sep {
    padding-left: 0.9rem;
    border-left: 1px solid var(--line);
  }
  .sp {
    flex: 1;
  }
  .btn {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    min-height: 2rem;
    padding: 0.25rem 0.65rem;
    border-radius: var(--r-sm);
    border: 1px solid var(--line);
    background: var(--inner);
    transition: border-color var(--t-fast), color var(--t-fast);
  }
  .btn:hover {
    color: var(--ink);
    border-color: var(--accent);
  }
  .user.on {
    color: var(--blue);
    border-color: color-mix(in srgb, var(--blue) 40%, var(--line));
  }
  .led {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    min-height: 2rem;
    padding: 0.25rem 0.7rem;
    border-radius: var(--r-sm);
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    border: 1px solid var(--line);
    background: var(--inner);
    color: var(--subtle);
    --tone: var(--faint);
    max-width: 26rem;
    overflow: hidden;
  }
  .led.online { --tone: var(--green); color: var(--green); background: var(--green-tint); border-color: color-mix(in srgb, var(--green) 35%, transparent); }
  .led.error { --tone: var(--red); color: var(--red); background: var(--red-tint); border-color: color-mix(in srgb, var(--red) 35%, transparent); }
  .led.searching { --tone: var(--blue); color: var(--blue); background: var(--blue-tint); }
  .led i {
    flex: none;
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    background: var(--tone);
    box-shadow: 0 0 0 0 var(--tone);
  }
  .led.online i { animation: beat 2s ease-out infinite; }
  .led.searching i { animation: beat 0.9s ease-out infinite; }
  @keyframes beat {
    0% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--tone) 70%, transparent); }
    100% { box-shadow: 0 0 0 0.45rem transparent; }
  }
  .led-where {
    font-weight: 500;
    letter-spacing: 0;
    opacity: 0.85;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .clock {
    min-width: 4.6rem;
    text-align: right;
    color: var(--subtle);
  }
  @media (max-width: 980px) {
    .hide-s { display: none; }
  }
  @media (max-width: 620px) {
    .sep, .hide-xs { display: none; }
  }
</style>

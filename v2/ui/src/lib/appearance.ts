// Theme, motion, display scale and the screen-edge margin, applied to <html>.

import { app, text } from "./store.svelte";
import { hostNotify } from "./bridge";

const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
const systemCalm = window.matchMedia("(prefers-reduced-motion: reduce)");
let current: Record<string, unknown> = {};

function bool(v: unknown, fallback: boolean): boolean {
  if (v === undefined || v === null || v === "") return fallback;
  if (typeof v === "boolean") return v;
  return !["false", "0", "off", "no"].includes(String(v).toLowerCase());
}

export function applyAppearance(prefs: Record<string, unknown>) {
  current = { ...current, ...prefs };
  const root = document.documentElement;

  const theme = text(current.theme) || "system";
  const dark = theme === "dark" || (theme !== "light" && systemDark.matches);
  root.dataset.theme = dark ? "dark" : "light";
  if (app.dark !== dark || !root.dataset.notified) {
    root.dataset.notified = "1";
    hostNotify({ host: "theme", theme, dark });
  }
  app.dark = dark;

  const motion = bool(current.ui_motion, true) && !systemCalm.matches;
  root.dataset.motion = motion ? "on" : "off";
  app.motion = motion;

  const scale = Number(text(current.ui_scale));
  root.style.setProperty("--scale", Number.isFinite(scale) && scale >= 50 && scale <= 250 ? String(scale / 100) : "1");

  // an overscanned TV-style panel crops its edges; this pads the whole window inward
  const margin = Number(text(current.ui_margin));
  root.style.setProperty("--edge", `${Number.isFinite(margin) ? Math.max(0, Math.min(80, margin)) : 0}px`);
}

systemDark.addEventListener("change", () => applyAppearance({}));
systemCalm.addEventListener("change", () => applyAppearance({}));

/** Svelte transition durations follow the motion setting. */
export function ms(duration: number): number {
  return app.motion ? duration : 0;
}

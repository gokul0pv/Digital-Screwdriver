import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { viteSingleFile } from "vite-plugin-singlefile";

// One self-contained index.html: the Rust exe embeds it, so the app ships as a single file.
export default defineConfig({
  plugins: [svelte(), viteSingleFile()],
  build: { target: "es2022", cssCodeSplit: false, assetsInlineLimit: 100_000_000, reportCompressedSize: false },
});

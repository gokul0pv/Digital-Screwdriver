<script lang="ts">
  import { icons } from "../lib/icons";

  let { name, size = "1.15em", label = "" }: { name: string; size?: string; label?: string } = $props();
</script>

<svg
  class="icon"
  viewBox="0 0 24 24"
  width={size}
  height={size}
  fill="none"
  stroke="currentColor"
  stroke-width="2"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden={label ? undefined : "true"}
  role={label ? "img" : undefined}
  aria-label={label || undefined}
>{@html icons[name] ?? ""}</svg>

<style>
  .icon {
    flex: none;
    display: block;
  }
</style>

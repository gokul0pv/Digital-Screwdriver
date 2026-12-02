<script lang="ts">
  // A whole number that rolls to its new value.
  import { Tween } from "svelte/motion";
  import { cubicOut } from "svelte/easing";
  import { app } from "../lib/store.svelte";

  let { value }: { value: number } = $props();
  const shown = new Tween(0, { duration: 450, easing: cubicOut });

  $effect(() => {
    const target = Number.isFinite(value) ? value : 0;
    shown.set(target, { duration: app.motion ? 450 : 0 });
  });
</script>

<span class="num">{Math.round(shown.current)}</span>

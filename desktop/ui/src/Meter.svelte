<script lang="ts">
  let { label, peak }: { label: string; peak?: number } = $props();
  let db = $derived(Math.max(-60, Math.min(0, 20 * Math.log10(peak || 0))));
  let text = $derived(db <= -60 ? 'Below −60 dBFS' : db.toFixed(1) + ' dBFS');
</script>

<div class="meter">
  <span>{label}</span>
  <div role="meter" aria-label={label + ' peak'} aria-valuemin="-60" aria-valuemax="0"
    aria-valuenow={db} aria-valuetext={text} title={text}>
    <i style:transform={`scaleX(${1 + db / 60})`}></i>
  </div>
</div>

<style>
  .meter { display: grid; grid-template-columns: 52px 1fr; align-items: center; font-size: 12px; color: var(--secondary); }
  [role="meter"] { height: 7px; background: #30313620; mask-image: repeating-linear-gradient(90deg, #000 0 4px, transparent 4px 6px); }
  i { display: block; height: 100%; background: linear-gradient(90deg, #ffae6d, var(--accent)); transform-origin: 0; transition: transform 60ms linear; }
</style>

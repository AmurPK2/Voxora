<script lang="ts">
  let { label, ariaLabel, value, max = 1, disabled = false, change }: {
    label: string; ariaLabel?: string; value: number; max?: number; disabled?: boolean; change(value: number): boolean | Promise<void>
  } = $props();
  let percent = $derived(Math.round(value * 100));
</script>

<label class="level">
  <span>{label}</span>
  <input type="range" min="0" max={Math.round(max * 100)} value={percent} {disabled}
    style:--fill={percent / max + '%'} aria-label={ariaLabel} aria-valuetext={percent + '%'}
    oninput={event => {
      if (change(event.currentTarget.valueAsNumber / 100) === false) event.currentTarget.valueAsNumber = percent;
    }} />
  <output>{percent}%</output>
</label>

<style>
  .level {
    display: grid; align-items: center; grid-template-columns: auto minmax(42px, 1fr) 3.5em;
    gap: 12px; font-size: 13px; font-weight: 500;
  }
  output { text-align: right; font-variant-numeric: tabular-nums; font-weight: 650; color: var(--burnt); }
  input {
    appearance: none; margin: 0; width: 100%; height: 26px; cursor: pointer;
    background: linear-gradient(to right, #ffac72, var(--accent) var(--fill), #30313624 var(--fill)) center / 100% 5px no-repeat;
    border-radius: 12px;
  }
  input::-webkit-slider-thumb {
    appearance: none; height: 16px; width: 16px; border-radius: 50%; background: white;
    box-shadow: 0 1px 5px #4933253b, 0 0 0 1px #49332526;
  }
  .level:has(:disabled) { opacity: .55; }
  input:disabled { cursor: default; }
</style>

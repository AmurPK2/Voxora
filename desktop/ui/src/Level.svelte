<script lang="ts">
  let { label, ariaLabel, value, min = 0, max = 1, hz = false, disabled = false, change }: {
    label: string; ariaLabel?: string; value: number; min?: number; max?: number; hz?: boolean;
    disabled?: boolean; change(value: number): boolean | Promise<void>
  } = $props();
  let scale = $derived(hz ? 1 : 100);
  // Changing the voice's input pitch prepares a new model. Drag locally,
  // then submit the final frequency once when the native range commits.
  let draftHz = $state<number | null>(null);
  let position = $derived(draftHz ?? Math.round(value * scale));
  let display = $derived(position + (hz ? ' Hz' : '%'));
</script>

<label class={['level', { hz }]}>
  <span>{label}</span>
  <input type="range" min={Math.round(min * scale)} max={Math.round(max * scale)} value={position} {disabled}
    style:--fill={(position / scale - min) / (max - min) * 100 + '%'} aria-label={ariaLabel ?? label} aria-valuetext={display}
    oninput={event => {
      if (hz) draftHz = event.currentTarget.valueAsNumber;
      else if (change(event.currentTarget.valueAsNumber / scale) === false) event.currentTarget.valueAsNumber = position;
    }}
    onchange={event => {
      if (hz) {
        const next = event.currentTarget.valueAsNumber;
        draftHz = null;
        if (next !== value) void change(next);
      }
    }} />
  <output>{display}</output>
</label>

<style>
  .level {
    display: grid; align-items: center; grid-template-columns: auto minmax(42px, 1fr) 3.5em;
    gap: 12px; font-size: 13px; font-weight: 500;
  }
  output { text-align: right; font-variant-numeric: tabular-nums; font-weight: 650; color: var(--burnt); }
  .hz { grid-template-columns: auto minmax(44px, 1fr) 3.9em; gap: 9px; }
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

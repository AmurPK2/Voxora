<script lang="ts">
  import RefreshCw from '@lucide/svelte/icons/refresh-cw';
  import Headphones from '@lucide/svelte/icons/headphones';
  import Mic from '@lucide/svelte/icons/mic';
  import Send from '@lucide/svelte/icons/send';
  import ChevronDown from '@lucide/svelte/icons/chevron-down';
  import AudioLines from '@lucide/svelte/icons/audio-lines';
  import type { Session } from './session.svelte';
  import type { Route } from './api';
  import Level from './Level.svelte';
  import { expectedInput, isVirtual } from './routing';

  let { session }: { session: Session } = $props();
  let locked = $derived(!!session.busy || session.disconnected);
  let frozen = $derived(locked || session.running || session.refreshing);
  let send = $derived(session.devices.find(d => !d.input && d.id === session.route.send));
  let pair = $derived(send && expectedInput(send.name));
  let inputs = $derived(session.devices.filter(d => d.input));
  let outputs = $derived(session.devices.filter(d => !d.input));
  let suggested = $derived(outputs.find(d => expectedInput(d.name)));
</script>

{#snippet device(field: Exclude<keyof Route, 'stable'>, label: string, empty: string)}
  {const devices = $derived(field === 'input' ? inputs : outputs)}
  {const current = $derived(session.route[field])}
  {const selected = $derived(devices.find(d => d.id === current))}
  <div class="device">
    <select value={current ?? ''} aria-label={label} disabled={frozen}
      title={selected?.name || empty}
      onchange={e => session.route[field] = e.currentTarget.value || null}>
      <option value="">{empty}</option>
      {#if current && !selected}<option value={current} disabled>Device unavailable</option>{/if}
      {#each devices as d}
        {const blocked = $derived(field !== 'send' && isVirtual(d.name))}
        <option value={d.id} disabled={blocked}>{d.name}{blocked ? ' · virtual' : ''}</option>
      {/each}
    </select>
    <ChevronDown size={17} />
  </div>
{/snippet}

<section class="routing glass" aria-label="Audio routing">
  <div class="heading">
    <h2>Audio routing</h2>
    <button class="icon" title="Refresh devices" aria-label="Refresh devices" disabled={session.refreshing}
      onclick={() => session.refresh()}><RefreshCw size={17} /></button>
  </div>
  <div class="group">
    <h3>
      {#if session.route.input}<Mic size={17} />{:else}<AudioLines size={17} />{/if}
      Input
      <small>{session.route.input ? 'Microphone' : 'Mic off'}</small>
    </h3>
    {@render device('input', 'Input', 'Test signal')}
  </div>
  <div class="group">
    <h3><Send size={16} /> Send to
      {#if session.preview}<small>Off during preview</small>{/if}
    </h3>
    {@render device('send', 'Send to', 'Choose a virtual cable')}
    <p class="hint" title={pair || suggested?.name}>
      {#if pair}In Discord, select <strong>{pair}</strong>
      {:else if send}Check the paired input in your call app.
      {:else if suggested}Available · <strong>{suggested.name}</strong>
      {:else}For VB-CABLE, choose CABLE Input here.{/if}
    </p>
    <Level label="Send level" value={session.controls.gain} max={1.5} disabled={locked || session.preview}
      change={gain => session.change({ gain })} />
  </div>
  <div class="group">
    <h3><Headphones size={17} /> Headphones
      <small>{session.route.monitor ? session.running ? 'Monitor on' : 'Monitor ready' : 'Monitor off'}</small>
    </h3>
    {@render device('monitor', 'Headphones', 'Off · select headphones to preview')}
    <Level label="Monitor level" value={session.controls.monitorGain} max={.5}
      disabled={locked || !session.route.monitor} change={monitorGain => session.change({ monitorGain })} />
  </div>
  <div class="buffer">
    <strong>Send buffer</strong>
    <div class="switch">
      <button class={{ chosen: !session.route.stable }} aria-pressed={!session.route.stable} disabled={frozen}
        onclick={() => session.route.stable = false}>Fast</button>
      <button class={{ chosen: session.route.stable }} aria-pressed={session.route.stable} disabled={frozen}
        onclick={() => session.route.stable = true}>Stable</button>
    </div>
  </div>
</section>

<style>
  .routing {
    display: flex; flex-direction: column; justify-content: space-between; gap: 10px;
    max-height: 700px; min-height: 0; overflow-y: auto; overflow-x: hidden;
    padding: clamp(16px, 2.2vw, 30px); padding-top: 16px;
  }
  .heading, h3, .buffer { display: flex; align-items: center; }
  .heading { justify-content: space-between; }
  .heading button { margin-right: -7px; }
  .group { display: grid; gap: 8px; }
  h3 { gap: 8px; margin: 0; font-size: 14px; font-weight: 620; }
  h3 :global(svg) { color: var(--burnt); }
  h3 small { margin-left: auto; color: var(--secondary); font-size: 12px; font-weight: 450; }
  .device { position: relative; min-width: 0; }
  .device :global(svg) { position: absolute; right: 12px; top: calc(50% - 8px); pointer-events: none; }
  select {
    appearance: none; width: 100%; height: clamp(36px, 5.5vh, 46px); padding: 0 36px 0 13px;
    border-radius: 13px; border: 1px solid #32324324; background: #ffffffa8; text-overflow: ellipsis;
    font-size: 14px; transition: 160ms; cursor: pointer;
  }
  select:hover:enabled { background: #ffffffe8; border-color: #32324352; }
  select:disabled { opacity: 1; cursor: default; color: var(--secondary); }
  .hint { font-size: 12px; color: var(--secondary); overflow-wrap: anywhere; }
  .hint strong { color: var(--burnt); }
  .buffer { gap: 14px; justify-content: space-between; font-size: 13px; }
  .switch { display: flex; gap: 1px; padding: 3px; background: #2324360d; border-radius: 30px; }
  .switch button { border-radius: 22px; padding: 6px 16px; font-size: 13px; font-weight: 500; color: var(--secondary); }
  .switch .chosen { background: #fffd; color: var(--text); box-shadow: 0 2px 5px #22232a1a; }
  .switch button:disabled { opacity: .85; }
  @media (max-height: 680px) {
    .routing { padding-block: 8px 14px; gap: 7px; }
    .group { gap: 5px; }
  }
</style>

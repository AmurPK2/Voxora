<script lang="ts">
  import { onMount } from 'svelte';
  import Play from '@lucide/svelte/icons/play';
  import Square from '@lucide/svelte/icons/square';
  import Headphones from '@lucide/svelte/icons/headphones';
  import Send from '@lucide/svelte/icons/send';
  import FolderOpen from '@lucide/svelte/icons/folder-open';
  import RotateCcw from '@lucide/svelte/icons/rotate-ccw';
  import type { Engine } from './api';
  import type { Session } from './session.svelte';
  import Level from './Level.svelte';

  let { session, engine, levels = $bindable() }: {
    session: Session; engine: Engine; levels: number[]
  } = $props();
  let board: HTMLDivElement;
  let pads = $derived(session.padNames);
  let confirmed = $state(false);
  let last = $state('');
  let error = $state('');
  let sequence = 0;
  let muted = $derived(session.controls.muted || session.snapshot?.controls.muted);
  let ready = $derived(session.running && !session.disconnected && !session.busy && !muted);
  let enabled = $derived(ready && !session.preparingPad && (session.preview || confirmed));
  $effect(() => {
    if (!ready || session.preview) confirmed = false;
  });

  onMount(() => {
    if (pads.length) return;
    engine.pads().then(names => {
      if (names.length !== 8) throw new Error('Expected eight soundboard pads.');
      session.padNames = names;
    }).catch(reason => error = String(reason));
  });

  async function prepare(index: number, reset: boolean) {
    if (session.preparingPad || session.busy) return;
    session.preparingPad = true;
    error = '';
    try {
      const name = reset ? await engine.resetPad(index) : await engine.importPad(index);
      if (name === null) return;
      session.padNames = pads.map((old, i) => i === index ? name : old);
      last = (reset ? 'Restored · ' : 'Loaded · ') + name;
    } catch (reason) {
      error = String(reason);
    } finally {
      session.preparingPad = false;
    }
  }

  // Native playback replaces any previous pad. No PCM or clip timing in the UI.
  async function trigger(index: number) {
    const name = pads[index];
    if (!enabled || !name || !board.closest('dialog')?.open) return;
    const token = ++sequence;
    error = '';
    try {
      await engine.playPad(index, levels[index] ?? .5);
      if (sequence === token) last = 'Last triggered · ' + name;
    } catch (reason) {
      if (sequence === token) error = String(reason);
    }
  }

  async function stop() {
    const token = ++sequence;
    error = '';
    try {
      await engine.stopPads();
      if (sequence === token) last = 'Soundboard stopped';
    } catch (reason) {
      if (sequence === token) error = String(reason);
    }
  }

  function shortcut(event: KeyboardEvent) {
    if (!enabled || event.repeat || event.isComposing || event.ctrlKey || event.altKey ||
        event.metaKey || event.shiftKey || !/^[1-8]$/.test(event.key) || document.hidden) return;
    if (!board.closest('dialog')?.open) return;
    event.preventDefault();
    void trigger(Number(event.key) - 1);
  }
</script>

<svelte:window onkeydown={shortcut} />
<div class="board" bind:this={board}>
  <div class="route" aria-live="polite">
    {#if !session.running || session.disconnected}
      Start Preview or Start send before playing clips.
    {:else if muted}
      Unmute send before playing clips.
    {:else if session.preview}
      <Headphones size={17} /> Private preview · Headphones only
    {:else}
      <Send size={16} />
      <span>{confirmed ? 'Clips go to your call output.' : 'Other callers may hear the clips you play.'}</span>
      {#if !confirmed}
        <button class="pill primary" disabled={!ready} onclick={() => confirmed = true}>Enable for this call</button>
      {/if}
    {/if}
  </div>
  <div class="pads">
    {#each pads as pad, index}
      <div class="pad glass">
        <button class="trigger" disabled={!enabled} aria-label={'Play ' + pad} aria-keyshortcuts={String(index + 1)}
          onclick={() => trigger(index)}>
          <span class="play"><Play size={13} fill="currentColor" /></span>
          <span class="name" title={pad}>{pad}</span>
          <kbd>{index + 1}</kbd>
        </button>
        <Level label="Volume" ariaLabel={pad + ' volume'} value={levels[index] ?? .5}
          change={level => { levels[index] = level; return true; }} />
        <div class="tools">
          <button disabled={session.preparingPad || !!session.busy} aria-label={'Choose audio for pad ' + (index + 1)}
            onclick={() => prepare(index, false)}><FolderOpen size={14} /> Choose</button>
          <button disabled={session.preparingPad || !!session.busy} aria-label={'Reset pad ' + (index + 1)}
            title="Restore built-in clip" onclick={() => prepare(index, true)}><RotateCcw size={14} /> Reset</button>
        </div>
      </div>
    {/each}
  </div>
  <div class="actions">
    <div>
      <p>Press 1–8 here. Only one clip plays at a time.</p>
      <p>WAV, MP3 or FLAC · Up to 24 MiB · First 20 seconds · In memory until exit</p>
      <span aria-live="polite">{session.preparingPad ? 'Preparing clip…' : last}</span>
    </div>
    <button class="pill glass" disabled={!session.running || !!session.busy} onclick={stop}>
      <Square size={14} fill="currentColor" /> Stop clip
    </button>
  </div>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
</div>

<style>
  .route, .actions, .trigger { display: flex; align-items: center; gap: 8px; }
  .route {
    font-size: 14px; min-height: 51px; padding: 8px 12px; border-radius: 18px; color: #6a2d13;
    background: linear-gradient(110deg, #ffead8, #ffdbc177);
  }
  .route .pill { margin-left: auto; padding: 8px 15px; }
  .pads { display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 12px; margin-block: 14px; }
  .pad { border-radius: 19px; padding: 8px 12px; box-shadow: 0 4px 8px #3031360c, inset 1px 1px 1px white; }
  .trigger {
    width: 100%; font-size: 14px; font-weight: 600; height: 46px; padding-inline: 2px;
    border-radius: 12px; text-align: left; justify-content: start;
  }
  .play {
    width: 29px; height: 29px; padding-left: 2px; flex: none; color: white; display: grid;
    place-items: center; border-radius: 50%; background: linear-gradient(145deg,#ffac72,#fc590c 75%);
    box-shadow: inset 0 1px 2px #fffc, 0 3px 6px #f8590d24; transition: 160ms;
  }
  .trigger:enabled:hover .play { transform: scale(1.15); }
  .trigger:enabled:active .play { transform: scale(.9); }
  kbd {
    margin-left: auto; padding: 1px 6px; background: #eaedf2; color: var(--secondary);
    border-radius: 6px; font: 12px 'Segoe UI', sans-serif;
  }
  .pad :global(.level) { font-size: 12px; gap: 6px; grid-template-columns: auto 1fr 30px; }
  .name { text-overflow: ellipsis; overflow: hidden; white-space: nowrap; }
  .tools { display: flex; justify-content: space-between; gap: 4px; }
  .tools button { min-height: 28px; font-size: 12px; gap: 4px; color: var(--secondary); }
  .tools button:enabled:hover { color: var(--burnt); }
  .actions { justify-content: space-between; font-size: 13px; }
  .actions div { min-width: 0; }
  .actions button { flex: none; }
  .actions p { margin: 0; }
  .actions span { color: var(--burnt); display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  @media (max-height: 650px) {
    .pads { gap: 9px; margin-block: 10px; }
    .pad { padding-block: 4px; }
    .trigger { height: 40px; }
    .actions { font-size: 12px; }
  }
</style>

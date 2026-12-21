<script lang="ts">
  import Headphones from '@lucide/svelte/icons/headphones';
  import Mic from '@lucide/svelte/icons/mic';
  import Play from '@lucide/svelte/icons/play';
  import Trash2 from '@lucide/svelte/icons/trash-2';
  import type { Session } from './session.svelte';

  let { session }: { session: Session } = $props();
  let phase = $derived(session.reviewState);
  let duration = $derived(Math.min(5000, Math.max(0, session.snapshot?.stats.reviewMs ?? 0)));
  let locked = $derived(!session.running || !!session.busy || session.reviewPending || session.monitorPending ||
    session.updating || session.disconnected);
  let muted = $derived(session.controls.muted || session.snapshot?.controls.muted);
  let ready = $derived(!locked && session.monitoring && !muted);
  let calibration = $derived(session.preview && session.ai && !!session.snapshot?.route.input);
  let measuredHz = $derived.by(() => {
    if (!calibration || phase !== 'ready') return null;
    const hz = Math.round(session.snapshot?.stats.reviewPitchHz ?? 0);
    return hz >= 75 && hz <= 300 ? hz : null;
  });
  let matched = $derived(measuredHz === Math.round(session.controls.inputHz ?? 125));
  let appliedHz = $state<number | null>(null);
  async function applyPitch() {
    if (!ready || !measuredHz || matched) return;
    const inputHz = measuredHz;
    await session.change({ inputHz });
    if (session.snapshot?.controls.inputHz === inputHz && session.preview) appliedHz = inputHz;
  }
  let instruction = $derived.by(() => {
    if (!session.running) return 'Select your microphone and headphones, turn on Hear myself, then press Preview. Return here to record.';
    if (!session.route.monitor) return 'Select headphones in Audio routing. You can do this while sending.';
    if (!session.monitoring) return 'Turn on Hear myself beside Headphones, then return here.';
    if (muted) return 'Unmute send to test your voice, or stop and use Preview for a private test.';
    if (calibration && session.switching) return 'Applying your natural pitch…';
    if (phase === 'recording') return session.route.input ? 'Speak naturally for five seconds.' : 'Recording the test signal.';
    if (phase === 'playing') return 'Your take replaces live monitoring until playback ends.';
    if (calibration) {
      if (phase === 'ready') {
        if (!measuredHz) return 'No reliable pitch detected. Clear this take and speak more continuously for five seconds.';
        return matched ? 'Your pitch setting already matches this take.' : 'Applying this pitch reloads the AI voice and clears your take.';
      }
      if (appliedHz) return 'Applied ' + appliedHz + ' Hz. Listen in Preview or record another take.';
      return 'Speak normally for five seconds. Voxora measures your natural pitch before converting your voice.';
    }
    if (phase === 'ready') return 'Play your take in headphones or clear it to record again.';
    return 'Record five seconds to check the selected effect. Soundboard clips are excluded.';
  });
</script>

<section>
  {#if session.running && !session.preview}
    <p class="warning">
      {muted ? 'Send is muted.' : session.route.input ? 'Your microphone stays live on the call.' : 'The test signal stays live on the send output.'}
      Only your headphones receive playback.
    </p>
  {/if}
  <div class="take">
    <div class="source">
      <Headphones size={18} />
      {session.route.input ? 'Microphone' : 'Test signal'} · {session.active?.name || 'Effect'}
    </div>
    <div class="line">
      <strong aria-live="polite">{phase === 'empty' ? 'No recording' : phase === 'recording' ? 'Recording' : phase === 'playing' ? 'Playing' : 'Take ready'}</strong>
      <span>{(duration / 1000).toFixed(1)} / 5.0 s</span>
    </div>
    <progress max="5000" value={duration} aria-label="Take duration"></progress>
    {#if measuredHz}
      <div class="pitch">
        <span>Natural pitch <b>{measuredHz} Hz</b></span>
        {#if matched}
          <strong>Matched</strong>
        {:else}
          <button class="pill primary" disabled={!ready} onclick={applyPitch}>Use {measuredHz} Hz</button>
        {/if}
      </div>
    {/if}
    <p aria-live="polite">{instruction}</p>
  </div>
  <div class="buttons">
    <button class="pill primary" disabled={!ready || phase !== 'empty'} onclick={() => { appliedHz = null; void session.review('record'); }}>
      <Mic size={16} /> Record 5 s
    </button>
    <button class="pill glass" disabled={!ready || phase !== 'ready'} onclick={() => session.review('play')}>
      <Play size={15} /> Play back
    </button>
    <button class="pill glass" disabled={locked || phase === 'empty'} onclick={() => session.review('clear')}>
      <Trash2 size={15} /> Clear
    </button>
  </div>
  {#if session.failure || session.snapshot?.stats.error}
    <p role="alert" class="error">{session.failure || session.snapshot?.stats.error}</p>
  {/if}
  <p class="note">Your take stays in memory. Stopping, muting or changing headphones clears it.</p>
</section>

<style>
  .take { padding: 18px; border-radius: 20px; background: linear-gradient(140deg, #fff, #ffe9d6); border: 1px solid white; }
  .source, .line, .buttons { display: flex; align-items: center; gap: 10px; }
  .source { color: var(--burnt); font-weight: 550; font-size: 14px; }
  .line { justify-content: space-between; margin: 18px 0 10px; }
  .line strong { font-size: 21px; letter-spacing: -.025em; }
  .line span { font-variant-numeric: tabular-nums; font-size: 14px; }
  .pitch { display: flex; align-items: center; justify-content: space-between; margin-top: 14px; font-size: 14px; }
  .pitch b { margin-left: 6px; color: var(--burnt); font-size: 17px; }
  .pitch .pill { padding: 8px 15px; }
  progress { display: block; width: 100%; height: 7px; border-radius: 12px; overflow: hidden; border: none; accent-color: var(--accent); }
  progress::-webkit-progress-bar { background: #30313618; }
  progress::-webkit-progress-value { background: linear-gradient(90deg, #ffac72, var(--accent)); }
  .take p, .note { font-size: 14px; color: var(--secondary); margin-bottom: 0; }
  .warning { border-left: 3px solid var(--accent); padding-left: 12px; margin-top: 0; }
  .buttons { margin-block: 18px; flex-wrap: wrap; }
  .note { font-size: 13px; }
</style>

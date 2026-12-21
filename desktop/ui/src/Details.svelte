<script lang="ts">
  import type { Session } from './session.svelte';
  import { expectedInput } from './routing';

  let { session }: { session: Session } = $props();
  let stats = $derived(session.snapshot?.stats);
  let backends = $derived([...new Set(session.devices.map(d => d.backend))].join(', '));
  let output = $derived(session.devices.find(d => !d.input && d.id === session.route.send));
  let callInput = $derived(output && expectedInput(output.name));
</script>

<div class="facts">
  <div>
    <span>Processing</span>
    <strong>48 kHz · Mono</strong>
  </div>
  <div>
    <span>Audio backend</span>
    <strong>{backends || 'No devices found'}</strong>
  </div>
  <div title={session.ai ? 'Measured with a synthetic signal at 5 ms resolution, excluding queues and devices.' : undefined}>
    <span>{session.ai ? 'AI delay estimate' : 'Effect delay'}</span>
    <strong>{session.active ? (session.ai ? '~' : '') + session.active.latencySamples / 48 + ' ms' : '—'}</strong>
  </div>
</div>
<p>{session.ai ? 'AI delay covers voice conversion only. Total call delay is unmeasured.' : 'Effect delay is nominal.'} Queued audio adds delay before devices, routing and the call itself.</p>
{#if session.speaker}
  <p>{session.speaker.group} · {session.speaker.bank} · Speaker {session.speaker.speaker} · {session.speaker.targetHz} Hz target</p>
{/if}
{#if stats}
  {#if stats.underruns > 0}
    <p class="alert" role="status">Audio ran out during {session.running ? 'this' : 'the last'} session.
      {#if !session.preview && !session.route.stable}For send gaps, stop audio and try Stable.
      {:else}Close heavy apps and test with wired headphones.{/if}
    </p>
  {/if}
  <h3>{session.running ? 'Live session' : stats.frames ? 'Last session' : 'No active session'}</h3>
  {#if session.running}
    <table>
      <thead><tr><th>Output</th><th>Queue delay</th><th>Clock correction</th></tr></thead>
      <tbody>
        {#if session.snapshot?.route.send}
          <tr><td>Send</td><td>{stats.sendQueueMs.toFixed(1)} ms</td><td>{stats.sendDriftPpm.toFixed(0)} ppm</td></tr>
        {/if}
        {#if session.snapshot?.route.monitor}
          <tr><td>Monitor</td><td>{stats.monitorQueueMs.toFixed(1)} ms</td><td>{stats.monitorDriftPpm.toFixed(0)} ppm</td></tr>
        {/if}
      </tbody>
    </table>
  {/if}
  <div class="facts">
    <div><span>Frames</span><strong>{stats.frames.toLocaleString()}</strong></div>
    <div><span>Underruns</span><strong>{stats.underruns}</strong></div>
    <div><span>Overruns</span><strong>{stats.overruns}</strong></div>
    <div><span>Slowest callback</span><strong>{stats.callbackMaxUs} μs</strong></div>
    <div><span>Missed deadlines</span><strong>{stats.deadlineMisses}</strong></div>
    {#if session.ai || stats.aiMaxUs || stats.aiMisses}
      <div><span>Slowest AI block</span><strong>{stats.aiMaxUs == null ? '—' : (stats.aiMaxUs / 1000).toFixed(2) + ' ms'}</strong></div>
      <div><span>AI misses</span><strong>{stats.aiMisses ?? '—'}</strong></div>
    {/if}
  </div>
  {#if stats.error}<p role="alert">{stats.error}</p>{/if}
{/if}
<h3>Check the sound path</h3>
<p><b>Hollow or doubled voice?</b> Use headphones. Turn off headset sidetone and Windows “Listen to this device” when using Hear myself. Feed the virtual mic from Voxora alone.</p>
<p><b>Wrong voice in Discord?</b> In Voice &amp; Video, choose {callInput || 'the paired virtual microphone'} as the input. Keep the physical mic as Voxora’s input.</p>
<p><b>Stutter across effects?</b> Compare Preview with the test signal and your mic. For gaps on send, stop audio and try Stable. It buffers more audio and adds delay. Use Fast if playback stays smooth.</p>
<h3>Device formats</h3>
{#each session.devices as device}
  <details>
    <summary>{device.name} · {device.input ? 'Input' : 'Output'}</summary>
    <ul>
      {#each device.formats as format}
        <li>{format}</li>
      {:else}
        <li>No formats reported</li>
      {/each}
    </ul>
  </details>
{:else}
  <p>Connect a device and refresh the list under Audio routing.</p>
{/each}

<style>
  h3 { font-size: 15px; margin: 18px 0 10px; }
  .facts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
  .facts span, .facts strong { display: block; }
  .facts span { color: var(--secondary); font-size: 13px; }
  .facts strong { font-weight: 600; font-variant-numeric: tabular-nums; }
  p { font-size: 13px; color: var(--secondary); }
  .alert { color: var(--burnt); padding: 10px 12px; border-radius: 12px; background: #ffead7; }
  table { font-size: 14px; text-align: right; font-variant-numeric: tabular-nums; width: 100%; margin-bottom: 14px; table-layout: fixed; }
  th { font-weight: 500; color: var(--secondary); }
  td:first-child, th:first-child { text-align: left; }
  summary { cursor: pointer; font-weight: 550; font-size: 14px; padding-block: 7px; }
  ul { color: var(--secondary); font-size: 13px; }
  li { margin-block: 4px; }
</style>

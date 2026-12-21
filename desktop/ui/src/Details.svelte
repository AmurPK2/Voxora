<script lang="ts">
  import type { Session } from './session.svelte';

  let { session }: { session: Session } = $props();
  let stats = $derived(session.snapshot?.stats);
  let backends = $derived([...new Set(session.devices.map(d => d.backend))].join(', '));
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
  <div>
    <span>{session.active?.name || 'Effect'} delay</span>
    <strong>{session.active ? session.active.latencySamples / 48 + ' ms' : '—'}</strong>
  </div>
</div>
<p>Effect delay is nominal. Device buffers, routing and call latency are separate.</p>
{#if stats}
  <h3>{session.running ? 'Live session' : stats.frames ? 'Last session' : 'No active session'}</h3>
  {#if session.running}
    <table>
      <thead><tr><th>Output</th><th>Queued</th><th>Clock correction</th></tr></thead>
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
  </div>
  {#if stats.error}<p role="alert">{stats.error}</p>{/if}
{/if}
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
  table { font-size: 14px; text-align: right; font-variant-numeric: tabular-nums; width: 100%; margin-bottom: 14px; table-layout: fixed; }
  th { font-weight: 500; color: var(--secondary); }
  td:first-child, th:first-child { text-align: left; }
  summary { cursor: pointer; font-weight: 550; font-size: 14px; padding-block: 7px; }
  ul { color: var(--secondary); font-size: 13px; }
  li { margin-block: 4px; }
</style>

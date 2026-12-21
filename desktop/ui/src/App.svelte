<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import Activity from '@lucide/svelte/icons/activity';
  import CircleHelp from '@lucide/svelte/icons/circle-help';
  import Headphones from '@lucide/svelte/icons/headphones';
  import Play from '@lucide/svelte/icons/play';
  import Square from '@lucide/svelte/icons/square';
  import MicOff from '@lucide/svelte/icons/mic-off';
  import Mic from '@lucide/svelte/icons/mic';
  import X from '@lucide/svelte/icons/x';
  import Grid2X2 from '@lucide/svelte/icons/grid-2x2';
  import FileInput from '@lucide/svelte/icons/file-input';
  import type { Engine } from './api';
  import { Session } from './session.svelte';
  import { expectedInput, routeProblem } from './routing';
  import logo from '../../../assets/Voxora.svg';
  import Library from './Library.svelte';
  import Meter from './Meter.svelte';
  import Silk from './Silk.svelte';
  import Routing from './Routing.svelte';
  import Details from './Details.svelte';
  import Soundboard from './Soundboard.svelte';

  let { engine }: { engine: Engine } = $props();
  const session = new Session(untrack(() => engine));
  let stats = $derived(session.snapshot?.stats);
  let muted = $derived(!!session.snapshot?.controls.muted);
  let problem = $derived(routeProblem(session.devices, session.route));
  let previewProblem = $derived(routeProblem(session.devices, { ...session.route, send: null }));
  let unavailable = $derived(!session.snapshot || session.disconnected || !!session.busy || !session.active);
  let output = $derived(session.devices.find(d => d.id === session.route.send && !d.input)?.name ?? '');
  let destination = $derived(session.preview ? session.devices.find(d => d.id === session.route.monitor && !d.input)?.name : output);
  let status = $derived(session.disconnected ? 'Audio state unknown' : session.busy || (!session.snapshot ? 'Connecting' :
    session.running ? session.preview ? 'Private preview' : muted ? 'Send muted' : 'Sending' : 'Stopped'));
  let dialog: HTMLDialogElement;
  type Panel = 'Setup guide' | 'Diagnostics' | 'Check output' | 'Use bypass?' | 'Lower intensity?' | 'Soundboard';
  let panel = $state<Panel>('Setup guide');
  let levels = $state<number[]>(Array(8).fill(.5));
  let filePicker = $state<HTMLInputElement>();
  let importing = $state(false);
  let importMessage = $state('');
  let importError = $state('');
  let warning = $state('');
  let accept: (() => void) | undefined;
  let micLive = $derived(session.running && !session.preview && !!session.route.input);

  onMount(() => session.connect());

  async function loadSettings(file?: File) {
    if (!file || importing || session.running || unavailable) return;
    importing = true;
    importMessage = importError = '';
    try {
      importMessage = await session.importSettings(file);
    } catch (reason) {
      importError = String(reason);
    } finally {
      importing = false;
    }
  }

  function show(name: Panel, message = '', action?: () => void) {
    panel = name;
    warning = message;
    accept = action;
    dialog.showModal();
  }

  function select(id: string) {
    if (id === session.controls.effect) return;
    if (id === 'bypass' && micLive) {
      show('Use bypass?', 'Bypass sends your unmodified microphone to ' + output + '.',
        () => session.change({ effect: id }));
      return;
    }
    void session.change({ effect: id });
  }

  function adjust(intensity: number) {
    if (micLive && session.controls.intensity >= .2 && intensity < .2) {
      show('Lower intensity?', 'Below 20%, your voice may sound unmodified to the listener.',
        () => session.change({ intensity }));
      return false;
    }
    void session.change({ intensity });
    return true;
  }

  function start() {
    const warnings = [];
    if (!expectedInput(output)) warnings.push('Voxora cannot verify this virtual cable. A speaker may cause feedback.');
    if (session.route.input && (session.controls.effect === 'bypass' || session.controls.intensity < .2)) {
      warnings.push('This setting may expose your unmodified voice.');
    }
    if (warnings.length) show('Check output', warnings.join(' ') + ' Send to ' + output + '?', () => session.start(false));
    else void session.start(false);
  }

  function emergencyStop(event: KeyboardEvent) {
    if ((session.running || session.disconnected) && event.ctrlKey && event.shiftKey && event.code === 'KeyX') {
      event.preventDefault();
      if (dialog.open) dialog.close();
      void session.stop();
    }
  }
</script>

<svelte:window onkeydown={emergencyStop} />
<Silk />
<main>
  <header>
    <div class="brand"><img src={logo} alt="" />Voxora</div>
    <small>3.0 · Aurora · Alpha</small>
    <button class="pill glass" onclick={() => show('Soundboard')}><Grid2X2 size={17} /> Soundboard</button>
    <button class="pill glass" onclick={() => show('Setup guide')}><CircleHelp size={17} /> Setup guide</button>
    <button class="pill glass" onclick={() => show('Diagnostics')}><Activity size={17} /> Diagnostics</button>
  </header>

  <div class="workspace">
    <Library {session} {select} {adjust} />
    <Routing {session} />
  </div>

  {#if session.failure || stats?.error || session.disconnected}
    <div class="error" role="alert">{session.failure || stats?.error || 'Engine disconnected. Audio may still be active.'}</div>
  {/if}
  <footer class="glass">
    <div class="status">
      <strong aria-live="polite"><i class={{ active: session.running }}></i>{status}</strong>
      <p title={session.running ? destination : undefined}>{session.running ? destination || 'Device unavailable' : problem ||
        (session.route.input ? 'Mic starts on request' : 'Test signal · Mic off')}</p>
    </div>
    <div class="meters">
      <Meter label="Input" peak={stats?.inputPeak} />
      <Meter label="Send" peak={stats?.sendPeak} />
      <Meter label="Monitor" peak={stats?.monitorPeak} />
    </div>
    <div class="actions">
      {#if session.running || session.disconnected}
        {#if !session.preview && session.running}
          <button class="pill glass" disabled={!!session.busy || session.disconnected}
            title="Mute send only. Headphones keep playing." onclick={() => session.change({ muted: !muted })}>
            {#if muted}<Mic size={17}/> Unmute{:else}<MicOff size={17}/> Mute send{/if}
          </button>
        {/if}
        <button class="pill primary" disabled={!!session.busy} title="Stop both outputs · Ctrl+Shift+X"
          aria-keyshortcuts="Control+Shift+X" onclick={() => session.stop()}>
          <Square size={15} fill="currentColor" /> Stop all
        </button>
      {:else}
        <button class="pill glass" disabled={unavailable || !!previewProblem} title={previewProblem || 'Headphones only'}
          onclick={() => session.start(true)}><Headphones size={17} /> Preview</button>
        <button class="pill primary" disabled={unavailable || !!problem || !session.route.send} onclick={start}>
          <Play size={15} fill="currentColor" /> Start send
        </button>
      {/if}
    </div>
  </footer>
</main>

<dialog bind:this={dialog} aria-labelledby="dialog-title" class={{ wide: panel === 'Soundboard' }}
  onclose={() => { panel = 'Setup guide'; accept = undefined; }}>
  <div class="title"><h2 id="dialog-title">{panel}</h2>
    <button class="icon" aria-label="Close" onclick={() => dialog.close()}><X size={20}/></button>
  </div>
  <div class="body">
  {#if panel === 'Setup guide'}
    <section class="import" aria-label="Voxora 2.4 settings">
      <button class="pill glass" disabled={session.running || unavailable || importing} onclick={() => filePicker?.click()}>
        <FileInput size={16} /> Import 2.4 settings
      </button>
      <input type="file" accept=".json" hidden bind:this={filePicker} aria-label="Select valg.json"
        onchange={event => { void loadSettings(event.currentTarget.files?.[0]); event.currentTarget.value = ''; }} />
      <small>
        {session.running ? 'Stop audio to import.' : 'Choose valg.json up to 256 KiB.'}
        The effect, intensity, monitor level (up to 50%) and send buffer apply for this session only.
        AI voices, EQ and other settings stay in 2.4. Audio devices stay unchanged.
      </small>
      {#if importMessage}<small role="status">{importMessage}</small>{/if}
      {#if importError}<small class="error" role="alert">{importError}</small>{/if}
    </section>
    <ol>
      <li>Select <b>Headphones</b> at low volume. Press <b>Preview</b> to hear a test signal without starting your mic.</li>
      <li>Press <b>Stop all</b>, choose a physical microphone under <b>Input</b> and preview your effect. Keep the mic away from speakers.</li>
      <li>Stop preview. Select a virtual cable under <b>Send to</b>. For VB-CABLE, choose <b>CABLE Input</b> here and <b>CABLE Output</b> in Discord's Voice &amp; Video settings.</li>
      <li>Press <b>Start send</b>. Ask a listener to check clarity. The local meters cannot verify what reaches a call.</li>
    </ol>
    <p>For <b>HitPaw</b>, send to Line (HitPaw Virtual Audio) and select Microphone (HitPaw Virtual Audio) in your call. For <b>SteelSeries Sonar</b>, use Sonar – Microphone at both ends. Disable duplicate microphone feeds in the mixer.</p>
    <p><b>Mute send</b> keeps headphones active. <b>Stop all</b> ends both outputs. Press Ctrl+Shift+X with Voxora focused for an emergency stop.</p>
    <p>Missing cable? Set up a virtual device separately, then refresh Audio routing. For gaps, try Stable before restarting. Voxora leaves system defaults unchanged.</p>
    <p>This alpha uses local effects. AI voices are unavailable.</p>
  {:else if panel === 'Diagnostics'}
    <Details {session} />
  {:else if panel === 'Soundboard'}
    <Soundboard {session} {engine} bind:levels />
  {:else}
    <p>{warning}</p>
    <div class="confirmation">
      <button class="pill glass" onclick={() => dialog.close()}>Cancel</button>
      <button class="pill primary" onclick={() => { const action = accept; dialog.close(); action?.(); }}>Continue</button>
    </div>
  {/if}
  </div>
  <div class="credit">
    <small>Voxora 3.0 · Aurora · @AmurPK2</small>
    {#if session.running || session.disconnected}
      <button class="pill glass" disabled={!!session.busy} onclick={() => { dialog.close(); void session.stop(); }}>Stop all</button>
    {/if}
  </div>
</dialog>

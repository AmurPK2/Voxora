<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import Activity from '@lucide/svelte/icons/activity';
  import TriangleAlert from '@lucide/svelte/icons/triangle-alert';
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
  import VoiceTest from './VoiceTest.svelte';

  let { engine }: { engine: Engine } = $props();
  const session = new Session(untrack(() => engine));
  let importing = $state(false);
  let stats = $derived(session.snapshot?.stats);
  let muted = $derived(!!session.snapshot?.controls.muted);
  let gaps = $derived(session.running && (stats?.underruns ?? 0) > 0);
  let problem = $derived(routeProblem(session.devices, session.route));
  let previewProblem = $derived(routeProblem(session.devices, { ...session.route, send: null }) ||
    (!session.monitoring ? 'Turn on Hear myself to preview.' : null));
  let unavailable = $derived(!session.snapshot || session.disconnected || !!session.busy || !session.canStart || importing);
  let output = $derived(session.devices.find(d => d.id === session.route.send && !d.input)?.name ?? '');
  let destination = $derived(session.preview ? session.devices.find(d => d.id === session.route.monitor && !d.input)?.name : output);
  let status = $derived(session.disconnected ? 'Audio state unknown' : session.busy || (!session.snapshot ? 'Connecting' :
    session.running ? session.preview ? 'Private preview' : muted ? 'Send muted' : 'Sending' : 'Stopped'));
  let dialog: HTMLDialogElement;
  type Panel = 'Setup guide' | 'Diagnostics' | 'Check output' | 'Change effect?' | 'Lower intensity?' | 'Soundboard' | 'Unmute send?' | 'Voice test' | 'Credits & terms';
  let panel = $state<Panel>('Setup guide');
  let levels = $state<number[]>(Array(8).fill(.5));
  let filePicker = $state<HTMLInputElement>();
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
    dialog.querySelector('.body')?.scrollTo?.(0, 0);
    dialog.showModal();
  }

  function voiceWarning(effect: string, intensity: number) {
    if (effect.startsWith('ai:')) return '';
    if (effect === 'bypass') return 'Bypass sends your unmodified microphone.';
    const messages = [];
    if (effect === 'clean') messages.push('Clear speech stays close to your own voice. Other callers may recognize you.');
    if (intensity < .2) messages.push('Below 20% intensity your voice may sound unmodified.');
    return messages.join(' ');
  }

  function select(id: string) {
    if (id === session.controls.effect) return;
    const risk = voiceWarning(id, session.controls.intensity);
    if (micLive && risk) {
      show('Change effect?', risk + ' Your send output is ' + output + '.',
        () => session.change({ effect: id }));
      return;
    }
    void session.change({ effect: id });
  }

  function adjust(intensity: number) {
    if (micLive && session.controls.intensity >= .2 && intensity < .2) {
      show('Lower intensity?', voiceWarning(session.controls.effect, intensity),
        () => session.change({ intensity }));
      return false;
    }
    void session.change({ intensity });
    return true;
  }

  function start() {
    const warnings = [];
    if (!expectedInput(output)) warnings.push('Voxora cannot verify this virtual cable. A speaker may cause feedback.');
    const risk = voiceWarning(session.controls.effect, session.controls.intensity);
    if (session.route.input && risk) warnings.push(risk);
    if (warnings.length) show('Check output', warnings.join(' ') + ' Send to ' + output + '?', () => session.start(false));
    else void session.start(false);
  }

  function toggleMute() {
    const risk = voiceWarning(session.controls.effect, session.controls.intensity);
    if (muted && micLive && risk) show('Unmute send?', risk, () => session.change({ muted: false }));
    else void session.change({ muted: !muted });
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
    <small>3.0 · Alpha 3</small>
    <button class="pill glass soundboard" onclick={() => show('Soundboard')}><Grid2X2 size={17} /> Soundboard</button>
    <button class="pill glass" onclick={() => show('Setup guide')}><CircleHelp size={17} /> Setup guide</button>
    <button class={['pill glass', { gaps }]} aria-label="Diagnostics" onclick={() => show('Diagnostics')}>
      {#if gaps}<TriangleAlert size={17} />{:else}<Activity size={17} />{/if}
      Diagnostics
      {#if gaps}<span role="status">Audio gaps</span>{/if}
    </button>
  </header>

  <div class="workspace">
    <Library {session} {select} {adjust} credits={() => show('Credits & terms')} openTest={() => show('Voice test')} />
    <Routing {session} openTest={() => show('Voice test')} />
  </div>

  {#if session.failure || stats?.error || session.disconnected}
    <div class="error" role="alert">{session.failure || stats?.error || 'Engine disconnected. Audio may still be active.'}</div>
  {/if}
  <footer class="glass">
    <div class="status">
      <strong aria-live="polite"><i class={{ active: session.running }}></i>{status}</strong>
      <p title={session.running ? destination : undefined}>{session.running ? destination || 'Device unavailable' : problem || (!session.route.send && previewProblem) ||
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
            title="Mute send only. Headphones keep playing." onclick={toggleMute}>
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
    <p><b>Effects</b> work without AI. Clear speech keeps your voice recognizable. Radio adds a walkie-talkie sound.</p>
    <p><b>AI voices</b> use compatible local Beatrice files. While stopped, choose <b>Locate 2.4</b> and select the Voxora folder containing <b>model</b> and <b>plugins</b>. No models are downloaded. Check <b>Credits &amp; terms</b> before use.</p>
    <p>To tune an AI voice, select your microphone and headphones, then start <b>Preview</b>. Choose <b>Measure pitch</b>, press <b>Record 5 s</b> and speak normally. Press <b>Use</b> to apply the suggested frequency and clear the take. You can also adjust <b>Your natural pitch</b> manually. <b>Clarity</b> adjusts the converted sound without mixing in your raw mic.</p>
    <ol>
      <li>Select <b>Headphones</b> at low volume. Press <b>Preview</b> to hear a test signal without starting your mic. Open <b>Soundboard</b> at the top for clips.</li>
      <li>Press <b>Stop all</b>, choose a physical microphone under <b>Input</b>, turn on <b>Hear myself</b> and press <b>Preview</b> for live monitoring. In <b>Voice test</b>, press <b>Record 5 s</b>, then <b>Play back</b> to hear a private take.</li>
      <li>Stop preview. Select a virtual cable under <b>Send to</b>. For VB-CABLE, choose <b>CABLE Input</b> here and <b>CABLE Output</b> in Discord's Voice &amp; Video settings.</li>
      <li>Press <b>Start send</b>. Ask a listener to check clarity. The local meters cannot verify what reaches a call.</li>
    </ol>
    <p>For <b>HitPaw</b>, send to Line (HitPaw Virtual Audio) and select Microphone (HitPaw Virtual Audio) in your call. For <b>SteelSeries Sonar</b>, use Sonar – Microphone at both ends. Disable duplicate microphone feeds in the mixer.</p>
    <p><b>Mute send</b> keeps headphones active. <b>Stop all</b> ends both outputs. Press Ctrl+Shift+X with Voxora focused for an emergency stop.</p>
    <p>For echo, stutter or delay, open <b>Diagnostics</b>. Missing cable? Set up a virtual device separately, then refresh Audio routing. Voxora leaves system defaults unchanged.</p>
    <section class="import" aria-label="Voxora 2.4 settings">
      <button class="pill glass" disabled={session.running || unavailable || importing} onclick={() => filePicker?.click()}>
        <FileInput size={16} /> Import 2.4 settings
      </button>
      <input type="file" accept=".json" hidden bind:this={filePicker} aria-label="Select valg.json"
        onchange={event => { void loadSettings(event.currentTarget.files?.[0]); event.currentTarget.value = ''; }} />
      <small>
        {session.running ? 'Stop audio to import.' : 'Choose valg.json up to 256 KiB.'}
        The effect, intensity, monitor level (up to 50%) and send buffer apply for this session only.
        Locate AI voices separately. EQ and device settings stay unchanged.
      </small>
      {#if importMessage}<small role="status">{importMessage}</small>{/if}
      {#if importError}<small class="error" role="alert">{importError}</small>{/if}
    </section>
  {:else if panel === 'Diagnostics'}
    <Details {session} />
  {:else if panel === 'Soundboard'}
    <Soundboard {session} {engine} bind:levels />
  {:else if panel === 'Voice test'}
    <VoiceTest {session} />
  {:else if panel === 'Credits & terms'}
    <p><b>{session.availableVoices} of {session.catalog.voices.length} AI voices available</b></p>
    <p>{session.catalogError || session.catalog.message}</p>
    <p>Each model has separate terms. Anime voices are for personal, non-commercial use only. Keep the credits and check the publisher’s terms before sharing recordings.</p>
    <p class="licenses">{session.catalog.credits}</p>
  {:else}
    <p>{warning}</p>
    <div class="confirmation">
      <button class="pill glass" onclick={() => dialog.close()}>Cancel</button>
      <button class="pill primary" onclick={() => { const action = accept; dialog.close(); action?.(); }}>Continue</button>
    </div>
  {/if}
  </div>
  <div class="credit">
    <small>Voxora 3.0 · Alpha 3 · Aurora · @AmurPK2</small>
    {#if session.running || session.disconnected}
      <button class="pill glass" disabled={!!session.busy} onclick={() => { dialog.close(); void session.stop(); }}>Stop all</button>
    {/if}
  </div>
</dialog>

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { mount, tick, unmount } from 'svelte';
import App from './App.svelte';
import { Session } from './session.svelte';
import type { AiCatalog, Device, Engine, Snapshot } from './api';
import { expectedInput, routeProblem } from './routing';

const devices: Device[] = [
  { id: 'mic', input: true, name: 'USB mic', backend: 'Test', formats: [] },
  { id: 'line', input: false, name: 'CABLE Input (VB-Audio Virtual Cable)', backend: 'Test', formats: [] },
  { id: 'gaming', input: false, name: 'SteelSeries Sonar - Gaming (SteelSeries Sonar Virtual Audio Device)', backend: 'Test', formats: [] },
  { id: 'chat', input: false, name: 'SteelSeries Sonar - Chat (SteelSeries Sonar Virtual Audio Device)', backend: 'Test', formats: [] },
  { id: 'virtual', input: false, name: 'SteelSeries Sonar - Microphone (SteelSeries Sonar Virtual Audio Device)', backend: 'Test', formats: [] },
  { id: 'phones', input: false, name: 'Headphones', backend: 'Test', formats: [] }
];

const catalog: AiCatalog = {
  voices: [
    {id: 'ai:skye', name: 'Skye', description: 'Bright', latencySamples: 1680, bank: 'beatrice',
      speaker: 10, group: 'Studio', available: true, targetHz: 202},
    {id: 'ai:yomi', name: 'Yomi', description: 'Soft', latencySamples: 1680, bank: 'gokrack',
      speaker: 0, group: 'Anime', available: true, targetHz: 217},
    {id: 'ai:kurage', name: 'Kurage', description: 'Light', latencySamples: 1680, bank: 'kurage',
      speaker: 0, group: 'Anime', available: false, targetHz: 226}
  ],
  message: 'One bank is missing',
  credits: 'Kurage by yasyune'
};

function fake() {
  let snap: Snapshot = {
    running: false,
    route: { input: null, send: null, monitor: null, stable: false },
    controls: { effect: 'clean', inputHz: 125, gain: .8, monitorGain: .25, intensity: .8, muted: false },
    stats: {
      inputPeak: 0, sendPeak: 0, monitorPeak: 0, underruns: 0, overruns: 0, frames: 0, error: null,
      sendQueueMs: 0, monitorQueueMs: 0, sendDriftPpm: 0, monitorDriftPpm: 0, callbackMaxUs: 0, deadlineMisses: 0,
      reviewState: 'empty', reviewMs: 0
    }
  };
  const engine: Engine = {
    aiVoices: async () => catalog,
    locateVoices: async () => null,
    devices: async () => devices,
    effects: async () => [
      { id: 'radio', name: 'Radio', description: 'Crunch', latencySamples: 0 },
      { id: 'clean', name: 'Clear speech', description: 'Natural pitch', latencySamples: 0 },
      { id: 'bypass', name: 'Bypass', description: 'Unmodified', latencySamples: 0 }
    ],
    // IPC deserializes new objects on each poll, even when Rust mutates one session.
    snapshot: async () => ({ ...snap, stats: { ...snap.stats } }),
    start: async (route, controls) => snap = { ...snap, route, controls, running: true },
    setControls: async controls => snap = { ...snap, controls, stats: controls.inputHz === snap.controls.inputHz
      ? snap.stats : { ...snap.stats, reviewState: 'empty', reviewMs: 0, reviewPitchHz: null } },
    setMonitor: async monitor => snap = { ...snap, route: { ...snap.route, monitor },
      stats: { ...snap.stats, reviewState: 'empty', reviewMs: 0 } },
    review: async action => snap = { ...snap, stats: { ...snap.stats, reviewMs: 0,
      reviewState: action === 'record' ? 'recording' : action === 'play' ? 'playing' : 'empty' } },
    stop: async () => snap = { ...snap, running: false },
    pads: async () => ['Bleep', 'Drumroll', 'Rimshot', 'Level up', 'Air horn', 'Crickets', 'Buzzer', 'Chime'],
    playPad: async () => null,
    stopPads: async () => null,
    importPad: async () => 'Local clip',
    resetPad: async () => 'Bleep',
    importSettings: async () => ({ effect: 'radio', intensity: .4, stable: true, monitorGain: null })
  };
  return engine;
}

let app: ReturnType<typeof mount> | undefined;
let engine: Engine;

async function open() {
  app = mount(App, { target: document.body, props: { engine } });
  // jsdom doesn't yet implement HTMLDialogElement's top layer.
  const dialog = document.querySelector('dialog')!;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; dialog.dispatchEvent(new Event('close')); };
  await sync();
}
async function sync() {
  await tick();
  await vi.advanceTimersByTimeAsync(0);
  await tick();
}
async function select(label: string, id: string) {
  const field = document.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
  field.value = id;
  field.dispatchEvent(new Event('change', { bubbles: true }));
  await sync();
}
function button(text: string) {
  const button = [...document.querySelectorAll('button')].find(element =>
    (element.getAttribute('aria-label') || element.textContent.trim()) === text
  );
  if (!button) throw new Error('Button missing ' + text);
  return button;
}
async function click(text: string) {
  button(text).click();
  await sync();
}

async function completeTake(reviewPitchHz: number | null) {
  const active = await engine.snapshot();
  vi.spyOn(engine, 'snapshot').mockResolvedValueOnce({
    ...active, stats: { ...active.stats, reviewState: 'ready', reviewMs: 5000, reviewPitchHz }
  });
  await vi.advanceTimersByTimeAsync(60);
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal('matchMedia', () => ({ matches: true }));
  engine = fake();
});
afterEach(async () => {
  if (app) await unmount(app);
  app = undefined;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  localStorage.clear();
});

describe('Voxora controls', () => {
  it('identifies the selected DSP effect and asks before sending recognizable speech', async () => {
    const start = vi.spyOn(engine, 'start');
    await open();
    expect(document.querySelector('header')?.textContent).toContain('3.0 · Alpha 3');
    expect(document.querySelector('.voice')?.textContent).toContain('DSP effect · No AI');
    expect(document.querySelector('.voice')?.textContent).toContain('Close to your own voice');
    expect(document.querySelector('.choose')?.textContent).toContain('Clear speech');
    expect(button('Radio').textContent).toContain('Walkie-talkie');
    await select('Input', 'mic');
    await select('Send to', 'line');
    await click('Start send');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('recognize you');
    await click('Cancel');
    expect(start).not.toHaveBeenCalled();
    await click('Radio');
    await click('Start send');
    await click('Clear speech');
    expect((await engine.snapshot()).controls.effect).toBe('radio');
    await click('Continue');
    expect((await engine.snapshot()).controls.effect).toBe('clean');
    await click('Mute send');
    await click('Unmute');
    expect((await engine.snapshot()).controls.muted).toBe(true);
    await click('Continue');
    expect((await engine.snapshot()).controls.muted).toBe(false);
  });

  it('browses local AI groups, searches and saves favorites without changing active processing', async () => {
    const start = vi.spyOn(engine, 'start');
    await open();
    await click('AI voices');
    expect(button('Kurage').disabled).toBe(true);
    await click('Anime');
    expect(document.querySelectorAll('.choose')).toHaveLength(2);
    await click('Favorite Yomi');
    await click('Show favorites only');
    expect(document.querySelectorAll('.choose')).toHaveLength(1);
    expect(document.querySelector('h1')?.textContent).toContain('Clear speech');
    await click('Show favorites only');
    const search = document.querySelector<HTMLInputElement>('input[type="search"]')!;
    search.value = 'gokrack';
    search.dispatchEvent(new Event('input', { bubbles: true }));
    await sync();
    await click('Yomi');
    expect(document.querySelector('.voice')?.textContent).toContain('Personal use only');
    await click('Credits & terms');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('Kurage by yasyune');
    expect(start).not.toHaveBeenCalled();
  });

  it('keeps effects working on discovery failure and locates optional voices only while stopped', async () => {
    vi.spyOn(engine, 'aiVoices').mockRejectedValueOnce('Cannot read the voice folder');
    const locate = vi.spyOn(engine, 'locateVoices').mockResolvedValueOnce(catalog);
    await open();
    await click('Radio');
    await click('AI voices');
    expect(document.body.textContent).toContain('Cannot read the voice folder');
    await click('Locate 2.4');
    expect(locate).toHaveBeenCalledOnce();
    await click('Skye');
    await select('Headphones', 'phones');
    await click('Preview');
    expect(button('Locate 2.4').disabled).toBe(true);
    expect((await engine.snapshot()).controls).toMatchObject({effect: 'ai:skye', inputHz: 125});
  });

  it('changes speakers live without restarting or exposing unprocessed speech at low AI clarity', async () => {
    const start = vi.spyOn(engine, 'start');
    await open();
    await select('Input', 'mic');
    await select('Send to', 'line');
    await click('AI voices');
    await click('Skye');
    await click('Start send');
    for (const [label, value] of [['Your natural pitch', '97'], ['Clarity', '0']]) {
      const input = document.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
      input.value = value!;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      if (label === 'Your natural pitch') {
        expect((await engine.snapshot()).controls.inputHz).toBe(125);
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
      await sync();
    }
    expect(document.querySelector('dialog[open]')).toBeNull();
    await click('Yomi');
    expect((await engine.snapshot()).controls).toMatchObject({effect: 'ai:yomi', inputHz: 97, intensity: 0});
    await click('Effects');
    await click('Radio');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('unmodified');
    await click('Cancel');
    expect((await engine.snapshot()).controls.effect).toBe('ai:yomi');
    expect(start).toHaveBeenCalledOnce();
  });

  it('does not queue a mute behind slow AI preparation and ignores stale switch replies', async () => {
    const session = new Session(engine);
    const disconnect = session.connect();
    await sync();
    session.route.send = 'line';
    await session.start(false);
    const previous = await engine.snapshot();
    let resolve!: (s: Snapshot) => void;
    vi.spyOn(engine, 'setControls').mockReturnValue(new Promise(accept => resolve = accept));
    const update = session.change({ effect: 'ai:skye' });
    await session.change({ muted: true });
    expect((await engine.snapshot()).running).toBe(false);
    resolve(previous);
    await update;
    expect(session.running).toBe(false);
    disconnect();
  });

  it('can attach Sonar headphones and toggle live monitoring without restarting or changing the mic', async () => {
    const start = vi.spyOn(engine, 'start');
    const stop = vi.spyOn(engine, 'stop');
    await open();
    await select('Input', 'mic');
    await select('Send to', 'line');
    await click('Start send');
    await click('Continue');
    expect(document.querySelector<HTMLSelectElement>('select[aria-label="Input"]')?.disabled).toBe(true);
    expect(document.querySelector<HTMLOptionElement>('select[aria-label="Headphones"] option[value="virtual"]')?.disabled).toBe(true);
    await select('Headphones', 'gaming');
    expect((await engine.snapshot()).route.monitor).toBe('gaming');
    const gain = document.querySelector<HTMLInputElement>('.routing input[max="50"]')!;
    gain.value = '35';
    gain.dispatchEvent(new Event('input', { bubbles: true }));
    await sync();
    await click('Hear myself');
    expect((await engine.snapshot()).controls.monitorGain).toBe(0);
    expect((await engine.snapshot()).route.monitor).toBe('gaming');
    await click('Hear myself');
    expect((await engine.snapshot()).controls.monitorGain).toBe(.35);
    await select('Headphones', 'chat');
    expect((await engine.snapshot()).route).toEqual({input: 'mic', monitor: 'chat', send: 'line', stable: false});
    await select('Headphones', '');
    expect((await engine.snapshot()).route.monitor).toBeNull();
    expect(start).toHaveBeenCalledTimes(1);
    expect(stop).not.toHaveBeenCalled();
  });

  it('records only by explicit action and only plays a ready take with a monitor', async () => {
    const review = vi.spyOn(engine, 'review');
    await open();
    await click('Voice test');
    expect(button('Record 5 s').disabled).toBe(true);
    await click('Close');
    await select('Headphones', 'phones');
    await click('Preview');
    expect(document.querySelector<HTMLSelectElement>('select[aria-label="Headphones"]')?.disabled).toBe(true);
    await click('Voice test');
    expect(review).not.toHaveBeenCalled();
    await click('Record 5 s');
    expect(review).toHaveBeenLastCalledWith('record');
    expect(button('Play back').disabled).toBe(true);
    await completeTake(111.7);
    expect(document.querySelector('.pitch')).toBeNull();
    await click('Play back');
    expect(review).toHaveBeenLastCalledWith('play');
    await click('Clear');
    expect(review).toHaveBeenLastCalledWith('clear');
    expect(button('Play back').disabled).toBe(true);
  });

  it('offers rounded AI pitch from a private take and applies it only on request', async () => {
    const update = vi.spyOn(engine, 'setControls');
    await open();
    await click('AI voices');
    await click('Skye');
    await select('Input', 'mic');
    await select('Headphones', 'phones');
    await click('Preview');
    await click('Measure pitch');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('Speak normally');
    await click('Record 5 s');
    await completeTake(111.7);
    expect(update).not.toHaveBeenCalled();
    await click('Use 112 Hz');
    expect(update).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ inputHz: 112, effect: 'ai:skye' }));
    expect(document.querySelector('dialog[open]')?.textContent).toContain('Applied 112 Hz');
    expect(button('Record 5 s').disabled).toBe(false);
    await click('Close');
    await click('Diagnostics');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('~35 ms');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('Total call delay is unmeasured');
  });

  it.each([[125.1, 'Matched'], [null, 'speak more continuously'], [320, 'speak more continuously']] as const)(
    'skips applying matched or unreliable pitch (%s Hz)', async (hz, feedback) => {
      await open();
      await click('AI voices');
      await click('Skye');
      await select('Input', 'mic');
      await select('Headphones', 'phones');
      await click('Preview');
      await click('Voice test');
      await click('Record 5 s');
      await completeTake(hz);
      expect(document.querySelector('dialog[open]')?.textContent).toContain(feedback);
      expect(document.querySelector('.pitch button')).toBeNull();
    }
  );

  it.each(['synthetic', 'sending', 'DSP'])('hides calibration for %s audio', async mode => {
    await open();
    if (mode !== 'DSP') {
      await click('AI voices');
      await click('Skye');
    }
    if (mode !== 'synthetic') await select('Input', 'mic');
    await select('Headphones', 'phones');
    if (mode === 'sending') await select('Send to', 'line');
    await click(mode === 'sending' ? 'Start send' : 'Preview');
    expect(document.querySelector('.measure')).toBeNull();
    await click('Voice test');
    await click('Record 5 s');
    await completeTake(111.7);
    expect(document.querySelector('.pitch')).toBeNull();
    expect(button('Play back').disabled).toBe(false);
  });

  it('discloses live send during voice tests and displays independent queue and effect delays', async () => {
    await open();
    await select('Input', 'mic');
    await select('Send to', 'line');
    await select('Headphones', 'phones');
    await click('Start send');
    await click('Continue');
    await click('Voice test');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('microphone stays live');
    await click('Close');
    const active = await engine.snapshot();
    vi.spyOn(engine, 'snapshot').mockResolvedValueOnce({
      ...active, stats: { ...active.stats, underruns: 3, sendQueueMs: 34 }
    });
    await vi.advanceTimersByTimeAsync(60);
    expect(button('Diagnostics').textContent).toContain('Audio gaps');
    await click('Diagnostics');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('34.0 ms');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('Effect delay');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('try Stable');
    await click('Close');
    await click('Mute send');
    await click('Voice test');
    expect(button('Record 5 s').disabled).toBe(true);
  });

  it('requires an active audio path and sends pad shortcuts only while the board is open', async () => {
    const play = vi.spyOn(engine, 'playPad');
    const stopPads = vi.spyOn(engine, 'stopPads');
    const press = (key: string) => window.dispatchEvent(new KeyboardEvent('keydown', { key }));
    await open();
    await click('Soundboard');
    expect(document.querySelectorAll('.trigger')).toHaveLength(8);
    expect(button('Play Chime').disabled).toBe(true);
    press('1');
    expect(play).not.toHaveBeenCalled();
    await click('Close');
    await select('Headphones', 'phones');
    await click('Preview');
    await click('Soundboard');
    const level = document.querySelector<HTMLInputElement>('[aria-label="Bleep volume"]')!;
    level.value = '24';
    level.dispatchEvent(new Event('input', { bubbles: true }));
    await sync();
    press('1');
    expect(play).toHaveBeenCalledWith(0, .24);
    await click('Play Chime');
    expect(play).toHaveBeenLastCalledWith(7, .5);
    await click('Stop clip');
    expect(stopPads).toHaveBeenCalledTimes(1);
    await click('Close');
    press('4');
    expect(play).toHaveBeenCalledTimes(2);
  });

  it('requires confirmation for call playback and blocks it while muted', async () => {
    const play = vi.spyOn(engine, 'playPad');
    await open();
    await select('Send to', 'line');
    await click('Start send');
    await click('Soundboard');
    expect(button('Play Drumroll').disabled).toBe(true);
    await click('Enable for this call');
    await click('Play Drumroll');
    expect(play).toHaveBeenCalledWith(1, .5);
    await click('Close');
    await click('Mute send');
    await click('Soundboard');
    expect(button('Play Drumroll').disabled).toBe(true);
  });

  it('imports and restores custom pads without auto-playing or opening any device', async () => {
    const play = vi.spyOn(engine, 'playPad');
    const start = vi.spyOn(engine, 'start');
    const load = vi.spyOn(engine, 'importPad').mockResolvedValueOnce(null);
    await open();
    await click('Soundboard');
    await click('Choose audio for pad 1');
    expect(load).toHaveBeenCalledWith(0);
    expect(button('Play Bleep')).toBeTruthy();
    await click('Choose audio for pad 1');
    expect(button('Play Local clip')).toBeTruthy();
    await click('Reset pad 1');
    expect(button('Play Bleep')).toBeTruthy();
    expect(play).not.toHaveBeenCalled();
    expect(start).not.toHaveBeenCalled();
  });

  it('blocks shortcuts during pad decoding and reports import failures without replacing the clip', async () => {
    let reject!: (error: string) => void;
    vi.spyOn(engine, 'importPad').mockReturnValue(new Promise((_, fail) => reject = fail));
    const play = vi.spyOn(engine, 'playPad');
    await open();
    await select('Headphones', 'phones');
    await click('Preview');
    await click('Soundboard');
    await click('Choose audio for pad 1');
    window.dispatchEvent(new KeyboardEvent('keydown', { key: '1' }));
    expect(button('Play Bleep').disabled).toBe(true);
    reject('Invalid clip');
    await sync();
    expect(button('Play Bleep').disabled).toBe(false);
    expect(document.querySelector('[role="alert"]')?.textContent).toContain('Invalid clip');
    expect(play).not.toHaveBeenCalled();
  });

  it('applies only compatible settings while stopped, preserving routes and null values', async () => {
    const load = vi.spyOn(engine, 'importSettings');
    const start = vi.spyOn(engine, 'start');
    await open();
    await select('Input', 'mic');
    await select('Headphones', 'phones');
    await click('Bypass');
    await click('Setup guide');
    const picker = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = { name: 'valg.json', size: 256 * 1024 + 1, text: async () => '{"fx_name":"Radio"}' };
    Object.defineProperty(picker, 'files', { value: [file] });
    picker.dispatchEvent(new Event('change', { bubbles: true }));
    await sync();
    expect(load).not.toHaveBeenCalled();
    file.size = 20;
    picker.dispatchEvent(new Event('change', { bubbles: true }));
    await sync();
    expect(load).toHaveBeenCalledWith('{"fx_name":"Radio"}');
    expect(start).not.toHaveBeenCalled();
    await click('Close');
    await click('Preview');
    expect(start).toHaveBeenCalledWith({input: 'mic', monitor: 'phones', send: null, stable: true},
      expect.objectContaining({effect: 'radio', intensity: .4, monitorGain: .25}));
    await click('Setup guide');
    expect(button('Import 2.4 settings').disabled).toBe(true);
  });

  it('starts idle and keeps a synthetic preview separate from the selected send route', async () => {
    const snapshots = vi.spyOn(engine, 'snapshot');
    const start = vi.spyOn(engine, 'start');
    await open();
    expect(start).not.toHaveBeenCalled();
    expect(button('Preview').disabled).toBe(true);
    expect(button('Start send').disabled).toBe(true);
    await select('Send to', 'line');
    await select('Headphones', 'phones');
    await click('Preview');
    expect(start).toHaveBeenCalledWith({ input: null, send: null, monitor: 'phones', stable: false },
      expect.objectContaining({ effect: 'clean', monitorGain: .25, muted: false }));
    expect(document.body.textContent).toContain('Private preview');
    await vi.advanceTimersByTimeAsync(100);
    expect(snapshots.mock.calls.length).toBeGreaterThanOrEqual(3);
    await click('Stop all');
    await click('Stable');
    await click('Start send');
    expect((await engine.snapshot()).route).toEqual({ input: null, send: 'line', monitor: 'phones', stable: true });
    await click('Mute send');
    expect(document.body.textContent).toContain('Send muted');
    expect((await engine.snapshot()).controls.muted).toBe(true);
    await click('Unmute');
    await click('Stop all');
    expect((await engine.snapshot()).running).toBe(false);
  });

  it('filters favorites without changing the active effect', async () => {
    await open();
    await click('Favorite Bypass');
    await click('Show favorites only');
    expect(document.querySelectorAll('.tile')).toHaveLength(1);
    expect(document.querySelector('h1')?.textContent).toContain('Clear speech');
    await click('Bypass');
    expect(document.querySelector('h1')?.textContent).toContain('Bypass');
  });

  it('reconnects a live session without opening new streams and stops if mute fails', async () => {
    const start = vi.spyOn(engine, 'start');
    await engine.start({ input: 'mic', send: 'line', monitor: null, stable: false }, (await engine.snapshot()).controls);
    vi.spyOn(engine, 'setControls').mockRejectedValueOnce('Edit rejected');
    await open();
    expect(start).toHaveBeenCalledTimes(1);
    expect(document.body.textContent).toContain('Sending');
    await click('Mute send');
    expect((await engine.snapshot()).running).toBe(false);
    expect(document.querySelector('[role="alert"]')?.textContent).toContain('Edit rejected');
  });

  it('discards delayed control replies after stop', async () => {
    const session = new Session(engine);
    const disconnect = session.connect();
    await sync();
    session.route.send = 'line';
    await session.start(false);
    const previous = await engine.snapshot();
    let resolve!: (s: Snapshot) => void;
    vi.spyOn(engine, 'setControls').mockReturnValue(new Promise(accept => resolve = accept));
    const update = session.change({ gain: .5 });
    await session.stop();
    resolve(previous);
    await update;
    expect(session.running).toBe(false);
    disconnect();
  });

  it('requires confirmation for live bypass and refuses to send raw microphone audio on cancel', async () => {
    await open();
    await select('Input', 'mic');
    await select('Send to', 'line');
    await click('Bypass');
    await click('Start send');
    expect((await engine.snapshot()).running).toBe(false);
    await click('Cancel');
    expect((await engine.snapshot()).running).toBe(false);
    await click('Radio');
    await click('Start send');
    await click('Bypass');
    expect((await engine.snapshot()).controls.effect).toBe('radio');
    await click('Continue');
    expect((await engine.snapshot()).controls.effect).toBe('bypass');
    await click('Diagnostics');
    expect(document.querySelector('dialog[open]')?.textContent).toContain('Slowest callback');
    window.dispatchEvent(new KeyboardEvent('keydown', { ctrlKey: true, shiftKey: true, code: 'KeyX' }));
    await sync();
    expect((await engine.snapshot()).running).toBe(false);
    expect(document.querySelector('dialog')?.open).toBe(false);
  });

  it('warns before a live intensity change could expose unprocessed speech', async () => {
    await open();
    await select('Input', 'mic');
    await select('Send to', 'line');
    await click('Start send');
    await click('Continue');
    const level = document.querySelector<HTMLInputElement>('.voice input[type="range"]')!;
    level.valueAsNumber = 0;
    level.dispatchEvent(new Event('input', { bubbles: true }));
    await sync();
    expect(document.querySelector('dialog[open]')?.textContent).toContain('Lower intensity?');
    await click('Cancel');
    expect((await engine.snapshot()).controls.intensity).toBe(.8);
    expect(level.valueAsNumber).toBe(80);
  });

  it('helps match cable pairs and rejects duplicate, missing or virtual monitor devices', () => {
    const route = { input: 'mic', send: 'line', monitor: 'phones', stable: false };
    expect(expectedInput('CABLE Input (VB-Audio Virtual Cable)')).toBe('CABLE Output (VB-Audio Virtual Cable)');
    expect(expectedInput('Line (HitPaw Virtual Audio)')).toBe('Microphone (HitPaw Virtual Audio)');
    expect(expectedInput('SteelSeries Sonar - Microphone')).toBe('SteelSeries Sonar - Microphone');
    expect(routeProblem(devices, route)).toBeNull();
    expect(routeProblem(devices, { ...route, monitor: 'line' })).toMatch(/different/);
    expect(routeProblem(devices, { ...route, input: 'gone' })).toMatch(/missing/);
    expect(routeProblem(devices, { ...route, send: null, monitor: 'line' })).toMatch(/physical/);
  });
});

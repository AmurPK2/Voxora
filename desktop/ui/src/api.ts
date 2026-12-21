import { invoke, isTauri } from '@tauri-apps/api/core';

export interface Device {
  id: string;
  name: string;
  input: boolean;
  backend: string;
  formats: string[];
}

export interface Effect {
  id: string;
  name: string;
  description: string;
  latencySamples: number;
}

export interface AiVoice extends Effect {
  bank: string;
  speaker: number;
  group: string;
  available: boolean;
  targetHz: number;
}

export interface AiCatalog {
  voices: AiVoice[];
  message: string;
  credits: string;
}

export interface Route {
  input: string | null;
  send: string | null;
  monitor: string | null;
  stable: boolean;
}

export interface Controls {
  effect: string;
  inputHz?: number;
  intensity: number;
  gain: number;
  monitorGain: number;
  muted: boolean;
}

export type ReviewAction = 'record' | 'play' | 'clear';

export interface Stats {
  inputPeak: number;
  sendPeak: number;
  monitorPeak: number;
  underruns: number;
  overruns: number;
  frames: number;
  sendQueueMs: number;
  monitorQueueMs: number;
  sendDriftPpm: number;
  monitorDriftPpm: number;
  callbackMaxUs: number;
  deadlineMisses: number;
  aiMaxUs?: number;
  aiMisses?: number;
  reviewState: 'empty' | 'recording' | 'ready' | 'playing';
  reviewMs: number;
  reviewPitchHz?: number | null;
  error: string | null;
}

export interface Snapshot {
  running: boolean;
  route: Route;
  controls: Controls;
  stats: Stats;
}

export interface ImportedSettings {
  effect: string | null;
  intensity: number | null;
  stable: boolean | null;
  monitorGain: number | null;
}

export interface Engine {
  devices(): Promise<Device[]>;
  effects(): Promise<Effect[]>;
  aiVoices(): Promise<AiCatalog>;
  locateVoices(): Promise<AiCatalog | null>;
  snapshot(): Promise<Snapshot>;
  start(route: Route, controls: Controls): Promise<Snapshot>;
  setControls(controls: Controls): Promise<Snapshot>;
  setMonitor(id: string | null): Promise<Snapshot>;
  review(action: ReviewAction): Promise<Snapshot>;
  stop(): Promise<Snapshot>;
  pads(): Promise<string[]>;
  playPad(index: number, gain: number): Promise<null>;
  stopPads(): Promise<null>;
  importPad(index: number): Promise<string | null>;
  resetPad(index: number): Promise<string>;
  importSettings(contents: string): Promise<ImportedSettings>;
}

function call<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  if (!isTauri()) return Promise.reject('Open the Voxora desktop app to connect to the audio engine.');
  return invoke<T>(command, args);
}

export const backend: Engine = {
  devices: () => call('devices'),
  effects: () => call('effects'),
  aiVoices: () => call('ai_voices'),
  locateVoices: () => call('locate_voices'),
  snapshot: () => call('snapshot'),
  start: (route, controls) => call('start', { route, controls }),
  setControls: controls => call('set_controls', { controls }),
  setMonitor: id => call('set_monitor', { id }),
  review: action => call('review', { action }),
  stop: () => call('stop'),
  pads: () => call('pads'),
  playPad: (index, gain) => call('play_pad', { index, gain }),
  stopPads: () => call('stop_pads'),
  importPad: index => call('import_pad', { index }),
  resetPad: index => call('reset_pad', { index }),
  importSettings: contents => call('import_settings', { contents })
};

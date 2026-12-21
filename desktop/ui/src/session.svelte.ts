import type { Engine, Snapshot, Controls, Device, Effect, Route, ReviewAction } from './api';
import { canMonitor } from './routing';

export class Session {
  devices = $state.raw<Device[]>([]);
  effects = $state.raw<Effect[]>([]);
  snapshot = $state.raw<Snapshot | null>(null);
  route = $state<Route>({ input: null, send: null, monitor: null, stable: false });
  controls = $state<Controls>({ effect: 'clean', intensity: 0.8, gain: 0.8, monitorGain: 0.25, muted: false });
  running = $derived(!!this.snapshot?.running);
  preview = $derived(this.running && !this.snapshot?.route.send);
  active = $derived(this.effects.find(e => e.id === this.controls.effect));
  busy = $state<'Starting' | 'Stopping' | null>(null);
  refreshing = $state(false);
  preparingPad = $state(false);
  padNames = $state.raw<string[]>([]);
  failure = $state('');
  disconnected = $state(false);
  monitoring = $derived(!!this.route.monitor && this.controls.monitorGain > 0);
  monitorPending = $state(false);
  reviewPending = $state(false);
  reviewState = $derived(this.snapshot?.stats.reviewState ?? 'empty');
  updating = $state(false);
  private previousGain = .25;

  private engine: Engine;
  private polling = false;
  private revision = 0;
  private lifetime = 0;
  private wake = () => {};

  constructor(engine: Engine) {
    this.engine = engine;
  }

  connect() {
    void this.refresh();
    let alive = true;
    let timer: number;
    let tick = 0;
    const poll = async () => {
      window.clearTimeout(timer);
      const token = ++tick;
      if (!document.hidden) await this.read();
      if (alive && token === tick) timer = window.setTimeout(poll, this.running && !document.hidden ? 42 : 1800);
    };
    const wake = this.wake = () => { if (!document.hidden && alive) void poll(); };
    void poll();
    window.addEventListener('focus', wake);
    document.addEventListener('visibilitychange', wake);
    return () => {
      alive = false;
      this.wake = () => {};
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', wake);
      window.removeEventListener('focus', wake);
    };
  }

  async refresh() {
    if (this.refreshing) return;
    this.refreshing = true;
    this.failure = '';
    try {
      if (!this.effects.length) this.effects = await this.engine.effects();
      this.devices = await this.engine.devices();
    } catch (error) {
      this.failure = String(error);
    } finally {
      this.refreshing = false;
    }
  }

  private async read() {
    if (this.polling || this.busy || this.updating || this.monitorPending || this.reviewPending) return;
    this.polling = true;
    const revision = this.revision;
    try {
      const state = await this.engine.snapshot();
      if (revision !== this.revision) return;
      this.disconnected = false;
      // A reloaded view inherits any live engine. Inactive selections are drafts.
      if (state.running) {
        if (!this.running) this.route = { ...state.route };
        else this.route.monitor = state.route.monitor;
        this.controls = { ...state.controls };
      }
      this.snapshot = state;
    } catch {
      if (revision === this.revision) this.disconnected = true;
    } finally {
      this.polling = false;
    }
  }

  async start(preview: boolean) {
    if (this.running || this.busy || !this.snapshot || this.disconnected || !this.active) return;
    const route = { ...this.route, send: preview ? null : this.route.send };
    if (preview ? !this.monitoring : !route.send) return;
    this.busy = 'Starting';
    this.failure = '';
    this.lifetime++;
    this.revision++;
    try {
      const state = await this.engine.start(route, { ...this.controls, muted: false });
      this.snapshot = state;
      this.controls = { ...state.controls };
    } catch (error) {
      this.failure = String(error);
    } finally {
      this.busy = null;
      this.wake();
    }
  }

  async stop() {
    if (this.busy) return;
    this.busy = 'Stopping';
    this.failure = '';
    this.lifetime++;
    this.revision++;
    this.updating = false;
    this.reviewPending = this.monitorPending = false;
    try {
      this.snapshot = await this.engine.stop();
      this.disconnected = false;
    } catch (error) {
      this.failure = String(error);
    } finally {
      this.busy = null;
    }
  }

  toggleMonitor() {
    if (!this.route.monitor || this.monitorPending) return;
    return this.change({ monitorGain: this.monitoring ? 0 : this.previousGain });
  }

  async setMonitor(id: string | null) {
    if (this.preview || this.monitorPending || this.busy || this.disconnected || this.reviewPending) return;
    if (id && (id === this.route.send || !this.devices.some(d => !d.input && d.id === id && canMonitor(d.name)))) {
      this.failure = 'Choose separate headphones for private monitoring.';
      return;
    }
    this.failure = '';
    if (!this.running) {
      this.route.monitor = id;
      return;
    }
    this.monitorPending = true;
    const lifetime = this.lifetime;
    const revision = ++this.revision;
    try {
      const state = await this.engine.setMonitor(id);
      if (lifetime !== this.lifetime) return;
      this.route.monitor = state.route.monitor;
      if (revision === this.revision) this.snapshot = state;
    } catch (error) {
      if (lifetime === this.lifetime) this.failure = String(error);
    } finally {
      if (lifetime === this.lifetime) {
        this.monitorPending = false;
        this.wake();
      }
    }
  }

  async review(action: ReviewAction) {
    if (!this.running || this.disconnected || this.updating || this.monitorPending || this.reviewPending || this.busy) return;
    if (action !== 'clear' && (!this.monitoring || this.controls.muted || this.snapshot?.controls.muted)) return;
    this.reviewPending = true;
    const lifetime = this.lifetime;
    const revision = ++this.revision;
    this.failure = '';
    try {
      const state = await this.engine.review(action);
      if (revision === this.revision) this.snapshot = state;
    } catch (error) {
      if (lifetime === this.lifetime) this.failure = String(error);
    } finally {
      if (lifetime === this.lifetime) {
        this.reviewPending = false;
        this.wake();
      }
    }
  }

  async importSettings(file: File) {
    const lifetime = this.lifetime;
    const canImport = () => lifetime === this.lifetime && !this.running && !this.busy &&
      !this.disconnected && this.snapshot !== null;
    if (!canImport()) throw new Error('Stop audio before importing settings.');
    if (!/\.json$/i.test(file.name) || !file.size || file.size > 256 * 1024) {
      throw new Error('Choose a non-empty JSON file up to 256 KiB.');
    }
    const settings = await this.engine.importSettings(await file.text());
    // Never apply delayed file reads to a session that started in the meantime.
    if (!canImport()) throw new Error('Audio changed during import. Stop audio and try again.');
    const imported: string[] = [];
    if (settings.effect !== null && this.effects.some(e => e.id === settings.effect)) {
      this.controls.effect = settings.effect;
      imported.push('effect');
    }
    if (settings.intensity !== null) {
      this.controls.intensity = settings.intensity;
      imported.push('intensity');
    }
    if (settings.monitorGain !== null) {
      this.controls.monitorGain = settings.monitorGain;
      imported.push('monitor level');
    }
    if (settings.stable !== null) {
      this.route.stable = settings.stable;
      imported.push('send buffer');
    }
    return imported.length ? 'Applied ' + imported.join(', ') + '.' : 'No compatible settings found.';
  }

  // At most one outstanding update. Coalesce slider changes while the engine
  // responds. Stop invalidates this generation without waiting for a reply.
  async change(patch: Partial<Controls>) {
    if (this.busy || this.disconnected) return;
    if (patch.monitorGain === 0 && this.controls.monitorGain > 0) this.previousGain = this.controls.monitorGain;
    this.controls = { ...this.controls, ...patch };
    if (!this.running) return;
    this.revision++;
    if (this.updating) return;
    this.updating = true;
    const lifetime = this.lifetime;
    try {
      while (lifetime === this.lifetime) {
        const revision = this.revision;
        const state = await this.engine.setControls({ ...this.controls });
        if (lifetime !== this.lifetime) return;
        this.snapshot = state;
        if (!state.running || this.revision === revision) {
          this.controls = { ...state.controls };
          return;
        }
      }
    } catch (error) {
      if (lifetime === this.lifetime) {
        // A rejected mute must never leave a live route appearing muted.
        await this.stop();
        this.failure = [String(error), this.failure].filter(Boolean).join(' ');
      }
    } finally {
      if (lifetime === this.lifetime) this.updating = false;
    }
  }
}

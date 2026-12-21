//! Device discovery, clock conversion and native real-time audio routes.
//!
//! Control thread owns device lifetimes. Each device callback owns exactly
//! one end of a preallocated SPSC. Only the DSP worker touches resamplers.

mod backend;
mod clips;
mod pipeline;
mod review;
mod voice;
pub use review::{ReviewAction, ReviewState};
#[cfg(windows)]
mod scheduler;

pub use backend::devices;
use cpal::traits::StreamTrait;
use serde::{Deserialize, Serialize};
use std::{
    sync::{
        Arc,
        atomic::{
            AtomicBool, AtomicU8, AtomicU32, AtomicU64,
            Ordering::{Acquire, Relaxed, Release},
        },
    },
    thread::{self, JoinHandle},
    time::Instant,
};
use voxora_core::Effect;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Device {
    pub id: String,
    pub name: String,
    pub input: bool,
    pub backend: String,
    pub formats: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Route {
    /// None explicitly selects the deterministic fixture, never a default mic.
    pub input: Option<String>,
    pub send: Option<String>,
    pub monitor: Option<String>,
    pub stable: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Controls {
    pub effect: String,
    #[serde(default = "default_input_hz")]
    pub input_hz: f32,
    pub intensity: f32,
    pub gain: f32,
    pub monitor_gain: f32,
    pub muted: bool,
}

fn default_input_hz() -> f32 {
    125.
}

#[derive(Default, Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Stats {
    pub review_state: ReviewState,
    pub review_ms: u32,
    pub review_pitch_hz: Option<f32>,
    pub input_peak: f32,
    pub send_peak: f32,
    pub monitor_peak: f32,
    pub underruns: u64,
    pub overruns: u64,
    pub frames: u64,
    pub error: Option<String>,
    pub send_queue_ms: f32,
    pub monitor_queue_ms: f32,
    pub send_drift_ppm: f32,
    pub monitor_drift_ppm: f32,
    pub callback_max_us: u64,
    pub deadline_misses: u64,
    pub ai_max_us: u64,
    pub ai_misses: u64,
}

#[derive(Default)]
struct Meter {
    peak: AtomicU32,
    queued: AtomicU32,
    drift: AtomicU32,
    gain: AtomicU32,
    prefill: AtomicU32,
    max_us: AtomicU64,
    calls: AtomicU64,
}

impl Meter {
    fn finish(&self, started: Instant, frames: usize, rate: u32, state: &Shared) {
        let micros = started.elapsed().as_micros() as u64;
        // Each max_us has a single writer. Avoid a CAS loop in the callback.
        self.max_us
            .store(micros.max(self.max_us.load(Relaxed)), Relaxed);
        self.calls.fetch_add(1, Relaxed);
        if micros * u64::from(rate) > frames as u64 * 1_000_000 {
            state.deadlines.fetch_add(1, Relaxed);
        }
    }
}

const DISCONNECTED: u8 = 1;
const NO_DATA: u8 = 2;
const PROCESSING: u8 = 3;
const AI_FAILED: u8 = 4;

#[derive(Default)]
struct Shared {
    review: review::Transport,
    #[cfg(windows)]
    wake: std::sync::OnceLock<thread::Thread>,
    stopped: AtomicBool,
    fault: AtomicU8,
    /// Odd generations are muted. Both edges invalidate previously queued send audio.
    epoch: AtomicU64,
    clip_generation: AtomicU64,
    preset: AtomicU64,
    input: Meter,
    send: Meter,
    monitor: Meter,
    underruns: AtomicU64,
    overruns: AtomicU64,
    frames: AtomicU64,
    deadlines: AtomicU64,
    ai_max_us: AtomicU64,
    ai_misses: AtomicU64,
}

fn read(value: &AtomicU32) -> f32 {
    f32::from_bits(value.load(Relaxed))
}

impl Shared {
    fn running(&self) -> bool {
        !self.stopped.load(Acquire) && self.fault.load(Acquire) == 0
    }

    fn check(&self, controls: &Controls) -> Result<(), String> {
        // Invalid edits must never prevent an emergency mute.
        if controls.muted && self.epoch.load(Acquire) & 1 == 0 {
            self.review.clear();
            self.epoch.fetch_add(1, Release);
            self.clip_generation.fetch_add(1, Release);
            self.send.peak.store(0, Relaxed);
        }
        if !(75.0..=300.0).contains(&controls.input_hz) {
            return Err("Input pitch must be between 75 and 300 Hz.".into());
        }
        if !(0.0..=1.0).contains(&controls.intensity)
            || !(0.0..=1.5).contains(&controls.gain)
            || !(0.0..=0.5).contains(&controls.monitor_gain)
        {
            return Err("Intensity or volume is outside the supported range.".into());
        }
        Ok(())
    }

    #[cfg(test)]
    fn update(&self, controls: Controls) -> Result<(), String> {
        voice::channel().0.set(self, controls, None)
    }

    fn publish(&self, controls: Controls, code: u32) {
        let packed = u64::from(code) << 32 | u64::from(controls.intensity.to_bits());
        let previous = self.preset.swap(packed, Release);
        let old = (previous >> 32) as u32;
        let ai_switch = old != code && (old | code) & voice::AI_FLAG != 0;
        if ai_switch {
            self.review.invalidate();
            self.monitor.peak.store(0, Relaxed);
        }
        if ai_switch
            || (old != code
                && matches!(
                    Effect::ALL.get(old as usize),
                    Some(Effect::Bypass | Effect::Clean)
                ))
        {
            // Discard buffered dry, previous-speaker and near-original speech.
            self.epoch.fetch_add(2, Release);
            self.send.peak.store(0, Relaxed);
        }
        self.send.gain.store(controls.gain.to_bits(), Release);
        if controls.monitor_gain == 0.0 && read(&self.monitor.gain) != 0.0 {
            self.review.clear();
        }
        self.monitor
            .gain
            .store(controls.monitor_gain.to_bits(), Release);
        if !controls.muted && self.epoch.load(Acquire) & 1 != 0 {
            self.epoch.fetch_add(1, Release);
        }
    }

    fn snapshot(&self) -> Stats {
        let (review_state, review_ms, pitch) = self.review.snapshot();
        Stats {
            review_state,
            review_ms,
            review_pitch_hz: if self.running() { pitch } else { None },
            input_peak: read(&self.input.peak),
            send_peak: if self.epoch.load(Acquire) & 1 == 0 { read(&self.send.peak) } else { 0.0 },
            monitor_peak: read(&self.monitor.peak),
            underruns: self.underruns.load(Relaxed),
            overruns: self.overruns.load(Relaxed),
            frames: self.frames.load(Relaxed),
            error: match self.fault.load(Acquire) {
                0 => None,
                DISCONNECTED => Some("Audio route disconnected or changed. Reconnect, refresh devices and start again.".into()),
                NO_DATA => Some("No audio callbacks for two seconds. Check device access and restart the route.".into()),
                AI_FAILED => Some("AI conversion failed. Audio stopped. Check the selected voice or explicitly choose a DSP effect.".into()),
                _ => Some("Audio processing stopped. Check formats and restart.".into()),
            },
            send_queue_ms: read(&self.send.queued),
            monitor_queue_ms: read(&self.monitor.queued),
            send_drift_ppm: read(&self.send.drift),
            monitor_drift_ppm: read(&self.monitor.drift),
            callback_max_us: [&self.input, &self.send, &self.monitor]
                .iter().map(|meter| meter.max_us.load(Relaxed)).max().unwrap_or(0),
            deadline_misses: self.deadlines.load(Relaxed),
            ai_max_us: self.ai_max_us.load(Relaxed),
            ai_misses: self.ai_misses.load(Relaxed),
        }
    }
}

pub struct Session {
    voice: voice::Control,
    monitor: Option<pipeline::MonitorControl>,
    shared: Arc<Shared>,
    clips: clips::Sender,
    streams: Vec<cpal::Stream>,
    worker: Option<JoinHandle<voice::Engine>>,
}

impl Session {
    pub fn start(route: Route, controls: Controls) -> Result<Self, String> {
        Self::start_prepared(route, controls, None)
    }

    pub fn start_prepared(
        route: Route,
        controls: Controls,
        ai: Option<voxora_ai::Renderer>,
    ) -> Result<Self, String> {
        let state = Arc::new(Shared::default());
        let (mut voice, engine) = voice::channel();
        voice.set(&state, controls, ai.map(voice::boxed))?;
        let (mut streams, mut worker) = backend::prepare(route.clone(), &state)?;
        worker.voice = engine;
        // The backend orders streams as send, optional headphones, optional mic.
        // A preview-only session keeps its headphones as the main output.
        let monitor = route.send.map(|id| {
            let stream = route.monitor.as_ref().map(|_| streams.remove(1));
            worker.monitor_control(id, route.monitor, stream)
        });
        let (clips, player) = clips::channel();
        worker.clips = Some(player);
        let mut session = Self {
            voice,
            monitor,
            shared: state.clone(),
            clips,
            streams,
            worker: None,
        };
        // Open the outgoing route before capture. A failed start drops all streams.
        if let Some(monitor) = &session.monitor {
            monitor.start()?;
        }
        for stream in &session.streams {
            stream
                .play()
                .map_err(|e| format!("Cannot start audio. Check device access. {e}"))?;
        }
        session.worker = Some(
            thread::Builder::new()
                .name("voxora-dsp".into())
                .spawn(move || {
                    #[cfg(windows)]
                    let _task = scheduler::AudioTask::enter();
                    if std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| worker.run(&state)))
                        .is_err()
                    {
                        state.fault.store(PROCESSING, Release);
                    }
                    // The control thread joins and releases even the final
                    // native renderer. Avoid plugin teardown on the DSP worker.
                    worker.voice
                })
                .map_err(|error| error.to_string())?,
        );
        Ok(session)
    }

    pub fn set_controls(&mut self, controls: Controls) -> Result<(), String> {
        self.set_prepared(controls, None)
    }

    pub fn set_prepared(
        &mut self,
        controls: Controls,
        ai: Option<voxora_ai::Renderer>,
    ) -> Result<(), String> {
        self.voice.set(&self.shared, controls, ai.map(voice::boxed))
    }

    pub fn set_monitor(&mut self, id: Option<String>) -> Result<(), String> {
        self.monitor
            .as_mut()
            .ok_or("Stop preview before changing headphones.")?
            .replace(id, &self.shared)
    }

    pub fn review(&mut self, action: ReviewAction) -> Result<(), String> {
        if !matches!(action, ReviewAction::Clear) {
            if self.monitor.as_mut().is_some_and(|m| !m.ready())
                || read(&self.shared.monitor.gain) <= 0.
            {
                return Err("Select headphones and turn on Hear myself first.".into());
            }
            if !self.shared.running() || self.shared.epoch.load(Acquire) & 1 != 0 {
                return Err("The voice test requires a running, unmuted session.".into());
            }
        }
        self.shared.review.command(action)
    }

    /// Trigger a predecoded 48 kHz mono clip. A new pad replaces the current one.
    pub fn play_clip(&mut self, samples: Arc<[f32]>, gain: f32) -> Result<(), String> {
        self.clips.enqueue(&self.shared, samples, gain)
    }

    /// Invalidate even in-flight mixed packets. Speech continues uninterrupted.
    pub fn stop_clips(&mut self) {
        self.shared.clip_generation.fetch_add(1, Release);
    }

    pub fn stats(&self) -> Stats {
        self.shared.snapshot()
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        self.shared.stopped.store(true, Release);
        self.shared.review.clear();
        self.monitor = None;
        self.streams.clear();
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

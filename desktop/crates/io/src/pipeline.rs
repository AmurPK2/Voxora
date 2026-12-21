use super::*;
use cpal::{FromSample, Sample};
use rtrb::{Consumer, Producer, RingBuffer};
use rubato::{
    FftFixedInOut, Resampler, SincFixedIn, SincInterpolationParameters, SincInterpolationType,
    WindowFunction,
};
use std::time::Duration;
use voxora_core::{Fixture, Processor};

#[cfg(test)]
mod tests;

const FRAMES: usize = 480;
const MAX: usize = 1024; // 10 ms at 96 kHz plus asynchronous SRC margin.
const TICK: Duration = Duration::from_millis(10);
const FAST: usize = 4;
const STABLE: usize = 7;
const CAPACITY: usize = 12;

#[derive(Clone, Copy)]
struct Packet {
    data: [f32; MAX],
    mixed: [f32; MAX],
    clip_generation: u64,
    len: usize,
    sequence: u64,
    epoch: u64,
    captured: Instant,
}

impl Packet {
    fn empty() -> Self {
        Self {
            data: [0.; MAX],
            mixed: [0.; MAX],
            clip_generation: 0,
            len: 0,
            sequence: 0,
            epoch: 0,
            captured: Instant::now(),
        }
    }
}

fn queue() -> (Producer<Packet>, Consumer<Packet>) {
    let (mut producer, mut consumer) = RingBuffer::new(CAPACITY);
    // Fault in the storage before the device thread starts.
    for _ in 0..CAPACITY {
        let _ = producer.push(Packet::empty());
        let _ = consumer.pop();
    }
    (producer, consumer)
}

fn clean(x: f32) -> f32 {
    if x.is_finite() {
        x.clamp(-1.0, 1.0)
    } else {
        0.0
    }
}

/// Device side. Assemble 10 ms packets regardless of the host callback quantum.
pub(super) struct Capture {
    packets: Producer<Packet>,
    partial: Packet,
    rate: u32,
}

impl Capture {
    pub fn read<T: Sample>(&mut self, data: &[T], channels: usize, state: &Shared)
    where
        f32: FromSample<T>,
    {
        let now = Instant::now();
        if !state.running() {
            return;
        }
        let epoch = state.epoch.load(Acquire);
        if self.partial.epoch != epoch {
            self.partial.len = 0;
            self.partial.epoch = epoch;
        }
        // Stereo USB headsets sometimes expose one silent channel or opposed phases.
        let mut left = 0.0;
        let mut right = 0.0;
        let mut cross = 0.0;
        if channels > 1 {
            for frame in data.chunks_exact(channels) {
                let l = clean(f32::from_sample(frame[0]));
                let r = clean(f32::from_sample(frame[1]));
                left += l * l;
                right += r * r;
                cross += l * r;
            }
        }
        let left_only = channels == 1 || right < 0.1 * left || cross < -0.25 * (left + right);
        for frame in data.chunks_exact(channels) {
            let l = clean(f32::from_sample(frame[0]));
            let mono = if left_only {
                l
            } else {
                let r = clean(f32::from_sample(frame[1]));
                if left < 0.1 * right { r } else { 0.5 * (l + r) }
            };
            if self.partial.len == 0 {
                self.partial.captured = now;
            }
            self.partial.data[self.partial.len] = mono;
            self.partial.len += 1;
            if self.partial.len == self.rate as usize / 100 {
                if self.packets.push(self.partial).is_err() {
                    state.overruns.fetch_add(1, Relaxed);
                }
                self.partial.sequence += 1;
                self.partial.len = 0;
            }
        }
        state
            .input
            .finish(now, data.len() / channels, self.rate, state);
    }
}

struct Input {
    packets: Consumer<Packet>,
    converter: Option<FftFixedInOut<f32>>,
}

#[derive(Clone, Copy, PartialEq)]
pub(super) enum Path {
    Send,
    Monitor,
}

impl Path {
    fn meter(self, state: &Shared) -> &Meter {
        match self {
            Self::Send => &state.send,
            Self::Monitor => &state.monitor,
        }
    }

    fn epoch(self, state: &Shared) -> u64 {
        match self {
            Self::Send => state.epoch.load(Acquire),
            Self::Monitor => 0,
        }
    }
}

/// Each renderer has its own reserve and clock. Feedback uses the queue
/// remaining *after* a callback and therefore targets prefill minus one block.
#[derive(Default)]
struct Drift {
    error_ms: f64,
    ppm: f64,
}

impl Drift {
    fn correction(&mut self, meter: &Meter) -> f64 {
        let target = (meter.prefill.load(Relaxed) as f64 - 1.0) * 10.0;
        let error = f64::from(read(&meter.queued)) - target;
        self.error_ms += 0.01 * (error - self.error_ms);
        let desired = -(self.error_ms.signum() * (self.error_ms.abs() - 0.5).max(0.0) * 80.0)
            .clamp(-900.0, 900.0);
        self.ppm += (desired - self.ppm).clamp(-4.0, 4.0);
        meter.drift.store((self.ppm as f32).to_bits(), Relaxed);
        1.0 + self.ppm * 1e-6
    }
}

struct Output {
    path: Path,
    packets: Producer<Packet>,
    converter: SincFixedIn<f32>,
    drift: Drift,
    processor: Processor,
    epoch: u64,
}

impl Output {
    fn reset(&mut self) {
        self.processor.reset();
        self.converter.reset();
        self.drift = Drift::default();
    }

    fn push(
        &mut self,
        input: &[f32; FRAMES],
        packet: &Packet,
        state: &Shared,
        preset: u64,
        pad: Option<&clips::Pad>,
    ) -> Result<(), ()> {
        let epoch = self.path.epoch(state);
        if epoch & 1 != 0 || (self.path == Path::Send && packet.epoch != epoch) {
            return Ok(());
        }
        if epoch != self.epoch {
            self.reset();
            self.epoch = epoch;
        }
        let mut output = [0.0; FRAMES];
        let effect = Effect::ALL[(preset >> 32) as usize];
        self.processor
            .process(input, &mut output, effect, f32::from_bits(preset as u32));
        if effect.latency_samples() != 0 && !self.processor.healthy() {
            return Err(());
        }
        // Retain a sample-aligned voice-only lane for instant cancellation,
        // including monitor audio that was queued while a pad was active.
        let mut mixed = output;
        if let Some(pad) = pad {
            for (sample, &clip) in mixed.iter_mut().zip(&pad.audio) {
                if clip != 0. {
                    let sum = *sample + clip;
                    *sample = if sum.abs() <= 0.84 {
                        sum
                    } else {
                        sum.signum() * (0.84 + 0.13 * ((sum.abs() - 0.84) / 0.13).tanh())
                    };
                }
            }
        }
        let meter = self.path.meter(state);
        let ratio = self.drift.correction(meter);
        self.converter
            .set_resample_ratio_relative(ratio, true)
            .map_err(|_| ())?;
        let mut processed = Packet {
            data: [0.0; MAX],
            mixed: [0.0; MAX],
            clip_generation: pad.map_or(0, |p| p.generation),
            epoch,
            ..*packet
        };
        let (_, count) = self
            .converter
            .process_into_buffer(
                &[output, mixed],
                &mut [&mut processed.data[..], &mut processed.mixed[..]],
                None,
            )
            .map_err(|_| ())?;
        processed.len = count;
        if self.packets.push(processed).is_err() {
            state.overruns.fetch_add(1, Relaxed);
        }
        Ok(())
    }
}

/// Only this callback dequeues samples. Never wait for a producer, including
/// while muting, switching generations, recovering from a stall, or stopping.
pub(super) struct Playback {
    path: Path,
    packets: Consumer<Packet>,
    packet: Packet,
    offset: usize,
    rate: u32,
    playing: bool,
    prefill: usize,
    gain: f32,
}

impl Playback {
    fn remaining(&self) -> usize {
        self.packet.len - self.offset
    }

    fn clear(&mut self) {
        self.offset = self.packet.len;
        self.playing = false;
        self.gain = 0.;
    }

    pub fn write<T: Sample + FromSample<f32>>(
        &mut self,
        data: &mut [T],
        channels: usize,
        state: &Shared,
    ) {
        let now = Instant::now();
        let meter = self.path.meter(state);
        let epoch = self.path.epoch(state);
        let clip_generation = state.clip_generation.load(Acquire);
        let valid =
            |p: &Packet| p.epoch == epoch && now.saturating_duration_since(p.captured) < TICK * 15;
        let frames = data.len() / channels;
        data.fill(T::EQUILIBRIUM);
        let mut peak: f32 = 0.;
        if !valid(&self.packet) || epoch & 1 != 0 || !state.running() {
            self.clear();
        }
        // An overfull queue means this renderer missed its deadline. Discard
        // from the old end, bounded by one ring, and fade back in.
        let skip = if self.packets.slots() == CAPACITY {
            self.clear();
            state.overruns.fetch_add(1, Relaxed);
            CAPACITY - self.prefill
        } else {
            0
        };
        for i in 0..CAPACITY {
            match self.packets.peek() {
                Ok(packet) if i < skip || !valid(packet) => {
                    let _ = self.packets.pop();
                }
                _ => break,
            }
        }
        if self.packets.slots() >= self.prefill {
            self.playing = true;
        }
        if self.playing && epoch & 1 == 0 && state.running() {
            let target = read(&meter.gain);
            let step = 1.0 / (self.rate as f32 * 0.004);
            // Smooth the last two milliseconds when a callback may run dry.
            let fade_frames = (self.rate / 500) as usize;
            for frame in data.chunks_exact_mut(channels) {
                if self.remaining() == 0 {
                    match self.packets.pop() {
                        Ok(next) if valid(&next) => {
                            self.packet = next;
                            self.offset = 0;
                        }
                        _ => {
                            self.clear();
                            state.underruns.fetch_add(1, Relaxed);
                            if self.path == Path::Send {
                                self.prefill = STABLE;
                                meter.prefill.store(STABLE as u32, Relaxed);
                            }
                            break;
                        }
                    }
                }
                self.gain += (target - self.gain).clamp(-step, step);
                let fade = if self.remaining() <= fade_frames && self.packets.is_empty() {
                    (self.remaining() - 1) as f32 / fade_frames as f32
                } else {
                    1.
                };
                let lane = if self.packet.clip_generation == clip_generation {
                    &self.packet.mixed
                } else {
                    &self.packet.data
                };
                let sample = clean(lane[self.offset] * self.gain * fade).clamp(-0.98, 0.98);
                self.offset += 1;
                peak = peak.max(sample.abs());
                frame[..channels.min(2)].fill(T::from_sample(sample));
            }
        }
        // If the control thread muted during this callback, wipe the entire
        // host buffer before returning it. No samples cross an epoch boundary.
        if epoch != self.path.epoch(state) || !state.running() {
            self.clear();
            data.fill(T::EQUILIBRIUM);
            peak = 0.;
        } else if clip_generation != state.clip_generation.load(Acquire) {
            // A concurrent stop invalidates the entire in-flight host block.
            data.fill(T::EQUILIBRIUM);
            peak = 0.;
        }
        meter.peak.store(peak.to_bits(), Relaxed);
        let ms = self.packets.slots() as f32 * 10.0
            + self.remaining() as f32 * 1000.0 / self.rate as f32;
        meter.queued.store(ms.to_bits(), Relaxed);
        meter.finish(now, frames, self.rate, state);
    }
}

#[derive(Default)]
pub(super) struct Worker {
    pub(super) clips: Option<clips::Player>,
    input: Option<Input>,
    outputs: Vec<Output>,
    previous: Option<(u64, u64)>,
}

impl Worker {
    pub fn capture(&mut self, rate: u32) -> Result<Capture, String> {
        let converter = if rate == 48_000 {
            None
        } else {
            let converter = FftFixedInOut::new(rate as usize, 48_000, rate as usize / 100, 1)
                .map_err(|error| error.to_string())?;
            if converter.output_frames_next() != FRAMES {
                return Err("Choose a 44.1 kHz or 48 kHz input format.".into());
            }
            Some(converter)
        };
        let (packets, receiver) = queue();
        self.input = Some(Input {
            packets: receiver,
            converter,
        });
        Ok(Capture {
            packets,
            partial: Packet::empty(),
            rate,
        })
    }

    pub fn playback(
        &mut self,
        path: Path,
        rate: u32,
        stable: bool,
        state: &Shared,
    ) -> Result<Playback, String> {
        let converter = SincFixedIn::new(
            rate as f64 / 48_000.0,
            1.002,
            SincInterpolationParameters {
                sinc_len: 64,
                interpolation: SincInterpolationType::Linear,
                f_cutoff: 0.90,
                oversampling_factor: 64,
                window: WindowFunction::BlackmanHarris2,
            },
            FRAMES,
            2,
        )
        .map_err(|error| error.to_string())?;
        if converter.output_frames_max() > MAX {
            return Err("Choose an output sample rate up to 96 kHz.".into());
        }
        let prefill = if stable && path == Path::Send {
            STABLE
        } else {
            FAST
        };
        path.meter(state).prefill.store(prefill as u32, Relaxed);
        let (producer, packets) = queue();
        self.outputs.push(Output {
            path,
            packets: producer,
            converter,
            drift: Drift::default(),
            processor: Processor::new(),
            epoch: 0,
        });
        Ok(Playback {
            path,
            packets,
            packet: Packet::empty(),
            offset: 0,
            rate,
            playing: false,
            prefill,
            gain: 0.,
        })
    }

    fn process(&mut self, packet: &Packet, state: &Shared) -> Result<(), ()> {
        let gap = self
            .previous
            .is_some_and(|(seq, _)| packet.sequence != seq + 1);
        let change = self
            .previous
            .is_some_and(|(_, epoch)| packet.epoch != epoch);
        self.previous = Some((packet.sequence, packet.epoch));
        let mut mono = [0.0; FRAMES];
        if let Some(src) = self.input.as_mut().and_then(|i| i.converter.as_mut()) {
            if gap || change {
                src.reset();
            }
            src.process_into_buffer(&[&packet.data[..packet.len]], &mut [&mut mono[..]], None)
                .map_err(|_| ())?;
        } else {
            mono.copy_from_slice(&packet.data[..FRAMES]);
        }
        let peak = mono.iter().fold(0f32, |peak, x| peak.max(x.abs()));
        state.input.peak.store(peak.to_bits(), Relaxed);
        let preset = state.preset.load(Acquire);
        let pad = self.clips.as_mut().map(|clips| clips.next(state));
        for output in &mut self.outputs {
            if gap {
                output.reset();
            }
            output.push(&mono, packet, state, preset, pad.as_ref())?;
        }
        state.frames.fetch_add(FRAMES as u64, Relaxed);
        Ok(())
    }

    pub fn run(mut self, state: &Shared) {
        let mut fixture = Fixture::new();
        let mut generated = Packet::empty();
        generated.len = FRAMES;
        let mut next = Instant::now();
        let mut watchdog = next;
        let mut calls = (0, 0);
        while state.running() {
            let now = Instant::now();
            if now.duration_since(watchdog) >= Duration::from_secs(2) {
                // A slow headphone stream never holds up transmission.
                let main = self.outputs[0].path.meter(state);
                let current = (state.input.calls.load(Relaxed), main.calls.load(Relaxed));
                if (self.input.is_some() && current.0 == calls.0) || current.1 == calls.1 {
                    state.fault.store(NO_DATA, Release);
                    break;
                }
                calls = current;
                watchdog = now;
            }
            let packet = if let Some(source) = &mut self.input {
                let Ok(packet) = source.packets.pop() else {
                    thread::sleep(Duration::from_micros(500));
                    continue;
                };
                if packet.captured.elapsed() > TICK * 8 {
                    state.overruns.fetch_add(1, Relaxed);
                    continue;
                }
                packet
            } else {
                if next > now {
                    thread::sleep(next - now);
                    continue;
                }
                if now.duration_since(next) > TICK * 5 {
                    next = now;
                    state.overruns.fetch_add(1, Relaxed);
                }
                next += TICK;
                generated.sequence += 1;
                generated.captured = now;
                generated.epoch = state.epoch.load(Acquire);
                let mut block = [0.0; FRAMES];
                fixture.next_block(&mut block);
                generated.data[..FRAMES].copy_from_slice(&block);
                generated
            };
            if self.process(&packet, state).is_err() {
                state.fault.store(PROCESSING, Release);
                break;
            }
        }
    }
}

use super::*;
use cpal::{FromSample, Sample};
use rtrb::{Consumer, Producer, RingBuffer};
use rubato::{
    FftFixedInOut, Resampler, SincFixedIn, SincInterpolationParameters, SincInterpolationType,
    WindowFunction,
};
use std::time::Duration;
use voxora_core::{Fixture, Processor};
mod monitor;
pub(super) use monitor::MonitorControl;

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
    clip_delta: [f32; MAX],
    clip_generation: u64,
    len: usize,
    sequence: u64,
    epoch: u64,
    recording: u64,
    captured: Instant,
}

impl Packet {
    fn empty() -> Self {
        Self {
            data: [0.; MAX],
            clip_delta: [0.; MAX],
            clip_generation: 0,
            len: 0,
            sequence: 0,
            epoch: 0,
            recording: 0,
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
    prefer_right: bool,
    right_mix: f32,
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
        let recording = state.review.recording();
        if self.partial.epoch != epoch {
            self.partial.len = 0;
            self.partial.epoch = epoch;
        }
        // Microphone endpoints sometimes expose two delayed copies. Summing
        // those signals removes entire speech bands. Keep a single capsule
        // unless it is at least 10 dB quieter, then switch over two ms.
        if channels > 1 {
            let (mut left, mut right) = (0.0, 0.0);
            for frame in data.chunks_exact(channels) {
                let l = clean(f32::from_sample(frame[0]));
                let r = clean(f32::from_sample(frame[1]));
                left += l * l;
                right += r * r;
            }
            if left < 0.1 * right {
                self.prefer_right = true;
            } else if right < 0.1 * left {
                self.prefer_right = false;
            }
            if self.partial.sequence == 0 && self.partial.len == 0 {
                self.right_mix = u8::from(self.prefer_right) as f32;
            }
        }
        let destination = u8::from(self.prefer_right) as f32;
        let step = 500.0 / self.rate as f32;
        for frame in data.chunks_exact(channels) {
            let l = clean(f32::from_sample(frame[0]));
            let mono = if channels == 1 {
                l
            } else {
                let r = clean(f32::from_sample(frame[1]));
                self.right_mix += (destination - self.right_mix).clamp(-step, step);
                l + self.right_mix * (r - l)
            };
            if self.partial.len == 0 {
                self.partial.captured = now;
                self.partial.recording = recording;
            }
            self.partial.data[self.partial.len] = mono;
            self.partial.len += 1;
            if self.partial.len == self.rate as usize / 100 {
                if self.packets.push(self.partial).is_err() {
                    state.overruns.fetch_add(1, Relaxed);
                }
                // On Windows a short polling sleep can last an entire timer
                // interval when minimized. Wake only after publishing a block.
                #[cfg(windows)]
                if let Some(worker) = state.wake.get() {
                    worker.unpark();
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
    recording: u64,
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
            Self::Monitor => state.review.generation(),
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
    tape: Option<review::Tape>,
    clip_tail: bool,
    path: Path,
    packets: Producer<Packet>,
    converter: SincFixedIn<f32>,
    drift: Drift,
    processor: Processor,
    epoch: u64,
}

impl Output {
    fn reset(&mut self) {
        self.clip_tail = false;
        self.processor.reset();
        self.converter.reset();
        self.drift = Drift::default();
    }

    fn push(
        &mut self,
        voice: &voice::Main<'_>,
        packet: &Packet,
        state: &Shared,
        monitor_epoch: u64,
        calibration: Option<(&voxora_core::Block, u64)>,
        pad: Option<&clips::Pad>,
    ) -> Result<(), ()> {
        let epoch = if self.path == Path::Send {
            packet.epoch
        } else {
            monitor_epoch
        };
        if epoch & 1 != 0 || self.path.epoch(state) != epoch {
            return Ok(());
        }
        if epoch != self.epoch {
            self.reset();
            self.epoch = epoch;
        }
        let mut output = [0.0; FRAMES];
        match voice {
            voice::Main::Dsp(input, effect, intensity) => {
                self.processor
                    .process(input, &mut output, *effect, *intensity);
                if effect.latency_samples() != 0 && !self.processor.healthy() {
                    return Err(());
                }
            }
            voice::Main::Converted(samples, suppress) => {
                if self.path == Path::Monitor || !suppress {
                    output.copy_from_slice(&samples[..]);
                }
            }
        }
        // The send branch never owns a tape. Record the processed voice
        // before pads, headphone volume or device-rate conversion.
        if let Some(tape) = &mut self.tape {
            tape.step(&state.review, &mut output, monitor_epoch, calibration);
        }
        // Resample the difference between the limited mix and the voice.
        // This preserves sample alignment for immediate pad cancellation,
        // without running a second identical sinc filter during normal speech.
        let mut delta = [0.; FRAMES];
        let mut has_pad = false;
        if let Some(pad) = pad {
            for ((change, &voice), &clip) in delta.iter_mut().zip(&output).zip(&pad.audio) {
                if clip != 0. {
                    has_pad = true;
                    let sum = voice + clip;
                    *change = if sum.abs() <= 0.84 {
                        clip
                    } else {
                        sum.signum() * (0.84 + 0.13 * ((sum.abs() - 0.84) / 0.13).tanh()) - voice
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
            clip_delta: [0.0; MAX],
            clip_generation: pad.map_or(0, |p| p.generation),
            epoch,
            ..*packet
        };
        let (_, count) = self
            .converter
            .process_into_buffer(
                &[output, delta],
                &mut [&mut processed.data[..], &mut processed.clip_delta[..]],
                Some(&[true, has_pad || self.clip_tail]),
            )
            .map_err(|_| ())?;
        // Flush the sinc history once with zeros after the final active pad block.
        self.clip_tail = has_pad;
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
    can_relax: bool,
    steady_frames: usize,
    gain: f32,
    last: f32,
    bridge_from: f32,
    bridge_left: usize,
    clip_generation: u64,
}

impl Playback {
    fn remaining(&self) -> usize {
        self.packet.len - self.offset
    }

    fn clear(&mut self) {
        self.offset = self.packet.len;
        self.playing = false;
        self.steady_frames = 0;
        self.gain = 0.;
        self.last = 0.;
        self.bridge_left = 0;
    }

    // The first resampled packet is short by the filter delay. Count
    // actual frames before starting a large callback, not 10 ms slots.
    fn ready(&mut self, frames: usize) -> bool {
        let queued = self.packets.slots();
        if queued < self.prefill {
            return false;
        }
        if queued == CAPACITY {
            return true;
        }
        self.packets.read_chunk(queued).is_ok_and(|chunk| {
            let (first, second) = chunk.as_slices();
            first.iter().chain(second).map(|p| p.len).sum::<usize>() >= frames
        })
    }

    pub fn write<T: Sample + FromSample<f32>>(
        &mut self,
        data: &mut [T],
        channels: usize,
        state: &Shared,
    ) where
        f32: FromSample<T>,
    {
        let now = Instant::now();
        let meter = self.path.meter(state);
        let epoch = self.path.epoch(state);
        let clip_generation = state.clip_generation.load(Acquire);
        if clip_generation != self.clip_generation {
            // Do not carry a canceled pad into a discontinuity or starvation fade.
            self.last = 0.;
            self.bridge_left = 0;
            self.clip_generation = clip_generation;
        }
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
            let for_callback = frames.div_ceil(self.rate as usize / 100) + 1;
            CAPACITY.saturating_sub(self.prefill.max(for_callback))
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
        if !self.playing && self.ready(frames) {
            self.playing = true;
        }
        if self.playing && epoch & 1 == 0 && state.running() {
            let target = read(&meter.gain);
            let step = 1.0 / (self.rate as f32 * 0.004);
            let fade_frames = (self.rate / 500) as usize;
            let mut starved = None;
            for (index, frame) in data.chunks_exact_mut(channels).enumerate() {
                if self.remaining() == 0 {
                    match self.packets.pop() {
                        Ok(next) if valid(&next) => {
                            if self.gain != 0.
                                && self.packet.sequence.wrapping_add(1) != next.sequence
                            {
                                self.bridge_left = fade_frames;
                                self.bridge_from = self.last;
                            }
                            self.packet = next;
                            self.offset = 0;
                        }
                        _ => {
                            starved = Some((index, self.last));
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
                let mut voice = self.packet.data[self.offset];
                if self.packet.clip_generation == clip_generation {
                    voice += self.packet.clip_delta[self.offset];
                }
                let mut sample = clean(voice * self.gain).clamp(-0.98, 0.98);
                if self.bridge_left != 0 {
                    let t = self.bridge_left as f32 / fade_frames as f32;
                    sample += t * (self.bridge_from - sample);
                    self.bridge_left -= 1;
                }
                self.last = sample;
                self.offset += 1;
                peak = peak.max(sample.abs());
                frame[..channels.min(2)].fill(T::from_sample(sample));
            }
            // Empty at an exact callback boundary is normal. Only taper
            // after a real shortage. If even one frame is missing, use the
            // host buffer's preceding samples to avoid a one-frame hard cut.
            if let Some((start, last)) = starved {
                let count = fade_frames.min(frames);
                let begin = start.min(frames - count);
                for (i, frame) in data[begin * channels..]
                    .chunks_exact_mut(channels)
                    .take(count)
                    .enumerate()
                {
                    let value = if begin + i < start {
                        f32::from_sample(frame[0])
                    } else {
                        last
                    };
                    let sample = value * (count - 1 - i) as f32 / count as f32;
                    frame[..channels.min(2)].fill(T::from_sample(sample));
                    peak = peak.max(sample.abs());
                }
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
        // A single scheduling stall need not add 30 ms to an entire call.
        // Give Fast one retry per stream after 30 s of healthy reserve.
        // Only the drift target changes. Keep playing every buffered frame.
        if self.can_relax && self.prefill == STABLE && self.playing {
            if ms >= 35.0 {
                self.steady_frames = self.steady_frames.saturating_add(frames);
            } else {
                self.steady_frames = 0;
            }
            if self.steady_frames >= self.rate as usize * 30 {
                self.can_relax = false;
                self.prefill = FAST;
                meter.prefill.store(FAST as u32, Relaxed);
            }
        }
        meter.queued.store(ms.to_bits(), Relaxed);
        meter.finish(now, frames, self.rate, state);
    }
}

#[derive(Default)]
pub(super) struct Worker {
    pub(super) voice: voice::Engine,
    monitor_changes: Option<monitor::Updates>,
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
            recording: 0,
        });
        Ok(Capture {
            packets,
            partial: Packet::empty(),
            rate,
            prefer_right: false,
            right_mix: 0.,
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
            tape: (path == Path::Monitor).then(review::Tape::new),
            clip_tail: false,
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
            can_relax: path == Path::Send && !stable,
            steady_frames: 0,
            gain: 0.,
            last: 0.,
            bridge_from: 0.,
            bridge_left: 0,
            clip_generation: 0,
        })
    }

    fn process(&mut self, packet: &Packet, state: &Shared) -> Result<(), ()> {
        if let Some(changes) = &mut self.monitor_changes {
            changes.apply(&mut self.outputs);
        }
        if packet.epoch != state.epoch.load(Acquire) {
            return Ok(());
        }
        let monitor_epoch = state.review.generation();
        let gap = self
            .previous
            .is_some_and(|(seq, _)| packet.sequence != seq + 1);
        let change = self
            .previous
            .is_some_and(|(_, epoch)| packet.epoch != epoch);
        let mut mono = [0.0; FRAMES];
        let mut recording = packet.recording;
        if let Some(input) = &mut self.input
            && let Some(src) = &mut input.converter
        {
            if gap || change {
                src.reset();
            } else if self.previous.is_some() && input.recording != packet.recording {
                // The FFT overlap still contains the preceding input block.
                // Skip it for calibration without interrupting live audio.
                recording = 0;
            }
            input.recording = packet.recording;
            src.process_into_buffer(&[&packet.data[..packet.len]], &mut [&mut mono[..]], None)
                .map_err(|_| ())?;
        } else {
            mono.copy_from_slice(&packet.data[..FRAMES]);
        }
        self.previous = Some((packet.sequence, packet.epoch));
        let peak = mono.iter().fold(0f32, |peak, x| peak.max(x.abs()));
        state.input.peak.store(peak.to_bits(), Relaxed);
        let mut converted = [0.; FRAMES];
        let Some(voice) =
            self.voice
                .render(state, &mono, &mut converted, packet.epoch, packet.captured)?
        else {
            return Ok(());
        };
        // Only an AI preview with a real input and no send path can offer
        // unaltered samples to the explicitly armed private recording.
        let calibration = (self.input.is_some()
            && matches!(self.outputs.as_slice(), [output] if output.path == Path::Monitor)
            && matches!(voice, voice::Main::Converted(..)))
        .then_some((&mono, recording));
        let pad = self.clips.as_mut().map(|clips| clips.next(state));
        for output in &mut self.outputs {
            if gap {
                output.reset();
            }
            output.push(
                &voice,
                packet,
                state,
                monitor_epoch,
                calibration,
                pad.as_ref(),
            )?;
        }
        state.frames.fetch_add(FRAMES as u64, Relaxed);
        Ok(())
    }

    pub fn run(&mut self, state: &Shared) {
        let mut fixture = Fixture::new();
        #[cfg(windows)]
        if self.input.is_some() {
            let _ = state.wake.set(thread::current());
        }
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
                    #[cfg(windows)]
                    thread::park_timeout(Duration::from_millis(10));
                    #[cfg(not(windows))]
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
                let _ = state
                    .fault
                    .compare_exchange(0, PROCESSING, Release, Relaxed);
                break;
            }
        }
    }
}

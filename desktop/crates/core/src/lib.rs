//! 48 kHz mono DSP for the Voxora worker and headless fixture runner.
mod analysis;
mod colour;
mod effect;
pub mod filter;
mod fixture;
mod pads;
mod stretch;
#[cfg(test)]
mod tests;

pub use analysis::{Analysis, PitchTracker, analyze};
pub use effect::Effect;
pub use fixture::Fixture;
pub use pads::{PAD_NAMES, stock_clip};
pub type Block = [f32; 480];

use colour::Colour;
use filter::Filter;
use stretch::Shifter;

fn safe_sample(x: f32) -> f32 {
    if x.is_finite() { x.clamp(-1., 1.) } else { 0. }
}

// Keep normal speech linear. A continuous-slope knee limits only hot peaks.
fn speech_peak(x: f32) -> f32 {
    const KNEE: f32 = 0.72;
    const MARGIN: f32 = 0.17;
    if x.abs() <= KNEE {
        x
    } else {
        (KNEE + MARGIN * ((x.abs() - KNEE) / MARGIN).tanh()).copysign(x)
    }
}

/// Persistent mono worker state. Release the owner off the device callback.
/// Two preallocated colour chains permit a one-block crossfade without running
/// a second shifter. Shifted and unshifted effects have different delays.
pub struct Processor {
    shift: Shifter,
    high_pass: Filter,
    active: Colour,
    retired: Colour,
    effect: Option<Effect>,
    intensity: f32,
    stress: f32,
    peak: f32,
    gain: f32,
    tail: f32,
}

impl Default for Processor {
    fn default() -> Self {
        Self::new()
    }
}

impl Processor {
    pub fn new() -> Self {
        Self {
            shift: Shifter::new(),
            high_pass: Filter::high(65.),
            active: Colour::new(),
            retired: Colour::new(),
            effect: None,
            intensity: 0.,
            stress: 0.,
            peak: 0.09,
            gain: 1.,
            tail: 0.,
        }
    }

    /// Discard speech history, filter state and delayed taps on discontinuity.
    /// A mute must also invalidate device queues owned by the caller.
    pub fn reset(&mut self) {
        self.shift.reset();
        self.high_pass = Filter::high(65.);
        self.active.configure(Effect::Bypass);
        self.retired.configure(Effect::Bypass);
        self.effect = None;
        self.intensity = 0.;
        self.stress = 0.;
        self.peak = 0.09;
        self.gain = 1.;
        self.tail = 0.;
    }

    /// Native pitch shifter status. On failure shifted modes emit silence.
    pub fn healthy(&self) -> bool {
        self.shift.healthy()
    }

    fn prepare(&mut self, input: &Block, dst: &mut Block) {
        // A fixed input level prevents room noise rising in pauses. Do not
        // even ramp down from the previous effect's automatic gain.
        if self.effect == Some(Effect::Clean) {
            for (y, &x) in dst.iter_mut().zip(input) {
                *y = self.high_pass.run(safe_sample(x));
            }
            return;
        }
        let peak = input.iter().fold(0f32, |p, x| p.max(safe_sample(*x).abs()));
        self.peak = peak.max(self.peak * 0.92);
        let gain = (0.10 / self.peak.max(0.001)).clamp(1., 4.);
        for (i, (&x, y)) in input.iter().zip(dst).enumerate() {
            let current = self.gain + (gain - self.gain) * (i + 1) as f32 / 480.;
            *y = self.high_pass.run(safe_sample(x)) * current;
        }
        self.gain = gain;
    }

    /// Render one 10 ms block. Intensity affects the post-processing mix as in
    /// v2. Pitch and formants stay active at zero. Only explicit bypass returns
    /// unprocessed, in-range PCM with no colour, gain, limiter or hidden delay.
    pub fn process(&mut self, input: &Block, output: &mut Block, effect: Effect, intensity: f32) {
        let previous = self.effect.replace(effect);
        let changed = previous != Some(effect);
        if effect == Effect::Bypass {
            if changed {
                self.reset();
                self.effect = Some(effect);
            }
            for (y, &x) in output.iter_mut().zip(input) {
                *y = safe_sample(x);
            }
            return;
        }
        let intensity = if intensity.is_finite() {
            intensity.clamp(0., 1.)
        } else {
            1.
        };
        let shifted = effect.latency_samples() != 0;
        // Clear speech uses a different input filter and no automatic lift.
        // Discard the previous chain's delayed taps and gain at the boundary.
        let speech_switch = changed && (effect == Effect::Clean || previous == Some(Effect::Clean));
        if speech_switch {
            self.high_pass = Filter::high(if effect == Effect::Clean { 46. } else { 65. });
            self.gain = 1.;
            self.peak = 0.09;
        }
        let crossfade = previous.filter(|p| {
            changed
                && !speech_switch
                && *p != Effect::Bypass
                && p.latency_samples() == effect.latency_samples()
        });
        if changed {
            if previous.is_some_and(|p| p.latency_samples() != effect.latency_samples()) {
                self.shift.reset();
            }
            std::mem::swap(&mut self.active, &mut self.retired);
            self.active.configure(effect);
            self.stress = 0.;
        }
        let mut prepared = [0.; 480];
        self.prepare(input, &mut prepared);
        if shifted {
            let (mut pitch, formant) = effect.shifts();
            if effect == Effect::Trump {
                let power = prepared.iter().map(|x| x * x).sum::<f32>() / 480.;
                let target = (power.sqrt() * 14.).min(1.);
                let speed = if target > self.stress { 0.22 } else { 0.085 };
                self.stress += speed * (target - self.stress);
                pitch += (self.stress - 0.44) * 1.65 * intensity;
            }
            if !self.shift.shift(&prepared, output, pitch, formant) {
                output.fill(0.);
                self.tail = 0.;
                return;
            }
        } else {
            output.copy_from_slice(&prepared);
        }
        let first = if changed { intensity } else { self.intensity };
        for (i, y) in output.iter_mut().enumerate() {
            let t = (i + 1) as f32 / 480.;
            let strength = first + t * (intensity - first);
            let mut value = self.active.apply(effect, *y, strength);
            if let Some(old) = crossfade {
                let outgoing = self.retired.apply(old, *y, self.intensity);
                value = outgoing + t * (value - outgoing);
            }
            *y = safe_sample(if effect == Effect::Clean {
                speech_peak(value)
            } else {
                0.95 * (value / 0.95).tanh()
            });
            // Never mix dry speech into a shifted path. Bridge different
            // latencies with a short taper to/from silence instead.
            if changed && crossfade.is_none() && previous.is_some() && i < 96 {
                let ramp = (i + 1) as f32 / 96.;
                *y = self.tail * (1. - ramp) + *y * ramp;
            }
        }
        self.intensity = intensity;
        self.tail = output[479];
    }
}

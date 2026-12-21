use crate::{Block, filter::Filter};
use std::f32::consts::TAU;

/// Deterministic vowel-like pulses with changing pitch, breath and pauses.
/// No human recordings or language model. Used for route identification,
/// level and continuity checks, never for judging speech naturalness.
pub struct Fixture {
    block: usize,
    phase: f32,
    noise: u32,
    resonators: [Filter; 3],
}

impl Default for Fixture {
    fn default() -> Self {
        Self::new()
    }
}

impl Fixture {
    pub fn new() -> Self {
        Self {
            block: 0,
            phase: 0.,
            noise: 0x124b_6803,
            resonators: Self::vowel(0),
        }
    }

    fn vowel(index: usize) -> [Filter; 3] {
        let [a, b, c] = [
            [750., 1150., 2450.],
            [350., 2110., 2800.],
            [440., 870., 2300.],
            [560., 1790., 2520.],
        ][index];
        [
            Filter::band(a, 5.),
            Filter::band(b, 7.),
            Filter::band(c, 8.),
        ]
    }

    pub fn next_block(&mut self, output: &mut Block) {
        let syllable = self.block / 50;
        let offset = self.block % 50;
        if offset == 0 {
            self.resonators = Self::vowel(syllable);
        }
        let pitch = [127., 164., 113., 148.][syllable];
        for (i, y) in output.iter_mut().enumerate() {
            let t = (offset * 480 + i) as f32 / 24000.;
            let envelope = (t * 24.).min(1.) * ((0.9 - t) * 6.).clamp(0., 1.);
            self.phase = (self.phase + pitch * (1.12 - 0.22 * t) / 48000.).fract();
            self.noise = self.noise.wrapping_mul(1664525).wrapping_add(1013904223);
            let noise = (self.noise >> 8) as f32 / 8388608. - 1.;
            let burst = (1. - 10. * t).max(0.);
            let source = 2. * self.phase - 1. + noise * (0.02 + 0.5 * burst);
            let [a, b, c] = &mut self.resonators;
            let vowel = a.run(source) + 0.72 * b.run(source) + 0.5 * c.run(source);
            *y = (envelope * (0.32 * vowel + 0.055 * (TAU * self.phase).sin())).clamp(-0.35, 0.35);
        }
        self.block = (self.block + 1) % 200;
    }
}

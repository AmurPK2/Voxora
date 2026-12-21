//! Bounded input conditioning and vocal EQ. No dry PCM in the output path.
use voxora_core::{
    Block,
    filter::{Filter, cascade},
};

pub struct Channel {
    hp: Filter,
    presence: [Filter; 2],
    tone: [Filter; 4],
    noise: f32,
    gain: f32,
    hold: u8,
    gate: f32,
    level: f32,
    drive: f32,
}
impl Channel {
    pub fn new() -> Self {
        Self {
            hp: Filter::high(68.),
            presence: [Filter::bell(180., -3., 0.75), Filter::bell(2350., 3., 0.72)],
            tone: [
                Filter::bell(340., -2.1, 0.85),
                Filter::bell(1100., -0.6, 1.15),
                Filter::bell(2500., 1.2, 0.85),
                Filter::bell(7000., 1.6, 0.9),
            ],
            noise: 0.0004,
            gain: 1.6,
            hold: 0,
            gate: 0.,
            level: 0.037,
            drive: 1.65,
        }
    }
    pub fn prepare(&mut self, input: &Block) -> Block {
        let mut x = [0.; 480];
        let mut energy = 0.;
        for (dst, &sample) in x.iter_mut().zip(input) {
            *dst = self.hp.run(if sample.is_finite() {
                sample.clamp(-1., 1.)
            } else {
                0.
            });
            energy += *dst * *dst;
        }
        let level = (energy / 480.).sqrt();
        if level < self.noise || level < (1.8 * self.noise).max(0.00065) {
            self.noise += if level < self.noise { 0.07 } else { 0.012 } * (level - self.noise);
            self.noise = self.noise.clamp(0.000075, 0.0018);
        }
        let voiced = level > (1.85 * self.noise).max(0.0002);
        if voiced || self.hold > 0 && level > (1.38 * self.noise).max(0.00014) {
            self.hold = 23;
        } else {
            self.hold = self.hold.saturating_sub(1);
        }
        let start = self.gain;
        if voiced {
            let target = (0.043 / level.max(0.001)).clamp(0.45, 7.);
            self.gain += (target - start) * if target < start { 0.33 } else { 0.04 };
        }
        for (i, v) in x.iter_mut().enumerate() {
            let y = cascade(&mut self.presence, *v);
            let gain = start + (self.gain - start) * (i + 1) as f32 / 480.;
            *v = if self.hold == 0 {
                1e-10
            } else {
                (y * gain).clamp(-0.98, 0.98)
            };
        }
        x
    }
    pub fn finish(&mut self, out: &mut Block, clarity: f32) {
        let clarity = clarity.clamp(0., 1.);
        let rms = (out.iter().map(|v| v * v).sum::<f32>() / 480.).sqrt();
        // Slow speaker matching leaves consonants and expression intact.
        if self.hold > 0 && rms > 0.006 {
            self.level += (rms - self.level) * if rms > self.level { 0.09 } else { 0.012 };
        }
        let start = self.drive;
        self.drive += ((0.064 / self.level).clamp(0.8, 2.25) - start) * 0.12;
        let dest = if self.hold > 0 {
            1.
        } else {
            (self.gate - 0.10).max(0.)
        };
        for (i, y) in out.iter_mut().enumerate() {
            let t = (i + 1) as f32 / 480.;
            let level = (start + (self.drive - start) * t) * (self.gate + (dest - self.gate) * t);
            let wet = *y + clarity * (cascade(&mut self.tone, *y) - *y);
            *y = 0.97 * (wet * level / 0.97).tanh();
        }
        self.gate = dest;
    }
}

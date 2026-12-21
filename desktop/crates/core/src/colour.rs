use crate::{
    Effect::{self, *},
    filter::{Filter, RADIO, cascade},
};
use std::f32::consts::TAU;

fn blend(x: f32, target: f32, amount: f32) -> f32 {
    x + amount * (target - x)
}

/// Single delay line for the current effect. A change discards the entire
/// previous tail, including taps that the new preset would not normally read.
struct Delay {
    line: Box<[f32]>,
    cursor: usize,
}

impl Delay {
    fn new() -> Self {
        Self {
            line: vec![0.; 23 * 480].into_boxed_slice(),
            cursor: 0,
        }
    }

    fn tick(&mut self, input: f32, samples: f32, feedback: f32) -> f32 {
        let n = self.line.len();
        let a = (self.cursor + n - samples as usize) % n;
        let b = (a + n - 1) % n;
        let tap = blend(self.line[a], self.line[b], samples.fract());
        self.line[self.cursor] = input + feedback * tap;
        self.cursor = (self.cursor + 1) % n;
        tap
    }
}

struct Band {
    analysis: Filter,
    synthesis: Filter,
    envelope: f32,
}

struct Vocoder {
    bands: [Band; 12],
    phase: [f32; 3],
}

impl Vocoder {
    fn new() -> Self {
        let bands = [
            125., 180., 260., 370., 530., 750., 1060., 1500., 2120., 3000., 4250., 6000.,
        ];
        Self {
            bands: bands.map(|freq| {
                let band = Filter::band(freq, 2.8);
                Band {
                    analysis: band,
                    synthesis: band,
                    envelope: 0.,
                }
            }),
            phase: [0.; 3],
        }
    }

    fn run(&mut self, x: f32) -> f32 {
        let mut carrier = 0.;
        for (phase, hz) in self.phase.iter_mut().zip([110., 164.81, 220.]) {
            *phase = (*phase + hz / 48000.).fract();
            carrier += 2. * *phase - 1.;
        }
        let mut result = 0.;
        for band in &mut self.bands {
            let level = band.analysis.run(x).abs();
            let rate = if level > band.envelope { 0.012 } else { 0.0012 };
            band.envelope = blend(band.envelope, level, rate);
            result += band.synthesis.run(carrier) * band.envelope;
        }
        result * 1.8
    }
}

pub struct Colour {
    eq: [Filter; 5],
    delay: Delay,
    vocoder: Vocoder,
    phase: f32,
    level: f32,
}

impl Colour {
    pub fn new() -> Self {
        Self {
            eq: [Filter::IDENTITY; 5],
            delay: Delay::new(),
            vocoder: Vocoder::new(),
            phase: 0.,
            level: 0.,
        }
    }

    pub fn configure(&mut self, effect: Effect) {
        self.delay.line.fill(0.);
        self.delay.cursor = 0;
        self.vocoder = Vocoder::new();
        self.phase = 0.;
        self.level = 0.;
        self.eq.fill(Filter::IDENTITY);
        let bell = Filter::bell;
        let low = Filter::low;
        let high = Filter::high;
        let eq: &[Filter] = match effect {
            Feminine | Bright => &[
                bell(340., -3.3, 0.74),
                bell(2840., 2.2, 0.8),
                bell(7800., -2.4, 1.2),
            ],
            Trump => &[
                bell(245., 2.2, 0.9),
                bell(510., -2.4, 1.1),
                bell(1050., 4.7, 1.8),
                bell(2150., 2.3, 1.05),
                bell(5900., -3.2, 0.78),
            ],
            Chipmunk => &[low(2300.)],
            Deep | Monster => &[low(350.)],
            Radio | SpacePilot => &RADIO,
            Narrator => &[bell(190., 3.2, 0.8), bell(3100., -1.8, 0.9)],
            Conversational => &[bell(290., -3., 0.78), bell(3300., 4.5, 0.72)],
            Clean => &[bell(330., -2.8, 0.95)],
            RadioHost => &[
                bell(150., 3.7, 1.),
                bell(435., -3., 1.),
                bell(2750., 3.3, 1.),
            ],
            SoftStudio => &[high(5200.), bell(4700., -2.7, 0.7)],
            Announcer => &[high(105.), bell(2250., 5., 0.82), bell(6200., 1.7, 1.)],
            Telephone => &[high(510.), bell(1380., 6.5, 2.5), low(2810.)],
            Intercom => &[high(245.), bell(750., 7.5, 3.), low(4100.)],
            TinyCreature => &[high(210.), bell(3180., 3.4, 1.)],
            Giant => &[bell(115., 5., 0.87), low(2800.)],
            Bypass | Robot | Echo | Vocoder | SpectralDouble => &[],
        };
        self.eq[..eq.len()].copy_from_slice(eq);
    }

    fn oscillator(&mut self, hz: f32) -> f32 {
        let y = (self.phase * TAU).sin();
        self.phase = (self.phase + hz / 48000.).fract();
        y
    }

    fn compress(&mut self, x: f32, knee: f32, ratio: f32) -> f32 {
        let rate = if x.abs() > self.level { 0.009 } else { 0.00032 };
        self.level = blend(self.level, x.abs(), rate);
        let gain = knee / self.level.max(knee);
        x * blend(1., gain, ratio)
    }

    pub fn apply(&mut self, effect: Effect, x: f32, amount: f32) -> f32 {
        let eq = &mut self.eq;
        let wet = match effect {
            Bypass => x,
            Feminine | Bright => {
                let gain = if effect == Bright { 1.15 } else { 0.95 };
                blend(x, cascade(&mut eq[..3], x), gain)
            }
            Deep => x + 0.63 * eq[0].run(x),
            Monster | Robot => {
                let (y, hz, ratio) = if effect == Monster {
                    (x + amount * 0.63 * eq[0].run(x), 30., 0.48)
                } else {
                    (x, 75., 0.88)
                };
                let carrier = self.oscillator(hz);
                let warped = (5. * y).tanh() * 0.32 * carrier;
                let mixed = blend(y, warped, ratio * amount);
                if effect == Robot {
                    return mixed;
                }
                let echo = 0.4 * amount;
                return mixed + echo * self.delay.tick(mixed, 2880., echo);
            }
            Radio => 0.20 * (12. * cascade(&mut eq[..3], x)).tanh(),
            Echo => x + 0.65 * self.delay.tick(x, 11040., 0.65 * amount),
            Chipmunk => x + 0.7 * (x - eq[0].run(x)),
            Trump => 0.245 * ((4.2 * cascade(eq, x) + 0.11).tanh() - 0.11f32.tanh()),
            Narrator => {
                let y = cascade(&mut eq[..2], x);
                self.compress(y, 0.085, 0.55)
            }
            Conversational => cascade(&mut eq[..2], x),
            Clean => eq[0].run(x),
            RadioHost => {
                let y = cascade(&mut eq[..3], x);
                0.26 * (5. * self.compress(y, 0.075, 0.68)).tanh()
            }
            SoftStudio => {
                let hiss = eq[0].run(x);
                let reduced = self.compress(hiss, 0.012, 0.77);
                self.eq[1].run(x + reduced - hiss)
            }
            Announcer => {
                let y = cascade(&mut eq[..3], x);
                1.3 * self.compress(y, 0.056, 0.78)
            }
            Telephone => 2.15 * cascade(&mut eq[..3], x),
            Intercom => {
                let y = 0.23 * (7. * cascade(&mut eq[..3], x)).tanh();
                y + 0.25 * self.delay.tick(y, 1968., 0.)
            }
            TinyCreature => {
                let y = cascade(&mut eq[..2], x);
                let offset = 160. + 27. * self.oscillator(8.);
                self.delay.tick(y, offset, 0.)
            }
            Giant => {
                let y = cascade(&mut eq[..2], x);
                0.85 * y + 0.33 * self.delay.tick(y, 7152., 0.47)
            }
            SpectralDouble => {
                let offset = 1020. + 270. * self.oscillator(0.73);
                0.78 * x + 0.56 * self.delay.tick(x, offset, 0.12)
            }
            Vocoder => self.vocoder.run(x),
            SpacePilot => {
                let y = 0.24 * (8. * cascade(&mut eq[..3], x)).tanh();
                let modulated = y * (0.68 + 0.62 * self.oscillator(47.));
                modulated + 0.25 * self.delay.tick(modulated, 610., -0.34)
            }
        };
        blend(x, wet, amount)
    }
}

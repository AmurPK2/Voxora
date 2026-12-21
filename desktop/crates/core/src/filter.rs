use std::f64::consts::{FRAC_1_SQRT_2, TAU};

// Normalized biquad in transposed direct form II, matching legacy sosfilt.
#[derive(Clone, Copy)]
pub struct Filter {
    coefficients: [f32; 5],
    z1: f32,
    z2: f32,
}

impl Filter {
    pub const IDENTITY: Self = Self::new([1., 0., 0., 0., 0.]);
    pub(crate) const fn new(coefficients: [f32; 5]) -> Self {
        Self {
            coefficients,
            z1: 0.,
            z2: 0.,
        }
    }

    pub fn run(&mut self, x: f32) -> f32 {
        let [b0, b1, b2, a1, a2] = self.coefficients;
        let y = b0 * x + self.z1;
        self.z1 = b1 * x - a1 * y + self.z2;
        self.z2 = b2 * x - a2 * y;
        y
    }

    fn section(freq: f64, q: f64, gain: f64, coeff: impl FnOnce(f64, f64) -> [f64; 3]) -> Self {
        let (sin, cos) = (TAU * freq / 48000.).sin_cos();
        let alpha = sin / (2. * q);
        let a0 = 1. + alpha / gain;
        let [b0, b1, b2] = coeff(cos, alpha);
        Self::new([b0, b1, b2, -2. * cos, 1. - alpha / gain].map(|v| (v / a0) as f32))
    }

    pub fn bell(freq: f64, db: f64, q: f64) -> Self {
        let gain = 10f64.powf(db / 40.);
        Self::section(freq, q, gain, |c, a| {
            [1. + a * gain, -2. * c, 1. - a * gain]
        })
    }

    pub fn low(freq: f64) -> Self {
        Self::section(freq, FRAC_1_SQRT_2, 1., |c, _| {
            [(1. - c) / 2., 1. - c, (1. - c) / 2.]
        })
    }

    pub fn high(freq: f64) -> Self {
        Self::section(freq, FRAC_1_SQRT_2, 1., |c, _| {
            [(1. + c) / 2., -1. - c, (1. + c) / 2.]
        })
    }

    pub fn band(freq: f64, q: f64) -> Self {
        Self::section(freq, q, 1., |_, a| [a, 0., -a])
    }
}

// Fixed sections from effects.py butter(3, [380, 3400], fs=48000,
// btype='bandpass', output='sos'). Keep section order for f32 parity.
pub const RADIO: [Filter; 3] = [
    Filter::new([0.005395535, 0.01079107, 0.005395535, -1.5525538, 0.70669955]),
    Filter::new([1., 0., -1., -1.6476332, 0.6662869]),
    Filter::new([1., -2., 1., -1.9554628, 0.9580846]),
];

pub fn cascade(filters: &mut [Filter], x: f32) -> f32 {
    filters.iter_mut().fold(x, |y, filter| filter.run(y))
}

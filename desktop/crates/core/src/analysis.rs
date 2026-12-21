//! Analysis of explicitly supplied samples. No device handles or file I/O.
use crate::filter::{Filter, cascade};
use realfft::{RealFftPlanner, num_complex::Complex32};
use serde::Serialize;
use std::f32::consts::TAU;

const RATE: usize = 48000;
const WIDTH: usize = RATE / 20;
const STEP: usize = RATE / 50;
const SHORT: &str = "Read for longer with short pauses. Include at least six seconds of speech.";
const QUIET: &str = "Too quiet. Check the microphone and speak a little closer.";
const NOISY: &str = "High background level. Use a quieter room and pause between lines.";
const CLIPPING: &str = "Clipping detected. Lower the microphone gain and record again.";

/// Aggregate estimates only. Percentages are 0–100, pitch confidence is the
/// median normalized autocorrelation of retained frames, not a probability.
#[derive(Debug, Serialize)]
pub struct Analysis {
    pub hz: f32,
    pub low_hz: f32,
    pub high_hz: f32,
    pub range_st: f32,
    pub pitch_confidence: f32,
    pub rms_db: f32,
    pub peak_db: f32,
    pub dynamics_db: f32,
    pub noise_db: f32,
    pub snr_db: f32,
    pub clip_pct: f32,
    pub chest_db: f32,
    pub presence_db: f32,
    pub sibilance_db: f32,
    pub resonance_hz: f32,
    pub consonant_pct: f32,
    pub pause_pct: f32,
    pub voiced_s: f32,
    pub duration_s: f32,
}

fn percentile(values: impl Iterator<Item = f32>, p: f32) -> f32 {
    let mut data: Vec<_> = values.collect();
    data.sort_unstable_by(f32::total_cmp);
    let index = p * (data.len() - 1) as f32;
    let a = data[index.floor() as usize];
    let b = data[index.ceil() as usize];
    a + (b - a) * index.fract()
}

#[derive(Default, Clone, Copy)]
struct Pitch {
    hz: f32,
    strength: f32,
}

/// 50 ms at 6 kHz after low-pass filtering. Select the earliest strong
/// local maximum. A dominant second harmonic can mask a weak fundamental.
fn pitch(samples: &[f32]) -> Pitch {
    let mean = samples.iter().sum::<f32>() / samples.len() as f32;
    let centered: [f32; WIDTH / 8] = std::array::from_fn(|i| samples[i] - mean);
    let mut acf = [0.; 94];
    for (lag, score) in acf.iter_mut().enumerate().skip(12) {
        let mut dot = 0.;
        let mut energy = 1e-15;
        for (a, b) in centered.iter().zip(&centered[lag..]) {
            dot += a * b;
            energy += a * a + b * b;
        }
        *score = 2. * dot / energy;
    }
    let local = (13..=92).filter(|&i| acf[i] > acf[i - 1] && acf[i] >= acf[i + 1]);
    let best = local.clone().map(|i| acf[i]).fold(0., f32::max);
    if best < 0.45 {
        return Pitch::default();
    }
    let mut k = local.clone().find(|&i| acf[i] >= best * 0.90).unwrap();
    if let Some(double) = local
        .into_iter()
        .find(|&i| i.abs_diff(k * 2) <= 2 && acf[i] > acf[k] + 0.035)
    {
        k = double;
    }
    let (a, b, c) = (acf[k - 1], acf[k], acf[k + 1]);
    let correction = 0.5 * (a - c) / ((a - b) + (c - b));
    let hz = 6000. / (k as f32 + correction);
    if !(65.0..=450.).contains(&hz) {
        return Pitch::default();
    }
    Pitch {
        hz,
        strength: b.min(1.),
    }
}

/// Five-second preview calibration. Keep only one decimated 50 ms window
/// and up to 100 reliable fundamental-frequency estimates, all inline.
pub struct PitchTracker {
    low: [Filter; 3],
    window: [f32; WIDTH / 8],
    filled: usize,
    votes: [f32; 100],
    count: usize,
}

impl Default for PitchTracker {
    fn default() -> Self {
        Self {
            low: [Filter::low(2100.); 3],
            window: [0.; WIDTH / 8],
            filled: 0,
            votes: [0.; 100],
            count: 0,
        }
    }
}

impl PitchTracker {
    pub fn reset(&mut self) {
        *self = Self::default();
    }
    pub fn push(&mut self, mono: &crate::Block) {
        for chunk in mono.as_chunks::<8>().0 {
            let mut reduced = 0.;
            for &x in chunk {
                reduced = cascade(&mut self.low, crate::safe_sample(x));
            }
            self.window[self.filled] = reduced;
            self.filled += 1;
        }
        if self.filled == self.window.len() {
            let energy = self.window.iter().map(|s| s * s).sum::<f32>();
            if energy > 0.001_f32.powi(2) * self.filled as f32 && self.count < self.votes.len() {
                let p = pitch(&self.window);
                if p.strength >= 0.62 && (75.0..=300.0).contains(&p.hz) {
                    self.votes[self.count] = p.hz;
                    self.count += 1;
                }
            }
            self.filled = 0;
            self.window.fill(0.);
        }
    }
    pub fn estimate(&self) -> Option<f32> {
        // Discard short takes and unstable octave jumps. A suggestion always
        // requires a separate confirmation before retuning the live model.
        if self.count < 24 {
            return None;
        }
        let mut votes = self.votes;
        let valid = &mut votes[..self.count];
        valid.sort_unstable_by(f32::total_cmp);
        let median = valid[self.count / 2];
        let consistent = valid
            .iter()
            .filter(|&&hz| (median / 1.35..=median * 1.35).contains(&hz))
            .count();
        (consistent * 3 >= self.count * 2).then(|| median.round())
    }
}

fn voiced_frames(pitches: &[Pitch]) -> Result<Vec<usize>, String> {
    let mut anchor = None;
    for cutoff in [0.60, 0.55, 0.50, 0.45] {
        let good = |i: usize| pitches.get(i).is_some_and(|p| p.strength >= cutoff);
        let mut candidates: Vec<_> = (0..pitches.len())
            .filter(|&i| good(i) && (good(i.wrapping_sub(1)) || good(i + 1)))
            .collect();
        if candidates.len() < 75 {
            break;
        }
        let center = percentile(candidates.iter().map(|&i| pitches[i].hz), 0.5);
        candidates.retain(|&i| (center / 1.75..=center * 1.75).contains(&pitches[i].hz));
        if candidates.len() < 75 {
            break;
        }
        let hz = percentile(candidates.iter().map(|&i| pitches[i].hz), 0.5);
        let reference = *anchor.get_or_insert(hz);
        if candidates.len() >= 200 && (hz / reference - 1.).abs() <= 0.08 {
            return Ok(candidates);
        }
    }
    Err("Too little reliable pitch. Read several full sentences at a steady distance.".into())
}

#[derive(Default)]
struct Bands {
    bass: f32,
    mid: f32,
    presence: f32,
    hiss: f32,
    centroid: f32,
}

fn spectrum(bins: &[Complex32]) -> Bands {
    // The 2400-sample transform at 48 kHz has exactly 20 Hz bin spacing.
    let db = |lo: usize, hi: usize| {
        let energy = bins[lo / 20..hi / 20]
            .iter()
            .map(|z| z.norm_sqr())
            .sum::<f32>();
        10. * energy.max(1e-12).log10()
    };
    let mut weight = 0.;
    let mut weighted = 0.;
    for (i, z) in bins.iter().enumerate().take(3000 / 20).skip(280 / 20) {
        let f = (i * 20) as f32;
        let w = f * f * z.norm_sqr();
        weight += w;
        weighted += f * w;
    }
    Bands {
        bass: db(80, 400),
        mid: db(400, 1800),
        presence: db(1800, 4800),
        hiss: db(4800, 10000),
        centroid: weighted / weight.max(1e-12),
    }
}

/// Analyze 8–120 seconds of normalized, 48 kHz mono speech on a non-realtime
/// thread. The caller retains ownership of the take. No tuning is applied.
pub fn analyze(samples: &[f32]) -> Result<Analysis, String> {
    if samples.len() < RATE * 8 {
        return Err(SHORT.into());
    }
    if samples.len() > RATE * 120 {
        return Err("Choose a take up to two minutes.".into());
    }
    if samples.iter().any(|v| !v.is_finite()) {
        return Err("Invalid audio samples.".into());
    }
    let count = samples.len() as f32;
    let peak = samples.iter().fold(0f32, |p, v| p.max(v.abs()));
    let clip_pct = 100. * samples.iter().filter(|v| v.abs() >= 0.999).count() as f32 / count;
    if peak > 1.2 || clip_pct > 0.35 {
        return Err(CLIPPING.into());
    }
    if peak < 0.001 {
        return Err(QUIET.into());
    }

    let mut high = Filter::high(55.);
    let signal: Vec<_> = samples.iter().map(|&x| high.run(x)).collect();
    let levels: Vec<_> = signal
        .windows(WIDTH)
        .step_by(STEP)
        .map(|s| {
            let power = s.iter().map(|v| v * v).sum::<f32>() / WIDTH as f32;
            10. * power.max(1e-10).log10()
        })
        .collect();
    let noise_db = percentile(levels.iter().copied(), 0.08);
    let loud = percentile(levels.iter().copied(), 0.90);
    if loud < -49. {
        return Err(QUIET.into());
    }
    if loud - noise_db < 12. {
        return Err(NOISY.into());
    }
    let threshold = (-65f32).max(loud - 26.).max(noise_db + 6.);
    let active: Vec<_> = (0..levels.len())
        .filter(|&i| levels[i] > threshold)
        .collect();
    if active.len() < 300 {
        return Err(SHORT.into());
    }
    let proportion = active.len() as f32 / levels.len() as f32;
    if clip_pct > 0.35 * proportion {
        return Err(CLIPPING.into());
    }
    let level = |p| percentile(active.iter().map(|&i| levels[i]), p);
    let rms_db = level(0.5);
    let dynamics_db = level(0.90) - level(0.10);
    if rms_db < -50. {
        return Err(QUIET.into());
    }
    if rms_db - noise_db < 10. {
        return Err(NOISY.into());
    }

    let mut low = [Filter::low(2100.); 3];
    let mut reduced = Vec::with_capacity(signal.len().div_ceil(8));
    for (index, &x) in signal.iter().enumerate() {
        let filtered = cascade(&mut low, x);
        if index % 8 == 0 {
            reduced.push(filtered);
        }
    }
    let mut pitches = vec![Pitch::default(); levels.len()];
    for &i in &active {
        let offset = i * STEP / 8;
        pitches[i] = pitch(&reduced[offset..offset + WIDTH / 8]);
    }
    let voiced = voiced_frames(&pitches)?;
    let pitch_at = |p| percentile(voiced.iter().map(|&i| pitches[i].hz), p);
    let (low_hz, hz, high_hz) = (pitch_at(0.1), pitch_at(0.5), pitch_at(0.9));
    if !(66.0..=325.).contains(&hz) {
        return Err("Pitch outside the supported range. Read in your normal register.".into());
    }
    if high_hz / low_hz < 1.01 || dynamics_db < 3. {
        return Err("Too little variation. Use natural expression and pause between lines.".into());
    }

    let fft = RealFftPlanner::new().plan_fft_forward(WIDTH);
    let mut bins = fft.make_output_vec();
    let mut scratch = fft.make_scratch_vec();
    let mut buffer = fft.make_input_vec();
    let window: [f32; WIDTH] =
        std::array::from_fn(|i| 0.5 - 0.5 * (TAU * i as f32 / (WIDTH - 1) as f32).cos());
    let mut bands: Vec<_> = (0..levels.len()).map(|_| Bands::default()).collect();
    for &i in &active {
        for (j, v) in buffer.iter_mut().enumerate() {
            *v = signal[i * STEP + j] * window[j];
        }
        fft.process_with_scratch(&mut buffer, &mut bins, &mut scratch)
            .map_err(|e| e.to_string())?;
        bands[i] = spectrum(&bins);
    }
    let median = percentile(voiced.iter().map(|&i| levels[i]), 0.5);
    let vowels = voiced.iter().copied().filter(|&i| levels[i] >= median);
    let consonants = active
        .iter()
        .filter(|&&i| {
            let b = &bands[i];
            voiced.binary_search(&i).is_err() && b.hiss.max(b.presence) > b.bass.max(b.mid) - 6.
        })
        .count();
    Ok(Analysis {
        hz,
        low_hz,
        high_hz,
        range_st: 12. * (high_hz / low_hz).log2(),
        pitch_confidence: percentile(voiced.iter().map(|&i| pitches[i].strength), 0.5),
        rms_db,
        dynamics_db,
        noise_db,
        snr_db: rms_db - noise_db,
        clip_pct,
        peak_db: 20. * peak.log10(),
        chest_db: percentile(vowels.clone().map(|i| bands[i].bass - bands[i].mid), 0.5),
        presence_db: percentile(
            vowels.clone().map(|i| bands[i].presence - bands[i].mid),
            0.5,
        ),
        sibilance_db: percentile(active.iter().map(|&i| bands[i].hiss), 0.90)
            - percentile(vowels.clone().map(|i| bands[i].mid), 0.5),
        resonance_hz: percentile(vowels.map(|i| bands[i].centroid), 0.5),
        consonant_pct: 100. * consonants as f32 / active.len() as f32,
        pause_pct: 100. * (1. - proportion),
        voiced_s: voiced.len() as f32 / 50.,
        duration_s: count / RATE as f32,
    })
}

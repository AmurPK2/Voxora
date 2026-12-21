//! Offline model probe. Set VOXORA_24_ROOT to the verified 2.4 installation.
//! cargo run --release -p voxora-ai --example benchmark -- all 4
//! No audio devices, recorded speech, playback, routing or file output.
use std::{env, f64::consts::TAU, path::Path, time::Instant};
use voxora_ai::{Renderer, VOICES, Voice, find};

const RATE: usize = 48_000;
const BASE_HZ: f32 = 110.;
const CLARITY: f32 = 0.8;
const USAGE: &str = "Use benchmark [ai:skye|all] [seconds from 1 to 60] with VOXORA_24_ROOT set.";

/// A deterministic analogue of tests/latency_probe.py. Change vowel formants,
/// syllable lengths, level and pauses, with a subtle continuous pitch wobble.
fn pulses(seconds: usize) -> Vec<f32> {
    let mut seed = 21u32;
    let mut random = || {
        seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
        f64::from(seed) / f64::from(u32::MAX)
    };
    let mut samples = vec![0f32; seconds * RATE];
    let mut start = RATE / 5;
    let mut syllable = 0;
    let mut phase = 0.;
    while start < samples.len() - RATE / 3 {
        let (a, b, c) = [
            (620., 1150., 2450.),
            (430., 1870., 2600.),
            (510., 965., 2350.),
        ][syllable % 3];
        let harmonics: [f64; 45] = std::array::from_fn(|i| {
            let k = (i + 1) as f64;
            let formant =
                |center: f64, width: f64| (-0.5 * ((110. * k - center) / width).powi(2)).exp();
            0.25 / k + 0.18 * formant(a, 110.) + 0.13 * formant(b, 95.) + 0.045 * formant(c, 180.)
        });
        let width = ((0.11 + random() * 0.13) * RATE as f64) as usize;
        let level = 0.65 + 0.35 * random();
        for (i, x) in samples[start..start + width].iter_mut().enumerate() {
            let t = (start + i) as f64 / RATE as f64;
            phase += TAU * (110. + 5. * (TAU * 2.1 * t).sin()) / RATE as f64;
            let envelope = (i as f64 / 672.).min((width - i) as f64 / 1152.).min(1.);
            let voice = harmonics
                .iter()
                .enumerate()
                .map(|(n, amp)| amp * ((n + 1) as f64 * phase).sin())
                .sum::<f64>();
            *x = (level * envelope * voice) as f32;
        }
        start += width + ((0.045 + random() * 0.115) * RATE as f64) as usize;
        syllable += 1;
    }
    let peak = samples.iter().fold(0f32, |m, x| m.max(x.abs()));
    for x in &mut samples {
        *x *= 0.15 / peak;
    }
    samples
}

fn rms(signal: &[f32]) -> f32 {
    (signal.iter().map(|&x| f64::from(x).powi(2)).sum::<f64>() / signal.len() as f64).sqrt() as f32
}

/// Correlate 5 ms RMS envelopes at offsets up to 250 ms. The estimate
/// includes attack/release changes introduced by the voice processor.
fn lag(input: &[f32], output: &[f32]) -> (usize, f32) {
    let envelope = |samples: &[f32]| {
        let mut values: Vec<_> = samples
            .as_chunks::<240>()
            .0
            .iter()
            .map(|s| rms(s))
            .collect();
        let mean = values.iter().sum::<f32>() / values.len() as f32;
        for v in &mut values {
            *v -= mean;
        }
        values
    };
    let (a, b) = (envelope(input), envelope(output));
    let scale = (rms(&a) * rms(&b) * a.len() as f32).max(1e-12);
    (0..=50)
        .map(|offset| {
            let cov = a.iter().zip(&b[offset..]).map(|(x, y)| x * y).sum::<f32>();
            (offset * 5, cov / scale)
        })
        .max_by(|a, b| a.1.total_cmp(&b.1))
        .unwrap()
}

/// Short-take counterpart of engine.py::speech_pitch. Estimate pitch from
/// normalized autocorrelation of 50 ms frames at 6 kHz. Skip quiet frames.
fn pitch(samples: &[f32]) -> Option<f32> {
    let reduced: Vec<_> = samples
        .as_chunks::<8>()
        .0
        .iter()
        .map(|s| s.iter().sum::<f32>() / 8.)
        .collect();
    let floor = (rms(&reduced) * 0.20).max(0.0001);
    let mut hz = Vec::new();
    for frame in reduced.windows(300).step_by(60) {
        if rms(frame) < floor {
            continue;
        }
        let mean = frame.iter().sum::<f32>() / 300.;
        let x: [f32; 300] = std::array::from_fn(|i| frame[i] - mean);
        let mut scores = [0.; 94];
        for (i, score) in scores.iter_mut().enumerate().skip(17) {
            let (mut cross, mut power) = (0., 1e-12);
            for (a, b) in x.iter().zip(&x[i..]) {
                cross += a * b;
                power += a * a + b * b;
            }
            *score = 2. * cross / power;
        }
        let peaks = (18..=92).filter(|&k| scores[k] > scores[k - 1] && scores[k] >= scores[k + 1]);
        let top = peaks.clone().map(|k| scores[k]).fold(0., f32::max);
        if top < 0.55 {
            continue;
        }
        let Some(mut k) = peaks.clone().find(|&k| scores[k] >= top * 0.9) else {
            continue;
        };
        // Avoid taking a strong second harmonic for the fundamental.
        if let Some(double) = peaks
            .into_iter()
            .find(|&j| j.abs_diff(2 * k) <= 2 && scores[j] > scores[k] + 0.035)
        {
            k = double;
        }
        let (a, b, c) = (scores[k - 1], scores[k], scores[k + 1]);
        let lag = k as f32 + 0.5 * (a - c) / ((a - b) + (c - b));
        hz.push(6000. / lag);
    }
    hz.sort_unstable_by(f32::total_cmp);
    (hz.len() >= 20).then(|| hz[hz.len() / 2])
}

fn benchmark(root: &Path, voice: Voice, input: &[f32], input_hz: f32) -> Result<(), String> {
    let start = Instant::now();
    let mut renderer = Renderer::prepare(root, voice.id, BASE_HZ)?;
    let startup = start.elapsed().as_secs_f64() * 1000.;
    let mut output = vec![0.; input.len()];
    let mut times = Vec::with_capacity(input.len() / 480);
    for (x, y) in input
        .as_chunks::<480>()
        .0
        .iter()
        .zip(output.as_chunks_mut::<480>().0)
    {
        let start = Instant::now();
        renderer.process(x, y, CLARITY)?;
        times.push(start.elapsed().as_secs_f64() * 1000.);
        if !y.iter().all(|v| v.is_finite()) {
            return Err("Nonfinite output".into());
        }
    }
    times.sort_unstable_by(f64::total_cmp);
    let n = times.len();
    let percentile = |p: usize| times[(p * n).div_ceil(100) - 1];
    let misses = times.iter().filter(|&&v| v >= 10.).count();
    let rtf = times.iter().sum::<f64>() / (10. * n as f64);
    let peak = output.iter().fold(0f32, |m, x| m.max(x.abs()));
    let clips = output.iter().filter(|x| x.abs() >= 1.).count();
    let level = rms(&output);
    let (delay, corr) = lag(input, &output);
    let hz = pitch(&output);
    let dry = hz.is_some_and(|f| (f - input_hz).abs() < 12.);
    let error = hz.map(|f| f - voice.target_hz);
    let shown = |x: Option<f32>| x.map_or_else(|| "n/a".to_owned(), |v| format!("{v:.1}"));
    println!(
        "{} startup_ms={startup:.1} p50={:.3} p95={:.3} p99={:.3} max={:.3} misses={misses}/{n} rtf={rtf:.3} lag_ms~{delay} corr={corr:.3} F0={} target={} error={} dry_pitch={dry} rms={level:.4} peak={peak:.4} clips={clips}",
        voice.id,
        percentile(50),
        percentile(95),
        percentile(99),
        times[n - 1],
        shown(hz),
        voice.target_hz,
        shown(error),
    );
    if level < 0.0003 || clips > 0 || corr < 0.55 || dry || !error.is_some_and(|e| e.abs() < 25.) {
        return Err("Signal check failed. Review level, lag correlation and pitch.".into());
    }
    Ok(())
}

fn main() -> Result<(), String> {
    let mut args = env::args().skip(1);
    let id = args.next().unwrap_or_else(|| "ai:skye".to_owned());
    let seconds = args
        .next()
        .as_deref()
        .unwrap_or("4")
        .parse::<usize>()
        .map_err(|_| USAGE)?;
    if args.next().is_some() || !(1..=60).contains(&seconds) || (id != "all" && find(&id).is_none())
    {
        return Err(USAGE.into());
    }
    let root = env::var_os("VOXORA_24_ROOT").ok_or(USAGE)?;
    let source = pulses(seconds);
    let input_hz = pitch(&source)
        .filter(|f| (f - BASE_HZ).abs() < 10.)
        .ok_or("Invalid synthetic source pitch.")?;
    println!(
        "Synthetic {seconds}s, input F0 {input_hz:.1} Hz, 48 kHz mono, clarity {CLARITY}. Startup includes verification and warmup."
    );
    println!(
        "Processor time in ms per 10 ms block. Offline misses count blocks taking >=10 ms. Envelope lag resolution 5 ms, excluding device, queue and call latency."
    );
    println!(
        "F0 near the input is a bypass warning. A pitch shift alone cannot disprove leakage or establish speaker quality."
    );
    let mut failed = 0;
    for &voice in VOICES.iter().filter(|v| id == "all" || v.id == id) {
        if let Err(e) = benchmark(Path::new(&root), voice, &source, input_hz) {
            eprintln!("{} failed. {e}", voice.id);
            failed += 1;
        }
    }
    if failed > 0 {
        return Err(format!("{failed} voice checks failed."));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fixture_and_lag_have_known_scale() {
        let signal = pulses(2);
        assert_eq!(signal, pulses(2));
        assert!((pitch(&signal).unwrap() - BASE_HZ).abs() < 4.);
        let mut delayed = vec![0.; signal.len()];
        delayed[1680..].copy_from_slice(&signal[..signal.len() - 1680]);
        let (ms, score) = lag(&signal, &delayed);
        assert_eq!(ms, 35);
        assert!(score > 0.95);
        assert!(pitch(&[0.; 4800]).is_none());
    }
}

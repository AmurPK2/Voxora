//! Offline port of the eight original synthesized sounds from soundboard.py.
//! No input files, downloads, playback, microphones or device callbacks.
use crate::filter::{Filter, cascade};
use std::f32::consts::{PI, TAU};

pub const PAD_NAMES: [&str; 8] = [
    "Bleep", "Drumroll", "Rimshot", "Level up", "Air horn", "Crickets", "Buzzer", "Chime",
];

const LENGTH_MS: [usize; 8] = [640, 1750, 1480, 950, 1050, 1600, 720, 1720];

fn tone(hz: f32, t: f32) -> f32 {
    (TAU * hz * t).sin()
}

fn add(clip: &mut [f32], start_ms: usize, duration_ms: usize, mut wave: impl FnMut(f32) -> f32) {
    let count = 48 * duration_ms;
    for (i, sample) in clip[48 * start_ms..].iter_mut().take(count).enumerate() {
        let attack = (i as f32 / 144.).min(1.);
        let release = ((count - i) as f32 / 864.).min(1.);
        *sample += attack * release * wave(i as f32 / 48000.);
    }
}

// Coefficients of soundboard.py's second-order Butterworth bandpasses,
// using the same 48 kHz clock. Each strike starts with clear filter state.
fn noise(seed: &mut u32, band: [f32; 5]) -> impl FnMut() -> f32 {
    let [b, a1, a2, a3, a4] = band;
    let mut filters = [
        Filter::new([b, 2. * b, b, a1, a2]),
        Filter::new([1., -2., 1., a3, a4]),
    ];
    move || {
        // Three independent uniform draws give unit variance and bounded peaks.
        let mut value = 0.;
        for _ in 0..3 {
            *seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            value += (*seed >> 8) as f32 / 8388608. - 1.;
        }
        cascade(&mut filters, value)
    }
}

fn level(clip: &mut [f32]) -> Result<(), String> {
    let mut high = Filter::high(35.);
    let last = clip.len() - 1;
    let mut peak = 0f32;
    for (i, sample) in clip.iter_mut().enumerate() {
        let fade = (i as f32 / 143.).min(1.) * ((last - i) as f32 / 575.).min(1.);
        *sample = high.run(*sample) * fade;
        if !sample.is_finite() {
            return Err("Invalid soundboard samples.".into());
        }
        peak = peak.max(sample.abs());
    }
    if peak < 0.0001 {
        return Err("Silent soundboard clip.".into());
    }
    // Match active 20 ms frames, excluding rests between bursts.
    let frames = clip
        .as_chunks::<960>()
        .0
        .iter()
        .map(|frame| frame.iter().map(|v| v * v).sum::<f32>() / 960.);
    let threshold = 0.005 * frames.clone().fold(0., f32::max);
    let (power, count) = frames
        .filter(|p| *p > threshold)
        .fold((0., 0usize), |(sum, n), p| (sum + p, n + 1));
    let rms = (power / count.max(1) as f32).sqrt();
    let gain = (0.68 / peak).min(0.13 / rms.max(1e-6));
    for sample in clip {
        *sample = (*sample * gain).clamp(-0.68, 0.68);
    }
    Ok(())
}

/// Synthesize a zero-based pad as mono 48 kHz f32. Allocates a new buffer.
/// Call once per pad during setup, outside the live worker and audio callbacks.
pub fn stock_clip(index: usize) -> Result<Vec<f32>, String> {
    let ms = *LENGTH_MS.get(index).ok_or("Unknown soundboard pad.")?;
    let mut clip = vec![0.; ms * 48];
    let mut seed = 7200 + index as u32;
    match index {
        0 => add(&mut clip, 0, ms, |t| tone(965., t)),
        1 => {
            for n in 0..25 {
                let mut snare = noise(
                    &mut seed,
                    [0.12820202, -0.74831903, 0.31891072, -1.8555757, 0.8675559],
                );
                let hz = 190. + 8. * (n % 2) as f32;
                add(&mut clip, 58 * n, 180, |t| {
                    (0.24 + n as f32 / 34.) * (-34. * t).exp() * (0.55 * tone(hz, t) + snare())
                });
            }
            let mut crash = noise(
                &mut seed,
                [0.14592606, -0.43033448, 0.37261212, -1.5330782, 0.67509586],
            );
            add(&mut clip, 1510, 240, |t| {
                (-16. * t).exp() * (tone(178., t) + crash())
            });
        }
        2 => {
            for (start, hz) in [(0, 152.), (155, 98.)] {
                let mut snare = noise(
                    &mut seed,
                    [0.0516304, -1.276, 0.55271626, -1.8239182, 0.8484031],
                );
                add(&mut clip, start, 300, |t| {
                    (-19. * t).exp() * (tone(hz, t) + 0.3 * snare())
                });
            }
            let mut hat = noise(
                &mut seed,
                [0.23764399, 0.3296925, 0.33755434, -1.2392519, 0.5361277],
            );
            add(&mut clip, 394, 1080, |t| {
                (-4.3 * t).exp() * (0.78 * hat() + 0.6 * tone(238., t) * (-30. * t).exp())
            });
        }
        3 | 7 => {
            let (notes, gap, length, decay): (&[f32], _, _, _) = if index == 3 {
                (&[523., 659., 784., 1047.], 104, 600, 8.)
            } else {
                (&[659., 988., 1318.], 178, 1360, 3.7)
            };
            for (n, &hz) in notes.iter().enumerate() {
                add(&mut clip, n * gap, length, |t| {
                    (tone(hz, t) + 0.21 * tone(2.006 * hz, t) * (-5. * t).exp())
                        * (-decay * t).exp()
                });
            }
        }
        4 => {
            for (start, duration) in [(0, 190), (265, 780)] {
                add(&mut clip, start, duration, |t| {
                    let fall = (t - duration as f32 / 1000. + 0.13).max(0.);
                    let bend = t - 0.015 * (1. - (-30. * t).exp()) - 0.065 * fall * fall;
                    let mut brass = 0.;
                    for hz in [349., 437., 522.] {
                        for h in 1..=6 {
                            brass += tone(hz * h as f32, bend) / h as f32;
                        }
                    }
                    brass
                });
            }
        }
        5 => {
            for burst in [0, 510, 1090] {
                for n in 0..5 {
                    add(&mut clip, burst + 51 * n, 42, |t| {
                        (PI * t / 0.042).sin().powi(2)
                            * tone(3830. - 11. * n as f32, t + 0.00018 * tone(64., t))
                    });
                }
            }
        }
        6 => {
            for start in [0, 380] {
                add(&mut clip, start, 310, |t| {
                    (3. * (tone(112., t) + 0.47 * tone(119., t))).tanh()
                });
            }
        }
        _ => unreachable!("index checked against the eight pad durations"),
    }
    level(&mut clip)?;
    Ok(clip)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_stock_pads_match_legacy_timing_and_levels() {
        for (i, name) in PAD_NAMES.iter().enumerate() {
            let clip = stock_clip(i).unwrap();
            assert_eq!(clip, stock_clip(i).unwrap(), "{name} is nondeterministic");
            assert_eq!(clip.len(), LENGTH_MS[i] * 48);
            assert!((2400..=960000).contains(&clip.len()));
            assert_eq!(clip[0], 0.);
            assert_eq!(clip[clip.len() - 1], 0.);
            assert!(clip.iter().all(|x| x.is_finite() && x.abs() <= 0.68));
            let rms = (clip.iter().map(|x| x * x).sum::<f32>() / clip.len() as f32).sqrt();
            assert!((0.02..0.15).contains(&rms), "{name} RMS {rms}");
        }
    }

    #[test]
    fn unassigned_pads_never_fall_back_to_another_clip() {
        assert!(stock_clip(8).is_err());
        assert!(stock_clip(usize::MAX).is_err());
    }
}

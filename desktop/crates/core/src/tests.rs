use super::*;
use std::{collections::HashSet, f32::consts::TAU};

#[test]
fn preview_calibration_uses_voiced_frames_and_discards_old_input() {
    let mut tracker = PitchTracker::default();
    for hz in [87., 113., 166., 239., 285.] {
        for i in 0..500 {
            let block = std::array::from_fn(|j| {
                let phase = TAU * hz * (i * 480 + j) as f32 / 48000.;
                if i % 50 < 35 {
                    0.07 * phase.sin() + 0.03 * (2. * phase).sin()
                } else {
                    0.
                }
            });
            tracker.push(&block);
        }
        assert!((tracker.estimate().unwrap() - hz).abs() <= 2.);
        tracker.reset();
        assert_eq!(tracker.estimate(), None);
    }
    for _ in 0..500 {
        tracker.push(&[0.; 480]);
    }
    assert_eq!(tracker.estimate(), None);
}

#[test]
fn names_and_ids_round_trip() {
    let mut ids = HashSet::new();
    let mut labels = HashSet::new();
    assert_eq!(Effect::ALL.len(), 23);
    for (i, &effect) in Effect::ALL.iter().enumerate() {
        assert_eq!(effect as usize, i);
        assert!(ids.insert(effect.id()));
        assert!(labels.insert(effect.name()));
        assert!(
            effect
                .id()
                .bytes()
                .all(|b| b == b'-' || b.is_ascii_lowercase())
        );
        assert_eq!(effect.to_string().parse::<Effect>(), Ok(effect));
    }
    assert!("".parse::<Effect>().is_err());
    assert!("unknown".parse::<Effect>().is_err());
    assert_eq!(Effect::Radio.latency_samples(), 0);
    assert_eq!(Effect::Clean.latency_samples(), 0);
    assert_eq!(Effect::Clean.shifts(), (0., 0.));
    assert_eq!(Effect::Feminine.latency_samples(), 2160);
}

#[test]
fn fixture_repeatable_and_bypass_transparent() {
    let (mut a, mut b) = (Fixture::new(), Fixture::new());
    let mut processor = Processor::new();
    let (mut x, mut y, mut z) = ([0.; 480], [0.; 480], [0.; 480]);
    for _ in 0..300 {
        a.next_block(&mut x);
        b.next_block(&mut y);
        assert_eq!(x, y);
        processor.process(&x, &mut z, Effect::Bypass, 0.);
        assert_eq!(x, z);
    }
}

#[test]
fn extreme_inputs_and_rapid_switches_never_overflow() {
    let mut processor = Processor::new();
    let mut output = [0.; 480];
    let mut extremes = [0.; 480];
    for chunk in extremes.as_chunks_mut::<6>().0 {
        chunk.copy_from_slice(&[
            0.,
            f32::MIN,
            f32::MAX,
            f32::INFINITY,
            f32::NEG_INFINITY,
            f32::NAN,
        ]);
    }
    for intensity in [f32::NAN, -2., 1., 5., f32::INFINITY] {
        for &effect in Effect::ALL {
            for _ in 0..10 {
                processor.process(&extremes, &mut output, effect, intensity);
                assert!(
                    output.iter().all(|x| x.is_finite() && x.abs() <= 1.),
                    "{effect}"
                );
                assert!(processor.healthy());
            }
        }
    }
}

#[test]
fn reset_drops_all_delayed_speech() {
    let mut processor = Processor::new();
    let mut fixture = Fixture::new();
    let (mut input, mut output) = ([0.; 480], [0.; 480]);
    for &effect in Effect::ALL {
        for _ in 0..30 {
            fixture.next_block(&mut input);
            processor.process(&input, &mut output, effect, 1.);
        }
        processor.reset();
        for _ in 0..35 {
            processor.process(&[0.; 480], &mut output, effect, 1.);
            assert!(output.iter().all(|v| v.abs() < 1e-6), "{effect}");
            assert!(processor.healthy());
        }
    }
}

fn rms(samples: &[f32]) -> f32 {
    (samples.iter().map(|x| x * x).sum::<f32>() / samples.len() as f32).sqrt()
}

// Measure steady-state input/output power over an integer number of cycles.
fn tone_gain(effect: Effect, intensity: f32, hz: f32, amplitude: f32) -> f32 {
    let mut processor = Processor::new();
    let mut output = [0.; 480];
    let mut power = [0f64; 2];
    for block in 0..140 {
        let input = std::array::from_fn(|i| {
            amplitude * (TAU * hz * (480 * block + i) as f32 / 48000.).sin()
        });
        processor.process(&input, &mut output, effect, intensity);
        if block >= 40 {
            for (&x, y) in input.iter().zip(output) {
                power[0] += f64::from(x).powi(2);
                power[1] += f64::from(y).powi(2);
            }
        }
    }
    (10. * (power[1] / power[0]).log10()) as f32
}

#[test]
fn clean_controls_low_mids_without_hollowing_low_voices_or_lifting_hiss() {
    for (hz, min, max) in [
        (25., -15., -9.),
        (74., -1.1, -0.35),
        (120., -0.8, -0.1),
        (330., -2.4, -2.0),
        (600., -1.25, -0.70),
        (1000., -0.45, -0.10),
        (3300., -0.10, 0.02),
        (6800., -0.05, 0.02),
        (9000., -0.05, 0.02),
    ] {
        let clean = tone_gain(Effect::Clean, 0.8, hz, 0.12);
        let bright = tone_gain(Effect::Conversational, 0.8, hz, 0.12);
        println!("{hz} Hz clear {clean:+.3} dB, bright conversation {bright:+.3} dB");
        assert!((min..=max).contains(&clean), "{hz} Hz: {clean:.3} dB");
    }
    let full = tone_gain(Effect::Clean, 1., 330., 0.12);
    assert!((full + 2.8).abs() < 0.05);
}

#[test]
fn clean_does_not_raise_quiet_background_or_pump_after_loud_words() {
    let mut processor = Processor::new();
    let quiet: Block = std::array::from_fn(|i| 0.0005 * (TAU * i as f32 / 48.).sin());
    let loud = quiet.map(|x| x * 1000.);
    let mut output = [0.; 480];
    for _ in 0..90 {
        processor.process(&quiet, &mut output, Effect::Conversational, 0.8);
    }
    let bright = 20. * (rms(&output) / rms(&quiet)).log10();
    for (i, input) in [&quiet, &loud, &quiet].into_iter().enumerate() {
        for block in 0..100 {
            processor.process(input, &mut output, Effect::Clean, 0.8);
            if block >= 10 {
                let gain = 20. * (rms(&output) / rms(input)).log10();
                if block == 99 {
                    println!(
                        "Clear speech segment {i}: {gain:+.3} dB, previous quiet lift {bright:+.3} dB"
                    );
                }
                assert!((-0.42..=-0.10).contains(&gain), "{i} {block} {gain}");
            }
        }
    }
}

#[test]
fn clean_limits_hot_peaks_without_delayed_taps_or_sibilant_boost() {
    let mut processor = Processor::new();
    let mut output = [0.; 480];
    let mut impulse = [0.; 480];
    impulse[0] = 1.;
    processor.process(&impulse, &mut output, Effect::Clean, 0.8);
    assert!((0.80..=0.89).contains(&output[0]));
    for block in 1..30 {
        processor.process(&[0.; 480], &mut output, Effect::Clean, 0.8);
        if block >= 5 {
            assert!(
                output.iter().all(|v| v.abs() < 1e-5),
                "tail at block {block}"
            );
        }
    }
    let mut random = 0x1b3d_9201u32;
    let mut high = Filter::high(5500.);
    let mut power = [0f64; 2];
    for block in 0..50 {
        let input = std::array::from_fn(|_| {
            random = random.wrapping_mul(1664525).wrapping_add(1013904223);
            let hiss = high.run((random as i32) as f32 / i32::MAX as f32);
            if block % 10 < 4 { hiss * 0.02 } else { 0. }
        });
        processor.process(&input, &mut output, Effect::Clean, 0.8);
        for (&x, y) in input.iter().zip(output) {
            power[0] += f64::from(x).powi(2);
            power[1] += f64::from(y).powi(2);
        }
    }
    let delta = 10. * (power[1] / power[0]).log10();
    println!("Sibilant burst energy change {delta:+.3} dB");
    assert!((-0.15..=0.01).contains(&delta));
}

#[test]
fn all_presets_are_audible_and_distinct_on_synthetic_fixture() {
    let mut renders: Vec<(Effect, Vec<f32>)> = Vec::new();
    for &effect in Effect::ALL {
        let mut processor = Processor::new();
        let mut fixture = Fixture::new();
        let (mut input, mut output) = ([0.; 480], [0.; 480]);
        let mut samples = Vec::with_capacity(96000);
        for _ in 0..200 {
            fixture.next_block(&mut input);
            processor.process(&input, &mut output, effect, 0.8);
            samples.extend_from_slice(&output);
        }
        let level = rms(&samples);
        let peak = samples.iter().fold(0f32, |peak, v| peak.max(v.abs()));
        println!("{effect} RMS {level:.4}, peak {peak:.4}");
        assert!((0.005..0.3).contains(&level), "{effect}");
        assert!(peak < 0.95 && processor.healthy());
        // Normalise first to catch presets differing only in scalar gain.
        for v in &mut samples {
            *v /= level;
        }
        for (other, signal) in &renders {
            let energy = signal
                .iter()
                .zip(&samples)
                .map(|(a, b)| (a - b).powi(2))
                .sum::<f32>()
                / samples.len() as f32;
            assert!(energy > 0.001, "indistinguishable {effect} / {other}");
        }
        renders.push((effect, samples));
    }
}

#[test]
fn fundamental_tracks_requested_shift() {
    for effect in [
        Effect::Feminine,
        Effect::Bright,
        Effect::Deep,
        Effect::Chipmunk,
    ] {
        let mut processor = Processor::new();
        let mut input = [0.; 480];
        let mut output = [0.; 480];
        let mut steady = Vec::with_capacity(48000);
        for block in 0..130 {
            for (i, y) in input.iter_mut().enumerate() {
                *y = 0.12 * (TAU * 140. * (i + block * 480) as f32 / 48000.).sin();
            }
            processor.process(&input, &mut output, effect, 0.8);
            if block >= 30 {
                steady.extend_from_slice(&output);
            }
        }
        let target = 140. * 2f32.powf(effect.shifts().0 / 12.);
        let hz = dominant_frequency(&mut steady);
        assert!(
            (hz - target).abs() < 2.5,
            "{effect} expected {target} Hz, found {hz} Hz"
        );
    }
}

fn dominant_frequency(signal: &mut [f32]) -> f32 {
    let fft = realfft::RealFftPlanner::new().plan_fft_forward(signal.len());
    let mut spectrum = fft.make_output_vec();
    fft.process(signal, &mut spectrum).unwrap();
    let bin = spectrum
        .iter()
        .enumerate()
        .max_by(|(_, a), (_, b)| a.norm_sqr().total_cmp(&b.norm_sqr()))
        .unwrap()
        .0;
    48000. * bin as f32 / signal.len() as f32
}

// Based on tests/voice_analysis_check.py. The louder second harmonic is a
// deliberate octave trap and the pitch bends independently of the envelope.
fn utterance(hz: f32) -> Vec<f32> {
    let mut phase = 0.;
    (0..48000 * 10)
        .map(|i| {
            let t = i as f32 / 48000.;
            phase = (phase + (TAU * hz / 48000.) * (1. + 0.1 * (TAU * 0.85 * t).sin())) % TAU;
            let tone = 0.2 * phase.sin() + (2. * phase).sin() + 0.18 * (5. * phase).sin();
            let envelope = 0.08 * (0.58 + 0.42 * (TAU * 3.2 * t).sin());
            if t % 3. < 2.4 { tone * envelope } else { 0. }
        })
        .collect()
}

#[test]
fn estimate_pitch_and_dynamics_from_paused_speech() {
    for center in [74., 115., 180., 260.] {
        let take = utterance(center);
        let a = analyze(&take).unwrap();
        println!("{center} Hz: {a:?}");
        assert!((a.hz / center - 1.).abs() < 0.03);
        assert!(a.low_hz < a.hz && a.hz < a.high_hz);
        assert!((2.0..4.0).contains(&a.range_st));
        assert!((0.6..=1.).contains(&a.pitch_confidence));
        assert!((12.0..25.0).contains(&a.pause_pct));
        assert!((6.0..9.0).contains(&a.voiced_s));
        assert!((280.0..3000.0).contains(&a.resonance_hz));
        assert!(a.snr_db > 10. && a.clip_pct == 0.);
    }
}

#[test]
fn invalid_takes_are_rejected() {
    assert!(analyze(&[]).is_err());
    let mut samples = vec![0.; 48000 * 8];
    assert!(analyze(&samples).unwrap_err().contains("quiet"));
    samples[480] = f32::NAN;
    assert!(analyze(&samples).unwrap_err().contains("Invalid"));
    samples.fill(1.);
    assert!(analyze(&samples).unwrap_err().contains("Clipping"));
    let mut seed = 42u32;
    for s in &mut samples {
        seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
        *s = 0.05 * (seed as i32 as f32 / i32::MAX as f32);
    }
    assert!(analyze(&samples).unwrap_err().contains("background"));
}

#[test]
fn fixture_has_enough_pitch_variation_for_analysis() {
    let mut fixture = Fixture::new();
    let mut take = vec![0.; 48000 * 12];
    for block in take.as_chunks_mut::<480>().0 {
        fixture.next_block(block);
    }
    let report = analyze(&take).unwrap();
    println!("Fixture: {report:?}");
    assert!((110.0..175.).contains(&report.hz));
}

#[test]
fn formant_shift_moves_the_dominant_harmonic_independently_of_pitch() {
    let dominant = |offset| {
        let mut shift = Shifter::new();
        let mut output = [0.; 480];
        let mut steady = Vec::with_capacity(48000);
        for block in 0..120 {
            let sample = |i| {
                let phase = TAU * 110. * (i + block * 480) as f32 / 48000.;
                (1..22)
                    .map(|k| {
                        let w = (k as f32 - 9.) / 2.5;
                        (k as f32 * phase).sin() * (0.008 + 0.05 * (-w * w).exp())
                    })
                    .sum()
            };
            assert!(shift.shift(&std::array::from_fn(sample), &mut output, 0., offset));
            if block >= 20 {
                steady.extend_from_slice(&output);
            }
        }
        dominant_frequency(&mut steady)
    };
    assert!(dominant(4.) > dominant(-4.));
}

//! Opt-in, separate client. Start the synthetic Radio sender first. Close calls
//! and stop other sources on the virtual cable. This reads only level windows,
//! stores no recording and never opens a default input or a playback stream.
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use rtrb::RingBuffer;
use std::{
    env,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    thread,
    time::{Duration, Instant},
};
use voxora_core::{Effect, Fixture, Processor};

const WINDOWS: usize = 600;
const PERIOD: usize = 200;

fn virtual_input(name: &str) -> bool {
    let name = name.to_lowercase().replace('–', "-");
    name.contains("hitpaw virtual audio")
        || name.contains("sonar - microphone")
        || name.starts_with("blackhole")
        || name == "voxora mic"
        || [
            "cable output",
            "cable-a output",
            "cable-b output",
            "cable-c output",
            "cable-d output",
        ]
        .iter()
        .any(|prefix| name.starts_with(prefix))
}

#[derive(Clone, Copy, Default)]
struct Level {
    left: f32,
    right: f32,
    difference: f32,
    peak: f32,
}

fn reference() -> Vec<f32> {
    let mut fixture = Fixture::new();
    let mut processor = Processor::new();
    let mut levels = Vec::new();
    for _ in 0..WINDOWS + PERIOD {
        let (mut source, mut radio) = ([0.; 480], [0.; 480]);
        fixture.next_block(&mut source);
        processor.process(&source, &mut radio, Effect::Radio, 0.8);
        levels.push((radio.iter().map(|x| x * x).sum::<f32>() / 480.).sqrt());
    }
    levels
}

/// The generated vowels repeat every two seconds. Offset is an alignment
/// modulo the repeating pattern, never an end-to-end latency measurement.
fn compare(observed: &[f32], reference: &[f32]) -> (f32, usize) {
    let mean = observed.iter().sum::<f32>() / observed.len() as f32;
    let energy = observed.iter().map(|v| (v - mean).powi(2)).sum::<f32>();
    let mut best = (0.0, observed.len());
    for offset in 0..PERIOD {
        let expected = &reference[offset..offset + observed.len()];
        let average = expected.iter().sum::<f32>() / expected.len() as f32;
        let scale = mean / average;
        let (mut covariance, mut variance, mut missing) = (0.0, 0.0, 0usize);
        for (&actual, &target) in observed.iter().zip(expected) {
            covariance += (actual - mean) * (target - average);
            variance += (target - average).powi(2);
            if target > average * 0.5 && actual < target * scale * 0.1 {
                missing += 1;
            }
        }
        let score = covariance / (energy * variance).sqrt().max(1e-12);
        if score > best.0 {
            best = (score, missing);
        }
    }
    best
}

fn capture(id: &str) -> Result<Vec<Level>, String> {
    let host = cpal::default_host();
    let device = host
        .devices()
        .map_err(|e| e.to_string())?
        .find(|dev| dev.supports_input() && dev.id().is_ok_and(|d| d.to_string() == id))
        .ok_or("Select the exact capture endpoint ID, not the sender's playback endpoint.")?;
    let description = device.description().map_err(|e| e.to_string())?;
    if !virtual_input(description.name()) {
        return Err("This probe only accepts known virtual microphone names.".into());
    }
    let format = device.default_input_config().map_err(|e| e.to_string())?;
    let channels = format.channels() as usize;
    let rate = format.sample_rate();
    if format.sample_format() != cpal::SampleFormat::F32
        || !(1..=2).contains(&channels)
        || !matches!(rate, 44_100 | 48_000 | 96_000)
    {
        return Err("The probe requires mono or stereo f32 at 44.1, 48 or 96 kHz.".into());
    }
    println!(
        "Reading RMS levels from {} via {} at {rate} Hz ({channels} ch) for six seconds.",
        description.name(),
        host.id().name()
    );
    let (mut tx, mut rx) = RingBuffer::<Level>::new(128);
    let fault = Arc::new(AtomicBool::new(false));
    let (overrun, errors) = (fault.clone(), fault.clone());
    let n = rate as usize / 100;
    let mut index = 0;
    let mut level = Level::default();
    let stream = device
        .build_input_stream(
            format.config(),
            move |data: &[f32], _| {
                for frame in data.chunks_exact(channels) {
                    let (l, r) = (frame[0], frame[channels - 1]);
                    level.left += l * l;
                    level.right += r * r;
                    level.difference += (l - r) * (l - r);
                    level.peak = level.peak.max(l.abs()).max(r.abs());
                    index += 1;
                    if index == n {
                        if tx.push(level).is_err() {
                            overrun.store(true, Ordering::Release);
                        }
                        index = 0;
                        level = Level::default();
                    }
                }
            },
            move |_| errors.store(true, Ordering::Release),
            None,
        )
        .map_err(|error| error.to_string())?;
    stream.play().map_err(|e| e.to_string())?;
    let start = Instant::now();
    let mut levels = Vec::with_capacity(WINDOWS);
    while levels.len() < WINDOWS {
        if fault.load(Ordering::Acquire) || start.elapsed() > Duration::from_secs(9) {
            return Err(
                "Virtual microphone stopped, overran, or did not deliver six seconds.".into(),
            );
        }
        if let Ok(mut level) = rx.pop() {
            level.left = (level.left / n as f32).sqrt();
            level.right = (level.right / n as f32).sqrt();
            level.difference = (level.difference / n as f32).sqrt();
            levels.push(level);
        } else {
            thread::sleep(Duration::from_millis(5));
        }
    }
    drop(stream);
    Ok(levels)
}

fn main() -> Result<(), String> {
    let args: Vec<_> = env::args().skip(1).collect();
    if args.len() != 2 || args[0] != "--verify" {
        return Err("Start voxora-cli live --send <playback-ID> --effect radio with NO --mic. Then use virtual_reader --verify <virtual-capture-ID>. Close calls and mute all other cable sources first.".into());
    }
    let levels = capture(&args[1])?;
    let expected = reference();
    let observed: Vec<_> = levels.iter().map(|l| l.left).collect();
    let (score, gaps) = compare(&observed, &expected);
    let peak = levels.iter().fold(0.0f32, |p, x| p.max(x.peak));
    let rms = |f: fn(&Level) -> f32| {
        (levels.iter().map(|x| f(x).powi(2)).sum::<f32>() / WINDOWS as f32).sqrt()
    };
    let (l, r, difference) = (rms(|v| v.left), rms(|v| v.right), rms(|v| v.difference));
    println!(
        "Radio fixture envelope correlation={score:.3}, suspect 10 ms gaps={gaps}, peak={peak:.4}, RMS L={l:.4} R={r:.4} difference={difference:.4}"
    );
    if !(0.001..1.0).contains(&peak) || !(score >= 0.8 && difference <= l * 0.1 && gaps == 0) {
        return Err(
            "Fixture check failed. Check routing, volume, other sources, and dropouts.".into(),
        );
    }
    println!(
        "Matched the local test signal. Delivery to a call and end-to-end delay remain unverified."
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_physical_mics() {
        assert!(!virtual_input("Microphone (Arctis Nova 7P)"));
        assert!(virtual_input("Microphone (HitPaw Virtual Audio)"));
        assert!(virtual_input("CABLE Output (VB-Audio Virtual Cable)"));
    }
    #[test]
    fn detects_fixture_at_unknown_phase_and_catches_dropouts() {
        let expected = reference();
        let mut levels: Vec<_> = expected[75..75 + WINDOWS]
            .iter()
            .map(|x| x * 0.31)
            .collect();
        let (score, gaps) = compare(&levels, &expected);
        assert!(score > 0.999 && gaps == 0);
        levels[0..100].fill(0.);
        assert!(compare(&levels, &expected).1 > 0);
        levels.fill(0.);
        assert_eq!(compare(&levels, &expected).0, 0.);

        // A second client does not know the sender's phase. Begin many
        // syllables later and straddle adjacent 10 ms output blocks.
        let mut source = Fixture::new();
        let mut processor = Processor::new();
        let (mut input, mut radio) = ([0.; 480], [0.; 480]);
        let mut prior = 0.;
        let mut shifted = Vec::new();
        for i in 0..(WINDOWS + 913) {
            source.next_block(&mut input);
            processor.process(&input, &mut radio, Effect::Radio, 0.8);
            let energy = |slice: &[f32]| slice.iter().map(|s| s * s).sum::<f32>();
            if i >= 913 {
                shifted.push(((prior + energy(&radio[..240])) / 480.).sqrt());
            }
            prior = energy(&radio[240..]);
        }
        let (score, gaps) = compare(&shifted, &expected);
        assert!(score > 0.8 && gaps == 0, "score={score}, gaps={gaps}");
    }
}

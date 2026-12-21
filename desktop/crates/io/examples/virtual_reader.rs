//! Opt-in, separate client. Start the synthetic sender first. Close calls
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

const PERIOD: usize = 200;
const USAGE: &str = "Start voxora-cli live --send <playback-ID> --effect <ID> with NO --mic. Then use virtual_reader --verify <virtual-capture-ID> [--effect <ID>] [--seconds 6..60]. Use the same effect at both ends. Defaults are radio and 6 seconds. Close calls and mute all other cable sources first.";

#[derive(Debug, PartialEq)]
struct Options<'a> {
    id: &'a str,
    effect: &'a str,
    seconds: usize,
}

fn parse(args: &[String]) -> Result<Options<'_>, String> {
    let [verify, id, options @ ..] = args else {
        return Err(USAGE.into());
    };
    if verify != "--verify"
        || id.trim().is_empty()
        || id.starts_with("--")
        || options.len() % 2 != 0
    {
        return Err(USAGE.into());
    }
    let mut effect = None;
    let mut seconds = None;
    for [flag, value] in options.as_chunks::<2>().0 {
        match flag.as_str() {
            "--effect" if effect.is_none() => {
                if voxora_ai::find(value).is_none() {
                    value.parse::<Effect>()?;
                }
                effect = Some(value.as_str());
            }
            "--seconds" if seconds.is_none() => {
                seconds = Some(
                    value
                        .parse::<usize>()
                        .ok()
                        .filter(|n| (6..=60).contains(n))
                        .ok_or("Choose a whole number of seconds from 6 through 60.")?,
                );
            }
            _ => return Err(USAGE.into()),
        }
    }
    Ok(Options {
        id,
        effect: effect.unwrap_or("radio"),
        seconds: seconds.unwrap_or(6),
    })
}

fn virtual_input(name: &str) -> bool {
    let name = name.to_lowercase().replace('–', "-");
    matches!(
        name.as_str(),
        "voxora mic" | "voxora.mic" | "hitpaw virtual audio" | "blackhole"
    ) || name.ends_with(" (hitpaw virtual audio)")
        || name.starts_with("steelseries sonar - microphone")
        || name.starts_with("blackhole ")
        || [
            "cable output",
            "cable-a output",
            "cable-b output",
            "cable-c output",
            "cable-d output",
        ]
        .iter()
        .any(|prefix| {
            name == *prefix
                || name
                    .strip_prefix(prefix)
                    .is_some_and(|s| s.starts_with(" (vb-audio "))
        })
}

fn known_virtual(description: &cpal::DeviceDescription) -> bool {
    // Decline hardware endpoints even when their display name was changed.
    // Some drivers do not report a transport, so require the known name and,
    // on WASAPI, check the independent interface name when available.
    if !virtual_input(description.name())
        || !matches!(
            description.interface_type(),
            cpal::InterfaceType::Virtual | cpal::InterfaceType::Unknown
        )
    {
        return false;
    }
    #[cfg(windows)]
    if let Some(driver) = description.driver() {
        let driver = driver.to_lowercase();
        return [
            "hitpaw virtual audio",
            "steelseries sonar",
            "vb-audio",
            "voxora mic",
        ]
        .iter()
        .any(|prefix| driver.starts_with(prefix));
    }
    true
}

#[derive(Clone, Copy, Default)]
struct Level {
    left: f32,
    right: f32,
    difference: f32,
    peak: f32,
}

fn reference(id: &str, windows: usize) -> Result<Vec<f32>, String> {
    let mut fixture = Fixture::new();
    let mut processor = Processor::new();
    let mut ai = if voxora_ai::find(id).is_some() {
        let root = voxora_ai::discover().ok_or("Set VOXORA_24_ROOT for AI verification.")?;
        Some(voxora_ai::Renderer::prepare(&root, id, 125.)?)
    } else {
        None
    };
    let effect = id.parse::<Effect>().ok();
    let mut levels = Vec::with_capacity(windows + PERIOD);
    // Discard a full cycle to warm the shifter, filters and delay taps.
    for i in 0..windows + PERIOD * 2 {
        let (mut source, mut output) = ([0.; 480], [0.; 480]);
        fixture.next_block(&mut source);
        if let Some(renderer) = &mut ai {
            renderer.process(&source, &mut output, 0.8)?;
        } else {
            let effect = effect.ok_or("Unknown reference effect")?;
            processor.process(&source, &mut output, effect, 0.8);
            if effect.latency_samples() > 0 && !processor.healthy() {
                return Err("The reference pitch shifter failed.".into());
            }
        }
        if i >= PERIOD {
            levels.push((output.iter().map(|x| x * x).sum::<f32>() / 480.).sqrt());
        }
    }
    Ok(levels)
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

fn capture(id: &str, seconds: usize) -> Result<(Vec<Level>, usize), String> {
    let host = cpal::default_host();
    let device = host
        .devices()
        .map_err(|e| e.to_string())?
        .find(|dev| dev.id().is_ok_and(|d| d.to_string() == id))
        .ok_or("Select the exact capture endpoint ID, not the sender's playback endpoint.")?;
    let description = device.description().map_err(|e| e.to_string())?;
    if !known_virtual(&description) || !device.supports_input() {
        return Err("This probe only accepts known virtual microphone endpoints.".into());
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
        "Reading RMS levels from {} via {} at {rate} Hz ({channels} ch) for {seconds} seconds.",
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
                    if !l.is_finite() || !r.is_finite() {
                        overrun.store(true, Ordering::Release);
                        return;
                    }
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
    let windows = seconds * 100;
    let mut levels = Vec::with_capacity(windows);
    while levels.len() < windows {
        if fault.load(Ordering::Acquire)
            || start.elapsed() > Duration::from_secs(seconds as u64 + 3)
        {
            return Err(format!(
                "The virtual microphone failed to deliver {seconds} seconds of valid levels."
            ));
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
    if fault.load(Ordering::Acquire) {
        return Err("The virtual input stream reported a capture error.".into());
    }
    Ok((levels, channels))
}

fn main() -> Result<(), String> {
    let args: Vec<_> = env::args().skip(1).collect();
    let Options {
        id,
        effect,
        seconds,
    } = parse(&args)?;
    let expected = reference(effect, seconds * 100)?;
    let (levels, channels) = capture(id, seconds)?;
    let observed: Vec<_> = levels.iter().map(|l| l.left).collect();
    let (score, gaps) = compare(&observed, &expected);
    let peak = levels.iter().fold(0.0f32, |p, x| p.max(x.peak));
    let rms = |f: fn(&Level) -> f32| {
        (levels.iter().map(|x| f(x).powi(2)).sum::<f32>() / levels.len() as f32).sqrt()
    };
    let (l, r, difference) = (rms(|v| v.left), rms(|v| v.right), rms(|v| v.difference));
    println!(
        "Reference effect={effect} intensity=0.8 duration={seconds}s, envelope correlation={score:.3}, suspect 10 ms gaps={gaps}, peak={peak:.4}"
    );
    if channels == 1 {
        println!("RMS mono={l:.4}");
    } else {
        println!("RMS L={l:.4} R={r:.4} difference={difference:.4}");
    }
    if !(0.001..1.0).contains(&peak) || !(score >= 0.8 && difference <= l * 0.1 && gaps == 0) {
        return Err(
            "Fixture check failed. Check routing, volume, other sources, and dropouts.".into(),
        );
    }
    println!(
        "Local level pattern matched. This does not verify effect identity, speech quality, delivery to a call or end-to-end delay."
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    const WINDOWS: usize = 600;

    #[test]
    fn requires_explicit_id_and_bounded_options() {
        let args = |text: &str| {
            text.split_whitespace()
                .map(String::from)
                .collect::<Vec<_>>()
        };
        assert_eq!(
            parse(&args("--verify cable")).unwrap(),
            Options {
                id: "cable",
                effect: "radio",
                seconds: 6
            }
        );
        assert_eq!(
            parse(&args("--verify cable --seconds 60 --effect clean")).unwrap(),
            Options {
                id: "cable",
                effect: "clean",
                seconds: 60
            }
        );
        for bad in [
            "",
            "--verify",
            "--effect clean",
            "--verify --effect",
            "--verify cable --effect invalid",
            "--verify cable --seconds 5",
            "--verify cable --seconds 61",
            "--verify cable --seconds 6.5",
            "--verify cable --mic physical",
            "--verify cable --effect clean --effect deep",
        ] {
            assert!(parse(&args(bad)).is_err(), "accepted {bad}");
        }
    }

    #[test]
    fn rejects_physical_mics() {
        assert!(!virtual_input("Microphone (Arctis Nova 7P)"));
        assert!(!virtual_input("CABLE Output (Arctis Nova 7P)"));
        assert!(!virtual_input("CABLE Input (VB-Audio Virtual Cable)"));
        assert!(virtual_input("Microphone (HitPaw Virtual Audio)"));
        assert!(virtual_input("CABLE Output (VB-Audio Virtual Cable)"));
        let renamed = cpal::DeviceDescriptionBuilder::new("Microphone (HitPaw Virtual Audio)")
            .interface_type(cpal::InterfaceType::Usb)
            .build();
        assert!(!known_virtual(&renamed));
        let cable = cpal::DeviceDescriptionBuilder::new("CABLE Output (VB-Audio Virtual Cable)")
            .interface_type(cpal::InterfaceType::Virtual)
            .driver("VB-Audio Virtual Cable")
            .build();
        assert!(known_virtual(&cable));
    }
    #[test]
    fn detects_fixture_at_unknown_phase_and_catches_dropouts() {
        let expected = reference("radio", WINDOWS).unwrap();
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

        verify_offset(Effect::Radio, WINDOWS);
    }

    #[test]
    fn clean_envelope_with_longer_window() {
        verify_offset(Effect::Clean, 1200);
    }

    #[test]
    fn shifted_speech_envelope() {
        verify_offset(Effect::Deep, WINDOWS);
    }

    fn verify_offset(effect: Effect, windows: usize) {
        let expected = reference(effect.id(), windows).unwrap();
        // A second client does not know the sender's phase. Begin many
        // syllables later and straddle adjacent 10 ms output blocks.
        let mut source = Fixture::new();
        let mut processor = Processor::new();
        let (mut input, mut output) = ([0.; 480], [0.; 480]);
        let mut prior = 0.;
        let mut shifted = Vec::new();
        for i in 0..(windows + 913) {
            source.next_block(&mut input);
            processor.process(&input, &mut output, effect, 0.8);
            let energy = |slice: &[f32]| slice.iter().map(|s| s * s).sum::<f32>();
            if i >= 913 {
                shifted.push(((prior + energy(&output[..240])) / 480.).sqrt());
            }
            prior = energy(&output[240..]);
        }
        let (score, gaps) = compare(&shifted, &expected);
        assert!(score > 0.8 && gaps == 0, "score={score}, gaps={gaps}");
        shifted[100..200].fill(0.);
        assert!(compare(&shifted, &expected).1 > 0);
    }
}

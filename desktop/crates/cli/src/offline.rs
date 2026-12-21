use hound::{SampleFormat, WavReader, WavSpec, WavWriter};
use std::{fs::OpenOptions, io::BufWriter, time::Instant};
use voxora_core::{Effect, Fixture, Processor};

const RATE: usize = 48_000;
const HOP: usize = 480;

fn source(seconds: usize) -> Vec<f32> {
    let mut fixture = Fixture::new();
    let mut samples = vec![0.0; seconds * RATE];
    for block in samples.as_chunks_mut::<HOP>().0 {
        fixture.next_block(block);
    }
    samples
}

fn read_wav(path: &str) -> Result<Vec<f32>, String> {
    let mut reader = WavReader::open(path).map_err(|e| e.to_string())?;
    let spec = reader.spec();
    if spec.sample_rate != RATE as u32
        || !(1..=2).contains(&spec.channels)
        || reader.duration() == 0
        || reader.duration() > 120 * RATE as u32
    {
        return Err("Expected a nonempty 48 kHz mono or stereo WAV up to 120 s".into());
    }
    let raw: Vec<f32> = match (spec.sample_format, spec.bits_per_sample) {
        (SampleFormat::Float, 32) => reader.samples::<f32>().collect::<Result<_, _>>(),
        (SampleFormat::Int, bits @ (8 | 16 | 24 | 32)) => {
            let divisor = 2_f32.powi(bits as i32 - 1);
            reader
                .samples::<i32>()
                .map(|v| v.map(|x| x as f32 / divisor))
                .collect::<Result<_, _>>()
        }
        _ => return Err("Unsupported WAV encoding".into()),
    }
    .map_err(|e| e.to_string())?;
    if raw.iter().any(|x| !x.is_finite()) {
        return Err("Non-finite WAV sample".into());
    }
    Ok(raw
        .chunks_exact(spec.channels as usize)
        .map(|ch| ch.iter().sum::<f32>() / spec.channels as f32)
        .collect())
}

pub fn analyze(path: Option<&str>) -> Result<(), String> {
    let samples = match path {
        Some(path) => read_wav(path)?,
        None => source(12),
    };
    let result = voxora_core::analyze(&samples)?;
    println!(
        "{}",
        serde_json::to_string_pretty(&result).map_err(|e| e.to_string())?
    );
    Ok(())
}

// Append silence to flush the native shifter. Trim that same nominal delay
// from the start to keep dry and wet files equal in duration for A/B.
fn process(samples: &[f32], effect: Effect) -> Vec<f32> {
    let mut processor = Processor::new();
    let delay = effect.latency_samples();
    let mut result = Vec::with_capacity(samples.len() + delay + HOP);
    for start in (0..samples.len() + delay).step_by(HOP) {
        let mut input = [0.0; HOP];
        let mut output = [0.0; HOP];
        let len = HOP.min(samples.len().saturating_sub(start));
        if len > 0 {
            input[..len].copy_from_slice(&samples[start..start + len]);
        }
        processor.process(&input, &mut output, effect, 0.8);
        result.extend_from_slice(&output);
    }
    result[delay..delay + samples.len()].to_vec()
}

pub fn render(effect: Effect, output: &str, input: Option<&str>) -> Result<(), String> {
    if !output.to_ascii_lowercase().ends_with(".wav") {
        return Err("Choose a new .wav file".into());
    }
    let samples = match input {
        Some(path) => read_wav(path)?,
        None => source(6),
    };
    let wet = process(&samples, effect);
    let file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(output)
        .map_err(|e| format!("Cannot create {output} ({e})"))?;
    let spec = WavSpec {
        channels: 1,
        sample_rate: RATE as u32,
        bits_per_sample: 16,
        sample_format: SampleFormat::Int,
    };
    let mut writer = WavWriter::new(BufWriter::new(file), spec).map_err(|e| e.to_string())?;
    for x in wet {
        writer
            .write_sample((x.clamp(-1., 1.) * 32767.).round() as i16)
            .map_err(|e| e.to_string())?;
    }
    writer.finalize().map_err(|e| e.to_string())?;
    println!(
        "Rendered {} mono samples @ 48 kHz with {} to {output}",
        samples.len(),
        effect
    );
    Ok(())
}

pub fn benchmark(effect: Effect, seconds: usize) -> Result<(), String> {
    // Only time process(). Generating samples, device I/O and queues are excluded.
    let mut fixture = Fixture::new();
    let mut processor = Processor::new();
    let mut input = [0.0; HOP];
    let mut output = [0.0; HOP];
    let mut durations = Vec::with_capacity(seconds * 100);
    let mut peak = 0.0f32;
    let mut energy = 0.0f64;
    let mut delta = 0.0f64;
    for i in 0..seconds * 100 + 50 {
        fixture.next_block(&mut input);
        let start = Instant::now();
        processor.process(&input, &mut output, effect, 0.8);
        let elapsed = start.elapsed();
        if i < 50 {
            continue;
        }
        durations.push(elapsed.as_secs_f64() * 1000.);
        for (&x, &y) in input.iter().zip(&output) {
            if !y.is_finite() || y.abs() > 1.0 {
                return Err(format!("Invalid {effect} output"));
            }
            peak = peak.max(y.abs());
            energy += f64::from(y).powi(2);
            delta += f64::from(y - x).powi(2);
        }
    }
    if peak < 1e-5 || (effect.to_string() != "bypass" && delta < 1e-8) {
        return Err(format!("{effect} returned silence or unprocessed input"));
    }
    durations.sort_unstable_by(f64::total_cmp);
    let n = durations.len();
    let percentile = |p: usize| durations[(n * p).div_ceil(100) - 1];
    let misses = durations.iter().filter(|&&d| d >= 10.).count();
    let rms = (energy / (seconds * RATE) as f64).sqrt();
    println!(
        "{effect} blocks={n} dsp_ms p50={:.4} p95={:.4} p99={:.4} max={:.4} over_10ms={misses} peak={peak:.4} rms={rms:.4} nominal_delay_ms={:.1}",
        percentile(50usize),
        percentile(95),
        percentile(99),
        durations[n - 1],
        effect.latency_samples() as f64 / 48.
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fixture_is_deterministic_and_bypass_is_sample_exact() {
        let dry = source(2);
        assert_eq!(dry, source(2));
        assert_eq!(dry, process(&dry, "bypass".parse().unwrap()));
        let wet = process(&dry[..dry.len() - 7], "radio".parse().unwrap());
        assert_eq!(wet.len(), dry.len() - 7);
        assert!(wet.iter().zip(&dry).any(|(x, y)| (x - y).abs() > 0.001));
    }
    #[test]
    fn wav_roundtrip_does_not_overwrite_existing_file() {
        let path = std::env::temp_dir().join(format!(
            "voxora-test-{}-{}.wav",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let file = path.to_str().unwrap();
        render("radio".parse().unwrap(), file, None).unwrap();
        assert!(render("bypass".parse().unwrap(), file, None).is_err());
        let data = read_wav(file).unwrap();
        std::fs::remove_file(path).unwrap();
        assert_eq!(data.len(), 6 * RATE);
        assert!(data.iter().any(|x| x.abs() > 0.01));
    }
}

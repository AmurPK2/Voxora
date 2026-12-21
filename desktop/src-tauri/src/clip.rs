//! Decode a user-selected clip on a blocking worker, never on an audio callback.
use rubato::{FftFixedInOut, Resampler};
use std::{
    fs::File,
    io::{Cursor, ErrorKind, Read},
    path::Path,
};
use symphonia::core::{
    audio::SampleBuffer, errors::Error, formats::FormatOptions, io::MediaSourceStream, probe::Hint,
};

const BYTE_LIMIT: u64 = 24 * 1024 * 1024;
const RATE: usize = 48_000;
const UNSUPPORTED: &str = "Choose a local WAV, MP3 or FLAC file.";
const INVALID: &str = "The clip is damaged or uses an unsupported encoding.";
const FORMAT: &str = "Choose mono or stereo audio between 8 and 96 kHz.";
const TOO_BIG: &str = "Choose a clip no larger than 24 MiB.";
const MISSING: &str = "Could not read the selected file. Choose it again.";

pub fn decode(path: &Path) -> Result<Vec<f32>, String> {
    let extension = path
        .extension()
        .and_then(|x| x.to_str())
        .ok_or(UNSUPPORTED)?
        .to_ascii_lowercase();
    let text = path.to_string_lossy();
    if !path.is_absolute()
        || text.starts_with("\\\\")
        || text.starts_with("//")
        || !matches!(extension.as_str(), "wav" | "mp3" | "flac")
    {
        return Err(UNSUPPORTED.into());
    }
    if !path.is_file() {
        return Err(MISSING.into());
    }
    let file = File::open(path).map_err(|_| MISSING)?;
    let metadata = file.metadata().map_err(|_| MISSING)?;
    if !metadata.is_file() {
        return Err(MISSING.into());
    }
    if metadata.len() > BYTE_LIMIT {
        return Err(TOO_BIG.into());
    }
    // Also bound the read in case the original grows during import.
    let mut bytes = Vec::with_capacity(metadata.len() as usize);
    file.take(BYTE_LIMIT + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| MISSING)?;
    if bytes.len() as u64 > BYTE_LIMIT {
        return Err(TOO_BIG.into());
    }
    decode_bytes(bytes, &extension)
}

fn decode_bytes(bytes: Vec<u8>, extension: &str) -> Result<Vec<f32>, String> {
    let stream = MediaSourceStream::new(Box::new(Cursor::new(bytes)), Default::default());
    let mut hint = Hint::new();
    hint.with_extension(extension);
    let options = FormatOptions {
        enable_gapless: true,
        ..Default::default()
    };
    let mut reader = symphonia::default::get_probe()
        .format(&hint, stream, &options, &Default::default())
        .map_err(|_| INVALID)?
        .format;
    let track = reader.default_track().ok_or(INVALID)?;
    let id = track.id;
    let params = &track.codec_params;
    let rate = params.sample_rate.ok_or(FORMAT)? as usize;
    let channels = params.channels.ok_or(FORMAT)?.count();
    if !(8000..=96000).contains(&rate) || !(1..=2).contains(&channels) {
        return Err(FORMAT.into());
    }
    if params.max_frames_per_packet.is_some_and(|n| n > 65536) {
        return Err(INVALID.into());
    }
    let mut decoder = symphonia::default::get_codecs()
        .make(params, &Default::default())
        .map_err(|_| INVALID)?;
    let mut pcm = Vec::new();
    // Preserve the 2.4 import policy. Stop after the first 20 seconds, even
    // when the container does not advertise its duration or reports it wrongly.
    let max_samples = 20 * rate * channels;
    while pcm.len() < max_samples {
        let packet = match reader.next_packet() {
            Ok(packet) => packet,
            Err(Error::IoError(e)) if e.kind() == ErrorKind::UnexpectedEof => break,
            Err(_) => return Err(INVALID.into()),
        };
        if packet.track_id() != id {
            continue;
        }
        let audio = decoder.decode(&packet).map_err(|_| INVALID)?;
        let spec = *audio.spec();
        if spec.rate as usize != rate
            || spec.channels.count() != channels
            || audio.capacity() > 65536
        {
            return Err(FORMAT.into());
        }
        let mut block = SampleBuffer::<f32>::new(audio.capacity() as u64, spec);
        block.copy_interleaved_ref(audio);
        let count = block.samples().len().min(max_samples - pcm.len());
        pcm.extend_from_slice(&block.samples()[..count]);
    }
    if pcm.len() / channels < rate.div_ceil(20) {
        return Err("Choose a clip at least 50 ms long.".into());
    }
    for value in &mut pcm {
        if !value.is_finite() {
            return Err(INVALID.into());
        }
        *value = value.clamp(-1., 1.);
    }
    if channels == 2 {
        downmix(&mut pcm);
    }
    let mut samples = resample(pcm, rate)?;
    prepare(&mut samples)?;
    Ok(samples)
}

fn downmix(samples: &mut Vec<f32>) {
    let (mut left, mut right, mut mix) = (0f64, 0f64, 0f64);
    for &[l, r] in samples.as_chunks::<2>().0 {
        left += f64::from(l).powi(2);
        right += f64::from(r).powi(2);
        mix += f64::from((l + r) * 0.5).powi(2);
    }
    // Opposite-polarity channels can cancel. Use the louder channel then.
    let cancel = mix < 0.025 * left.max(right);
    for i in 0..samples.len() / 2 {
        samples[i] = if cancel {
            samples[2 * i + usize::from(right > left)]
        } else {
            (samples[2 * i] + samples[2 * i + 1]) * 0.5
        };
    }
    samples.truncate(samples.len() / 2);
}

fn resample(mut input: Vec<f32>, rate: usize) -> Result<Vec<f32>, String> {
    if rate == RATE {
        return Ok(input);
    }
    let len = ((input.len() as u64 * RATE as u64 + rate as u64 / 2) / rate as u64) as usize;
    let mut src = FftFixedInOut::<f32>::new(rate, RATE, 1024, 1).map_err(|_| FORMAT)?;
    let delay = src.output_delay();
    let (block, out) = (src.input_frames_next(), src.output_frames_next());
    let blocks = (len + delay).div_ceil(out);
    // Pad the last block and flush the filter, then compensate its group delay.
    input.resize(blocks * block, 0.);
    let mut audio = vec![0.; blocks * out];
    for (x, y) in input.chunks_exact(block).zip(audio.chunks_exact_mut(out)) {
        src.process_into_buffer(&[x], &mut [y], None)
            .map_err(|_| FORMAT)?;
    }
    audio.copy_within(delay..delay + len, 0);
    audio.truncate(len);
    Ok(audio)
}

fn prepare(samples: &mut [f32]) -> Result<(), String> {
    // 35 Hz Butterworth high-pass at 48 kHz, 3 ms attack, 12 ms final fade.
    let (sin, cos) = (std::f64::consts::TAU * 35. / RATE as f64).sin_cos();
    let alpha = sin * std::f64::consts::FRAC_1_SQRT_2;
    let b = 0.5 * (1. + cos) / (1. + alpha);
    let a1 = -2. * cos / (1. + alpha);
    let a2 = (1. - alpha) / (1. + alpha);
    let (mut z1, mut z2) = (0., 0.);
    let mut peak = 0f32;
    let last = samples.len() - 1;
    for (i, x) in samples.iter_mut().enumerate() {
        let v = b * f64::from(*x);
        let y = v + z1;
        z1 = -2. * v - a1 * y + z2;
        z2 = v - a2 * y;
        *x = y as f32 * (i as f32 / 143.).min(1.) * ((last - i) as f32 / 575.).min(1.);
        if !x.is_finite() {
            return Err(INVALID.into());
        }
        peak = peak.max(x.abs());
    }
    if peak < 0.0001 {
        return Err("This clip is silent. Choose another sound.".into());
    }
    let energy = samples
        .as_chunks::<960>()
        .0
        .iter()
        .map(|s| s.iter().map(|x| x * x).sum::<f32>() / 960.);
    let floor = energy.clone().fold(0., f32::max) * 0.005;
    let (power, n) = energy
        .filter(|v| *v > floor)
        .fold((0., 0usize), |(sum, n), v| (sum + v, n + 1));
    let rms = if n == 0 {
        peak
    } else {
        (power / n as f32).sqrt()
    };
    let gain = (0.68 / peak).min(0.13 / rms);
    for x in samples {
        *x = (*x * gain).clamp(-0.68, 0.68);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn wav(rate: u32, channels: u16, ms: u32) -> Vec<u8> {
        let frames = rate * ms / 1000;
        let bytes = frames * u32::from(channels) * 2;
        let mut v = b"RIFF".to_vec();
        v.extend((bytes + 36).to_le_bytes());
        v.extend(b"WAVEfmt \x10\0\0\0\x01\0");
        v.extend(channels.to_le_bytes());
        v.extend(rate.to_le_bytes());
        v.extend((rate * u32::from(channels) * 2).to_le_bytes());
        v.extend((channels * 2).to_le_bytes());
        v.extend(b"\x10\0data");
        v.extend(bytes.to_le_bytes());
        for i in 0..frames {
            let x = (12000. * (std::f32::consts::TAU * 440. * i as f32 / rate as f32).sin()) as i16;
            for ch in 0..channels {
                v.extend((if ch == 0 { x } else { -x }).to_le_bytes());
            }
        }
        v
    }

    #[test]
    fn decodes_mono_and_opposed_stereo_without_losing_duration() {
        for (rate, channels) in [(8000, 1), (44100, 2), (48000, 1), (96000, 2)] {
            let y = decode_bytes(wav(rate, channels, 100), "wav").unwrap();
            assert_eq!(y.len(), 4800);
            assert_eq!(y[0], 0.);
            assert_eq!(y[4799], 0.);
            assert!(y.iter().all(|v| v.is_finite() && v.abs() <= 0.68));
            let rms = (y.iter().map(|x| x * x).sum::<f32>() / y.len() as f32).sqrt();
            assert!((0.11..0.15).contains(&rms));
        }
    }

    #[test]
    fn enforces_duration_and_input_limits() {
        assert_eq!(decode_bytes(wav(48000, 1, 50), "wav").unwrap().len(), 2400);
        assert_eq!(
            decode_bytes(wav(48000, 1, 20010), "wav").unwrap().len(),
            960000
        );
        assert!(decode_bytes(wav(48000, 1, 49), "wav").is_err());
        assert!(decode_bytes(wav(192000, 1, 100), "wav").is_err());
        assert!(decode_bytes(wav(48000, 3, 100), "wav").is_err());
        assert!(decode_bytes(vec![0; 1024], "mp3").is_err());
        assert!(decode_bytes(b"fLaC".to_vec(), "flac").is_err());
        let mut silent = wav(48000, 1, 100);
        silent[44..].fill(0);
        assert!(decode_bytes(silent, "wav").is_err());
    }

    #[test]
    #[ignore = "requires ffmpeg with MP3 and FLAC encoders on PATH"]
    fn compressed_synthetic_clips() {
        // Generate fixtures in memory, without touching any user audio.
        for extension in ["mp3", "flac"] {
            let encoded = std::process::Command::new("ffmpeg")
                .args([
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=1:sample_rate=44100",
                    "-f",
                    extension,
                    "pipe:1",
                ])
                .output()
                .unwrap();
            assert!(
                encoded.status.success(),
                "{}",
                String::from_utf8_lossy(&encoded.stderr)
            );
            let clip = decode_bytes(encoded.stdout, extension).unwrap();
            // MP3 written to a pipe can include untrimmed encoder padding.
            assert!((47_000..=51_000).contains(&clip.len()));
            assert!(clip.iter().all(|v| v.is_finite() && v.abs() <= 0.68));
            assert!(clip.iter().any(|v| v.abs() > 0.05));
            assert_eq!(clip[0], 0.);
            assert_eq!(clip[clip.len() - 1], 0.);
        }
    }
}

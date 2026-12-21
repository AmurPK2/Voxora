use super::*;
use cpal::{
    Data, ErrorKind, SampleFormat, Stream, SupportedStreamConfig, SupportedStreamConfigRange,
    traits::{DeviceTrait, HostTrait},
};
use pipeline::{Path, Worker};

fn host() -> Result<cpal::Host, String> {
    #[cfg(target_os = "windows")]
    {
        // Select WASAPI explicitly. Use enumerated endpoints, never the
        // default-device handles which can follow an unrelated microphone.
        cpal::host_from_id(cpal::HostId::Wasapi).map_err(|error| error.to_string())
    }
    #[cfg(not(target_os = "windows"))]
    {
        Ok(cpal::default_host())
    }
}

fn formats(
    native: Result<SupportedStreamConfig, cpal::Error>,
    configs: Result<impl Iterator<Item = SupportedStreamConfigRange>, cpal::Error>,
) -> Vec<String> {
    let mut list = Vec::new();
    if let Ok(default) = native {
        let period = match default.buffer_size() {
            cpal::SupportedBufferSize::Range { min, max } if min == max => format!("{min} frames"),
            cpal::SupportedBufferSize::Range { min, max } => format!("{min}–{max} frames"),
            cpal::SupportedBufferSize::Unknown => "driver buffer".into(),
        };
        list.push(format!(
            "{} Hz · {} ch · {} · {period} (default)",
            default.sample_rate(),
            default.channels(),
            default.sample_format()
        ));
    }
    if let Ok(ranges) = configs {
        for range in ranges {
            let low = range.min_sample_rate();
            let high = range.max_sample_rate();
            let rates = if low == high {
                low.to_string()
            } else {
                format!("{low}–{high}")
            };
            list.push(format!(
                "{rates} Hz · {} ch · {}",
                range.channels(),
                range.sample_format()
            ));
        }
    }
    list
}

/// Probe formats only. Enumeration never starts capture or a playback stream.
pub fn devices() -> Result<Vec<Device>, String> {
    let host = host()?;
    let mut result = Vec::new();
    for device in host.devices().map_err(|error| error.to_string())? {
        let (Ok(id), Ok(description)) = (device.id(), device.description()) else {
            continue;
        };
        // PipeWire defaults follow the session manager. Select a concrete node.
        if matches!(description.name(), "default_input" | "default_sink") {
            continue;
        }
        for input in [true, false] {
            let configs = if input && device.supports_input() {
                formats(
                    device.default_input_config(),
                    device.supported_input_configs(),
                )
            } else if !input && device.supports_output() {
                formats(
                    device.default_output_config(),
                    device.supported_output_configs(),
                )
            } else {
                continue;
            };
            result.push(Device {
                id: id.to_string(),
                name: description.name().to_string(),
                input,
                backend: host.id().name().into(),
                formats: configs,
            });
        }
    }
    Ok(result)
}

fn loopback(name: &str) -> bool {
    let text = name.to_lowercase().replace('–', "-");
    [
        "voxora mic",
        "voxora send",
        "voxora.mic",
        "voxora.send",
        "vb-audio virtual cable",
        "cable input",
        "cable output",
        "cable-a ",
        "cable-b ",
        "cable-c ",
        "cable-d ",
        "sonar - microphone",
        "virtual audio",
        "blackhole",
        "loopback",
        "monitor of ",
        "stereo mix",
        "voicemeeter",
        "voice meeter",
        "virtual microphone",
    ]
    .iter()
    .any(|pattern| text.contains(pattern))
}

fn headphone_bus(name: &str) -> bool {
    let name = name.to_lowercase().replace('–', "-");
    ["steelseries sonar - gaming", "steelseries sonar - chat"]
        .iter()
        .any(|bus| name == *bus || name.starts_with(&format!("{bus} (")))
}

fn validate(route: &Route) -> Result<(), String> {
    if route.send.is_none() && route.monitor.is_none() {
        return Err("Choose a send output or headphones for a private preview.".into());
    }
    if route.send.is_some() && route.send == route.monitor {
        return Err("Choose separate outputs for headphones and transmission.".into());
    }
    // A single duplex headset can legitimately have the same device ID for
    // capture and render on macOS. Known virtual routes are checked by name.
    for id in [&route.input, &route.send, &route.monitor]
        .into_iter()
        .flatten()
    {
        if id.is_empty() || id.len() > 2048 {
            return Err("Select a valid audio device.".into());
        }
    }
    Ok(())
}

fn failed(state: &Shared, input: bool, error: cpal::Error) {
    match error.kind() {
        ErrorKind::Xrun => {
            let counter = if input {
                &state.overruns
            } else {
                &state.underruns
            };
            counter.fetch_add(1, Relaxed);
        }
        ErrorKind::RealtimeDenied => {}
        _ => state.fault.store(DISCONNECTED, Release),
    }
}

struct Endpoint {
    device: cpal::Device,
    config: SupportedStreamConfig,
}

fn endpoint(host: &cpal::Host, id: &str, input: bool, monitor: bool) -> Result<Endpoint, String> {
    let device = host
        .devices()
        .map_err(|error| error.to_string())?
        .find(|d| d.id().is_ok_and(|found| found.to_string() == id))
        .ok_or("Device unavailable. Reconnect it and refresh the device list.")?;
    let name = device.description().map_err(|error| error.to_string())?;
    if matches!(name.name(), "default_input" | "default_sink") {
        return Err("Choose an explicit audio endpoint.".into());
    }
    if (input || (monitor && !headphone_bus(name.name()))) && loopback(name.name()) {
        return Err(if input {
            "Choose a physical microphone to avoid capturing the outgoing virtual cable."
        } else {
            "Choose physical headphones. A virtual monitor can broadcast private preview audio."
        }
        .into());
    }
    let config = if input {
        device.default_input_config()
    } else {
        device.default_output_config()
    }
    .map_err(|e| {
        format!(
            "Cannot open {}. Check its direction, privacy settings and exclusive access. {e}",
            name.name()
        )
    })?;
    if !(8_000..=96_000).contains(&config.sample_rate())
        || !config.sample_rate().is_multiple_of(100)
        || !(1..=32).contains(&config.channels())
        || !matches!(
            config.sample_format(),
            SampleFormat::F32
                | SampleFormat::I16
                | SampleFormat::U16
                | SampleFormat::I24
                | SampleFormat::I32
                | SampleFormat::F64
        )
    {
        return Err(format!(
            "Unsupported default format on {}. Choose 48 kHz mono or stereo in audio settings.",
            name.name()
        ));
    }
    Ok(Endpoint { device, config })
}

// CPAL validates the format when creating the stream. Also check it on
// callback entry, so a changed/invalidated backend cannot be misinterpreted.
macro_rules! convert {
    ($data:ident, $state:ident, $access:ident, $format:ident, $callback:ident, $method:ident, $channels:ident) => {{
        macro_rules! call {
            ($ty:ty) => {
                if let Some(samples) = $data.$access::<$ty>() {
                    $callback.$method(samples, $channels, &$state);
                } else {
                    $state.fault.store(DISCONNECTED, Release);
                }
            };
        }
        match $format {
            SampleFormat::F32 => call!(f32),
            SampleFormat::F64 => call!(f64),
            SampleFormat::I16 => call!(i16),
            SampleFormat::U16 => call!(u16),
            SampleFormat::I24 => call!(cpal::I24),
            SampleFormat::I32 => call!(i32),
            _ => $state.fault.store(DISCONNECTED, Release),
        }
    }};
}

pub(super) fn prepare(route: Route, state: &Arc<Shared>) -> Result<(Vec<Stream>, Worker), String> {
    validate(&route)?;
    let host = host()?;
    let mut streams = Vec::with_capacity(3);
    let mut worker = Worker::default();
    for (id, path) in [(route.send, Path::Send), (route.monitor, Path::Monitor)] {
        let Some(id) = id else { continue };
        let Endpoint { device, config } = endpoint(&host, &id, false, path == Path::Monitor)?;
        let channels = config.channels() as usize;
        let format = config.sample_format();
        let mut playback = worker.playback(path, config.sample_rate(), route.stable, state)?;
        let (shared, errors) = (state.clone(), state.clone());
        streams.push(
            device
                .build_output_stream_raw(
                    config.config(),
                    format,
                    move |data: &mut Data, _| {
                        convert!(
                            data,
                            shared,
                            as_slice_mut,
                            format,
                            playback,
                            write,
                            channels
                        )
                    },
                    move |error| failed(&errors, false, error),
                    None,
                )
                .map_err(|error| {
                    format!("Cannot open output. Check format and exclusive access. {error}")
                })?,
        );
    }
    if let Some(id) = route.input {
        let Endpoint { device, config } = endpoint(&host, &id, true, false)?;
        let channels = config.channels() as usize;
        let format = config.sample_format();
        let mut capture = worker.capture(config.sample_rate())?;
        let (shared, errors) = (state.clone(), state.clone());
        streams.push(device.build_input_stream_raw(
            config.config(), format,
            move |data: &Data, _| convert!(data, shared, as_slice, format, capture, read, channels),
            move |error| failed(&errors, true, error), None,
        ).map_err(|error| format!("Cannot open microphone. Check privacy, format and exclusive access. {error}"))?);
    }
    Ok((streams, worker))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn feedback_and_duplicate_routes() {
        assert!(loopback("CABLE Output (VB-Audio Virtual Cable)"));
        assert!(loopback("Voxora Mic"));
        assert!(loopback("SteelSeries Sonar - Microphone"));
        assert!(loopback("SteelSeries Sonar – Microphone"));
        assert!(loopback("CABLE-D Input"));
        assert!(!loopback("Headphones (USB Audio)"));
        assert!(headphone_bus(
            "SteelSeries Sonar - Gaming (SteelSeries Sonar Virtual Audio Device)"
        ));
        assert!(!headphone_bus(
            "SteelSeries Sonar - Microphone (SteelSeries Sonar Virtual Audio Device)"
        ));
        let mut route = Route {
            input: None,
            send: None,
            monitor: None,
            stable: false,
        };
        assert!(validate(&route).is_err());
        route.monitor = Some("headphones".into());
        assert!(validate(&route).is_ok());
        route.send = Some("headphones".into());
        assert!(validate(&route).is_err());
    }
}

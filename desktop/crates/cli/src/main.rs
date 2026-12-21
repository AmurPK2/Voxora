//! Offline by default. Device I/O is restricted to explicit live sessions.
mod offline;

use std::{env, io, process::ExitCode, sync::mpsc, thread, time::Duration};
use voxora_core::Effect;
use voxora_io::{Controls, Route, Session};

const USAGE: &str = "Voxora 3.0 alpha • offline by default
  voxora-cli                         Run a synthetic radio benchmark
  voxora-cli effects                 List DSP presets
  voxora-cli voices                  Check local 2.4 AI packs (VOXORA_24_ROOT)
  voxora-cli devices                 Enumerate endpoints and formats
  voxora-cli bench [effect|all] [seconds]
  voxora-cli analyze [input.wav]     Analyze 8–120 s of speech or a 12 s fixture
  voxora-cli render <effect> <new.wav> [input.wav]
  voxora-cli live [--mic ID] [--send ID] [--monitor ID] [--effect NAME]
                  [--stable] [--gain 0..1.5] [--monitor-gain 0..0.5] [--input-hz 75..300]
Live audio requires a destination. Omit --mic for a test signal. Use headphones.
IDs come from devices. A send destination is a playback endpoint, e.g. CABLE Input.
In a session use mute, unmute, gain N, effect NAME, status or stop. EOF stops.";

fn live_args(args: &[String]) -> Result<(Route, Controls), String> {
    let mut route = Route {
        input: None,
        send: None,
        monitor: None,
        stable: false,
    };
    let mut controls = Controls {
        effect: "radio".into(),
        input_hz: 125.,
        intensity: 0.8,
        gain: 0.8,
        monitor_gain: 0.15,
        muted: false,
    };
    let mut iter = args.iter();
    while let Some(flag) = iter.next() {
        if flag == "--stable" {
            route.stable = true;
            continue;
        }
        let value = iter
            .next()
            .ok_or_else(|| format!("Missing value for {flag}"))?;
        if value.trim().is_empty() {
            return Err(format!("Empty value for {flag}"));
        }
        match flag.as_str() {
            "--mic" => route.input = Some(value.clone()),
            "--send" => route.send = Some(value.clone()),
            "--monitor" => route.monitor = Some(value.clone()),
            "--effect" => controls.effect = preset(value)?,
            "--input-hz" => {
                controls.input_hz = value
                    .parse::<f32>()
                    .ok()
                    .filter(|v| (75.0..=300.).contains(v))
                    .ok_or("Input pitch must be 75–300 Hz.")?
            }
            "--gain" => controls.gain = gain(value, 1.5)?,
            "--monitor-gain" => controls.monitor_gain = gain(value, 0.5)?,
            _ => return Err(format!("Unknown flag {flag}")),
        }
    }
    if route.send.is_none() && route.monitor.is_none() {
        return Err("Specify --monitor for private preview or --send for transmission".into());
    }
    Ok((route, controls))
}

fn gain(value: &str, max: f32) -> Result<f32, String> {
    value
        .parse::<f32>()
        .ok()
        .filter(|v| (0.0..=max).contains(v))
        .ok_or_else(|| format!("Gain must be 0 to {max}"))
}

fn preset(id: &str) -> Result<String, String> {
    if let Some(voice) = voxora_ai::find(id) {
        return Ok(voice.id.into());
    }
    Ok(id.parse::<Effect>()?.to_string())
}

fn prepare(controls: &Controls) -> Result<Option<voxora_ai::Renderer>, String> {
    if !controls.effect.starts_with("ai:") {
        return Ok(None);
    }
    let root = voxora_ai::discover().ok_or("Set VOXORA_24_ROOT to the Voxora 2.4 folder.")?;
    voxora_ai::Renderer::prepare(&root, &controls.effect, controls.input_hz).map(Some)
}

fn live(args: &[String]) -> Result<(), String> {
    let (route, mut controls) = live_args(args)?;
    println!(
        "Starting {route:?} with {}. Mute affects send only. Enter stop to end all audio.",
        controls.effect
    );
    let mut session = Session::start_prepared(route, controls.clone(), prepare(&controls)?)?;
    let (tx, rx) = mpsc::sync_channel(1);
    thread::spawn(move || {
        for line in io::stdin().lines().map_while(Result::ok) {
            if tx.send(line).is_err() {
                break;
            }
        }
    });
    loop {
        let stats = session.stats();
        if let Some(error) = stats.error {
            return Err(error);
        }
        let line = match rx.recv_timeout(Duration::from_millis(200)) {
            Ok(line) => line,
            Err(mpsc::RecvTimeoutError::Timeout) => continue,
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
        };
        let mut next = controls.clone();
        match line.split_whitespace().collect::<Vec<_>>().as_slice() {
            ["stop" | "quit"] => break,
            ["status"] => {
                println!("{stats:?}");
                continue;
            }
            ["mute"] => next.muted = true,
            ["unmute"] => next.muted = false,
            ["gain", value] => next.gain = gain(value, 1.5)?,
            ["effect", id] => next.effect = preset(id)?,
            _ => {
                eprintln!("Use mute, unmute, gain N, effect NAME, status or stop");
                continue;
            }
        }
        if next.effect != controls.effect && next.effect.starts_with("ai:") {
            let mut hold = controls.clone();
            hold.muted = true;
            session.set_controls(hold)?;
            session.set_prepared(next.clone(), prepare(&next)?)?;
        } else {
            session.set_controls(next.clone())?;
        }
        controls = next;
        println!("{controls:?}");
    }
    println!("Stopped. Final counters {:?}", session.stats());
    Ok(())
}

fn run(args: &[String]) -> Result<(), String> {
    match args.first().map(String::as_str) {
        Some("help" | "-h" | "--help") => println!("{USAGE}"),
        Some("devices") if args.len() == 1 => println!(
            "{}",
            serde_json::to_string_pretty(&voxora_io::devices()?).map_err(|e| e.to_string())?
        ),
        Some("effects") if args.len() == 1 => {
            for effect in Effect::ALL {
                println!("{}\t{}\t{}", effect, effect.name(), effect.description());
            }
        }
        Some("voices") if args.len() == 1 => {
            let catalog = voxora_ai::catalog(voxora_ai::discover().as_deref());
            println!(
                "{}",
                serde_json::to_string_pretty(&catalog).map_err(|e| e.to_string())?
            );
        }
        Some("live") => return live(&args[1..]),
        Some("analyze") if args.len() <= 2 => {
            return offline::analyze(args.get(1).map(String::as_str));
        }
        Some("render") if (3..=4).contains(&args.len()) => {
            return offline::render(args[1].parse()?, &args[2], args.get(3).map(String::as_str));
        }
        Some("bench") | None if args.len() <= 3 => {
            let seconds = args
                .get(2)
                .map_or(Ok(10), |s| s.parse::<usize>())
                .map_err(|_| "Use an integer duration")?;
            if !(1..=3600).contains(&seconds) {
                return Err("Use 1 to 3600 seconds".into());
            }
            let id = args.get(1).map_or("radio", String::as_str);
            if id == "all" {
                for &effect in Effect::ALL {
                    offline::benchmark(effect, seconds)?;
                }
            } else {
                offline::benchmark(id.parse()?, seconds)?;
            }
        }
        _ => return Err(USAGE.to_owned()),
    }
    Ok(())
}

fn main() -> ExitCode {
    match run(&env::args().skip(1).collect::<Vec<_>>()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("{message}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fail_closed_before_any_device_access() {
        assert!(live_args(&[]).is_err());
        assert!(live_args(&["--mic".into(), "foo".into()]).is_err());
        let (route, controls) = live_args(&["--monitor".into(), "headphones".into()]).unwrap();
        assert!(route.input.is_none() && route.send.is_none());
        assert!(controls.monitor_gain <= 0.15);
        for bad in ["NaN", "-1", "1.51", "inf", "0.9x"] {
            assert!(gain(bad, 1.5).is_err());
        }
    }
}

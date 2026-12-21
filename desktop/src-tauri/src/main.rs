#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod clip;
mod legacy;
mod service;

use serde::Serialize;
use service::{Action, Service, Snapshot};
use std::sync::{Arc, Mutex};
use tauri::{Manager, State};
use voxora_core::Effect;
use voxora_io::{Controls, Device, ReviewAction, Route};

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Preset {
    id: &'static str,
    name: &'static str,
    description: &'static str,
    latency_samples: usize,
}

#[tauri::command]
fn effects() -> Vec<Preset> {
    Effect::ALL
        .iter()
        .map(|e| Preset {
            id: e.id(),
            name: e.name(),
            description: e.description(),
            latency_samples: e.latency_samples(),
        })
        .collect()
}

#[tauri::command]
async fn devices() -> Result<Vec<Device>, String> {
    // Discovery may block in a driver. It never shares a queue with mute/stop.
    tauri::async_runtime::spawn_blocking(voxora_io::devices)
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn start(
    service: State<'_, Service>,
    route: Route,
    controls: Controls,
) -> Result<Snapshot, String> {
    service.request(Action::Start(route, controls)).await
}
#[tauri::command]
async fn set_controls(service: State<'_, Service>, controls: Controls) -> Result<Snapshot, String> {
    service.request(Action::Edit(controls)).await
}

#[tauri::command]
async fn set_monitor(service: State<'_, Service>, id: Option<String>) -> Result<Snapshot, String> {
    service.request(Action::Monitor(id)).await
}

#[tauri::command]
async fn review(service: State<'_, Service>, action: ReviewAction) -> Result<Snapshot, String> {
    service.request(Action::Review(action)).await
}
#[tauri::command]
async fn stop(service: State<'_, Service>) -> Result<Snapshot, String> {
    service.request(Action::Stop).await
}
#[tauri::command]
async fn snapshot(service: State<'_, Service>) -> Result<Snapshot, String> {
    service.request(Action::Read).await
}

#[derive(Clone)]
struct Pad {
    name: String,
    samples: Arc<[f32]>,
}

struct Board {
    original: Vec<Pad>,
    current: Mutex<Vec<Pad>>,
}

impl Board {
    fn stock() -> Result<Self, String> {
        let original: Vec<Pad> = voxora_core::PAD_NAMES
            .iter()
            .enumerate()
            .map(|(i, name)| {
                Ok(Pad {
                    name: name.to_string(),
                    samples: voxora_core::stock_clip(i)?.into(),
                })
            })
            .collect::<Result<_, String>>()?;
        Ok(Self {
            current: Mutex::new(original.clone()),
            original,
        })
    }

    fn replace(&self, index: usize, pad: Pad) -> Result<String, String> {
        let mut pads = self.current.lock().map_err(|_| "Soundboard unavailable")?;
        let slot = pads.get_mut(index).ok_or("Invalid pad")?;
        *slot = pad;
        Ok(slot.name.clone())
    }
}

#[tauri::command]
fn pads(board: State<'_, Board>) -> Result<Vec<String>, String> {
    Ok(board
        .current
        .lock()
        .map_err(|_| "Soundboard unavailable")?
        .iter()
        .map(|p| p.name.clone())
        .collect())
}

#[tauri::command]
async fn import_pad(board: State<'_, Board>, index: usize) -> Result<Option<String>, String> {
    if index >= board.original.len() {
        return Err("Invalid pad".to_owned());
    }
    // No renderer-supplied paths. Only the OS picker can grant access to a file.
    // Keep both the picker and the decoder off the audio service thread.
    let pad = tauri::async_runtime::spawn_blocking(|| -> Result<_, String> {
        let Some(path) = rfd::FileDialog::new()
            .set_title("Choose a sound for this pad")
            .add_filter("Audio", &["wav", "mp3", "flac"])
            .pick_file()
        else {
            return Ok(None);
        };
        let samples = clip::decode(&path)?.into();
        let name = path
            .file_name()
            .unwrap_or_default()
            .to_string_lossy()
            .chars()
            .take(96)
            .collect();
        Ok(Some(Pad { name, samples }))
    })
    .await
    .map_err(|e| e.to_string())??;
    pad.map(|clip| board.replace(index, clip)).transpose()
}

#[tauri::command]
fn reset_pad(board: State<'_, Board>, index: usize) -> Result<String, String> {
    let original = board.original.get(index).ok_or("Invalid pad")?.clone();
    board.replace(index, original)
}

#[tauri::command]
async fn play_pad(
    service: State<'_, Service>,
    board: State<'_, Board>,
    index: usize,
    gain: f32,
) -> Result<(), String> {
    let samples = board
        .current
        .lock()
        .map_err(|_| "Soundboard unavailable")?
        .get(index)
        .ok_or("Choose a pad from 1 to 8.")?
        .samples
        .clone();
    service
        .request(Action::Play(samples, gain))
        .await
        .map(|_| ())
}

#[tauri::command]
async fn stop_pads(service: State<'_, Service>) -> Result<(), String> {
    service.request(Action::SilencePads).await.map(|_| ())
}

#[tauri::command]
fn import_settings(contents: String) -> Result<legacy::Import, String> {
    legacy::parse(&contents)
}

fn main() {
    // Synthesize once before any device can be opened.
    tauri::Builder::default()
        .manage(Board::stock().expect("Built-in soundboard synthesis failed"))
        .manage(Service::start().expect("Could not start audio service"))
        .invoke_handler(tauri::generate_handler![
            devices,
            effects,
            start,
            stop,
            set_controls,
            set_monitor,
            review,
            pads,
            import_pad,
            reset_pad,
            play_pad,
            stop_pads,
            import_settings,
            snapshot
        ])
        .on_window_event(|window, event| {
            if matches!(event, tauri::WindowEvent::CloseRequested { .. }) {
                window.state::<Service>().close();
            }
        })
        .run(tauri::generate_context!())
        .expect("Unable to launch Voxora");
}

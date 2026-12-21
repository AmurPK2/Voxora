//! Stream creation, mutation and destruction stay together on one control
//! thread. Only this thread and Tauri commands use channels, never callbacks.
use serde::Serialize;
use std::{
    sync::mpsc::{self, SyncSender},
    thread,
    time::Duration,
};
use voxora_ai::Renderer;
use voxora_io::{Controls, Route, Session, Stats};

#[derive(Debug, Clone, Serialize)]
pub struct Snapshot {
    #[serde(skip)]
    load_ticket: Option<u64>,
    running: bool,
    route: Route,
    controls: Controls,
    stats: Stats,
}

impl Default for Snapshot {
    fn default() -> Self {
        Self {
            load_ticket: None,
            running: false,
            route: Route {
                input: None,
                send: None,
                monitor: None,
                stable: false,
            },
            controls: Controls {
                input_hz: 125.,
                effect: "clean".into(),
                intensity: 0.8,
                gain: 0.8,
                monitor_gain: 0.25,
                muted: false,
            },
            stats: Stats::default(),
        }
    }
}

pub enum Action {
    Read,
    Change(Option<Route>, Controls),
    Prepared(u64, Option<Route>, Controls, Result<Box<Renderer>, String>),
    Monitor(Option<String>),
    Review(voxora_io::ReviewAction),
    Play(std::sync::Arc<[f32]>, f32),
    SilencePads,
    Stop,
}
type Reply = Result<Snapshot, String>;
pub struct Service(SyncSender<(Action, SyncSender<Reply>)>);

#[derive(Default)]
struct Studio {
    revision: u64,
    state: Snapshot,
    session: Option<Session>,
}

impl Studio {
    fn refresh(&mut self) {
        if let Some(session) = &self.session {
            self.state.stats = session.stats();
            if self.state.stats.error.is_some() {
                self.stop();
            }
        }
    }
    fn stop(&mut self) {
        self.revision = self.revision.wrapping_add(1);
        self.session = None;
        self.state.running = false;
        self.state.stats.input_peak = 0.;
        self.state.stats.send_peak = 0.;
        self.state.stats.monitor_peak = 0.;
        self.state.stats.send_queue_ms = 0.;
        self.state.stats.monitor_queue_ms = 0.;
        self.state.stats.review_state = voxora_io::ReviewState::Empty;
        self.state.stats.review_ms = 0;
        self.state.stats.review_pitch_hz = None;
    }
    fn install(
        &mut self,
        route: Option<Route>,
        controls: Controls,
        renderer: Option<Renderer>,
    ) -> Result<(), String> {
        if let Some(route) = route {
            let session = Session::start_prepared(route.clone(), controls.clone(), renderer)?;
            self.state = Snapshot {
                running: true,
                route,
                controls,
                stats: session.stats(),
                load_ticket: None,
            };
            self.session = Some(session);
        } else {
            let session = self
                .session
                .as_mut()
                .ok_or("Start audio before changing voices.")?;
            if let Err(error) = session.set_prepared(controls.clone(), renderer) {
                self.stop();
                self.state.stats.error = Some(error.clone());
                return Err(error);
            }
            self.state.controls = controls;
        }
        Ok(())
    }
    fn apply(&mut self, action: Action) -> Reply {
        self.refresh();
        match action {
            Action::Read => {}
            Action::Change(route, controls) => {
                if route.is_some() == self.session.is_some() {
                    return Err("Audio session changed. Check the current route.".into());
                }
                self.revision = self.revision.wrapping_add(1);
                let old = &self.state.controls;
                if controls.effect.starts_with("ai:")
                    && (route.is_some()
                        || old.effect != controls.effect
                        || old.input_hz != controls.input_hz)
                {
                    // Never transmit near-original speech while changing to AI.
                    // Keep an already converted stream live until the swap.
                    if let Some(session) = &mut self.session
                        && (controls.muted || !old.effect.starts_with("ai:"))
                    {
                        self.state.controls.muted = true;
                        session.set_controls(self.state.controls.clone())?;
                    }
                    let mut reply = self.state.clone();
                    reply.load_ticket = Some(self.revision);
                    return Ok(reply);
                }
                self.install(route, controls, None)?;
            }
            Action::Prepared(ticket, route, controls, result) => {
                if ticket != self.revision {
                    return Err("Voice change cancelled.".into());
                }
                self.revision = self.revision.wrapping_add(1);
                match result {
                    Ok(renderer) => self.install(route, controls, Some(*renderer))?,
                    Err(error) => {
                        self.stop();
                        self.state.stats.error = Some(error.clone());
                        return Err(error);
                    }
                }
            }
            Action::Play(samples, gain) => {
                let session = self
                    .session
                    .as_mut()
                    .ok_or("Start a preview or send first.")?;
                session.play_clip(samples, gain)?;
            }
            Action::SilencePads => {
                if let Some(session) = &mut self.session {
                    session.stop_clips();
                }
            }
            Action::Stop => self.stop(),
            Action::Monitor(id) => {
                let session = self
                    .session
                    .as_mut()
                    .ok_or("Start sending before changing headphones.")?;
                session.set_monitor(id.clone())?;
                self.state.route.monitor = id;
            }
            Action::Review(action) => {
                let session = self
                    .session
                    .as_mut()
                    .ok_or("Start a preview or send first.")?;
                session.review(action)?;
            }
        }
        self.refresh();
        Ok(self.state.clone())
    }
}
impl Service {
    pub fn start() -> std::io::Result<Self> {
        let (tx, rx) = mpsc::sync_channel::<(Action, SyncSender<Reply>)>(8);
        thread::Builder::new()
            .name("voxora-control".into())
            .spawn(move || {
                let mut studio = Studio::default();
                loop {
                    match rx.recv_timeout(Duration::from_millis(250)) {
                        Ok((action, reply)) => {
                            let starting = matches!(
                                action,
                                Action::Change(Some(_), _) | Action::Prepared(_, Some(_), ..)
                            );
                            if reply.try_send(studio.apply(action)).is_err() && starting {
                                studio.stop();
                            }
                        }
                        Err(mpsc::RecvTimeoutError::Timeout) => studio.refresh(),
                        Err(mpsc::RecvTimeoutError::Disconnected) => break,
                    }
                }
            })?;
        Ok(Service(tx))
    }
    pub async fn change(
        &self,
        route: Option<Route>,
        controls: Controls,
        root: Option<std::path::PathBuf>,
    ) -> Reply {
        let state = self
            .request(Action::Change(route.clone(), controls.clone()))
            .await?;
        let Some(ticket) = state.load_ticket else {
            return Ok(state);
        };
        let id = controls.effect.clone();
        let hz = controls.input_hz;
        // Model verification and VST initialization never occupy the control
        // thread. Mute, stop and device faults invalidate a pending result.
        let result = tauri::async_runtime::spawn_blocking(move || {
            let root = root.ok_or("Locate your Voxora 2.4 voice packs first.")?;
            Renderer::prepare(&root, &id, hz).map(Box::new)
        })
        .await
        .unwrap_or_else(|_| Err("Voice loader stopped.".into()));
        self.request(Action::Prepared(ticket, route, controls, result))
            .await
    }
    pub async fn request(&self, action: Action) -> Reply {
        let (tx, rx) = mpsc::sync_channel(1);
        // Never enqueue stale UI updates indefinitely.
        self.0
            .try_send((action, tx))
            .map_err(|_| "Audio service busy or unavailable")?;
        tauri::async_runtime::spawn_blocking(move || {
            rx.recv().map_err(|_| "Audio service stopped".to_string())?
        })
        .await
        .map_err(|e| e.to_string())?
    }
    pub fn close(&self) {
        let (tx, rx) = mpsc::sync_channel(1);
        if self.0.try_send((Action::Stop, tx)).is_ok() {
            let _ = rx.recv_timeout(Duration::from_secs(2));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn idle_does_not_open_hardware() {
        let mut studio = Studio::default();
        let snap = studio.apply(Action::Read).unwrap();
        let json = serde_json::to_value(&snap).unwrap();
        assert_eq!(json["running"], false);
        assert!(json["route"]["input"].is_null() && json["route"]["monitor"].is_null());
        assert_eq!(json["stats"]["sendPeak"], 0.0);
        assert_eq!(json["stats"]["reviewState"], "empty");
        assert_eq!(json["stats"]["reviewMs"], 0);
        assert_eq!(json["controls"]["effect"], "clean");
        assert!(
            studio
                .apply(Action::Review(voxora_io::ReviewAction::Record))
                .is_err()
        );
        assert!(studio.apply(Action::Monitor(Some("test".into()))).is_err());
        assert!(
            studio
                .apply(Action::Change(None, snap.controls.clone()))
                .is_err()
        );
        assert!(
            studio
                .apply(Action::Play(vec![0.0; 4800].into(), 0.5))
                .is_err()
        );
        assert!(!studio.apply(Action::SilencePads).unwrap().running);
        let mut invalid = snap.controls;
        invalid.gain = f32::INFINITY;
        assert!(
            studio
                .apply(Action::Change(Some(snap.route), invalid))
                .is_err()
        );
        assert!(!studio.apply(Action::Stop).unwrap().running);
    }
    #[test]
    fn stopping_cancels_inflight_ai_start() {
        let mut studio = Studio::default();
        let mut controls = studio.state.controls.clone();
        controls.effect = "ai:skye".into();
        let route = Some(studio.state.route.clone());
        let stage = studio
            .apply(Action::Change(route.clone(), controls.clone()))
            .unwrap();
        assert!(!stage.running);
        studio.apply(Action::Stop).unwrap();
        let result = studio.apply(Action::Prepared(
            stage.load_ticket.unwrap(),
            route,
            controls,
            Err("failed".into()),
        ));
        assert_eq!(result.unwrap_err(), "Voice change cancelled.");
        assert!(!studio.state.running);
        assert!(studio.state.stats.error.is_none());
    }
}

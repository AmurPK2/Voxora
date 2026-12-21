//! Stream creation, mutation and destruction stay together on one control
//! thread. Only this thread and Tauri commands use channels, never callbacks.
use serde::Serialize;
use std::{
    sync::mpsc::{self, SyncSender},
    thread,
    time::Duration,
};
use voxora_io::{Controls, Route, Session, Stats};

#[derive(Debug, Clone, Serialize)]
pub struct Snapshot {
    running: bool,
    route: Route,
    controls: Controls,
    stats: Stats,
}

impl Default for Snapshot {
    fn default() -> Self {
        Self {
            running: false,
            route: Route {
                input: None,
                send: None,
                monitor: None,
                stable: false,
            },
            controls: Controls {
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
    Start(Route, Controls),
    Edit(Controls),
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
        self.session = None;
        self.state.running = false;
        self.state.stats.input_peak = 0.;
        self.state.stats.send_peak = 0.;
        self.state.stats.monitor_peak = 0.;
        self.state.stats.send_queue_ms = 0.;
        self.state.stats.monitor_queue_ms = 0.;
        self.state.stats.review_state = voxora_io::ReviewState::Empty;
        self.state.stats.review_ms = 0;
    }
    fn apply(&mut self, action: Action) -> Reply {
        self.refresh();
        match action {
            Action::Read => {}
            Action::Start(route, controls) => {
                if self.session.is_some() {
                    return Err("Stop the current route before starting another.".into());
                }
                let session = Session::start(route.clone(), controls.clone())?;
                self.state = Snapshot {
                    running: true,
                    route,
                    controls,
                    stats: session.stats(),
                };
                self.session = Some(session);
            }
            Action::Edit(controls) => {
                let session = self
                    .session
                    .as_mut()
                    .ok_or("Start a session before editing it.")?;
                if let Err(error) = session.set_controls(controls.clone()) {
                    self.stop();
                    self.state.stats.error = Some(error.clone());
                    return Err(error);
                }
                self.state.controls = controls;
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
                            let starting = matches!(action, Action::Start(..));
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
        assert!(studio.apply(Action::Edit(snap.controls.clone())).is_err());
        assert!(
            studio
                .apply(Action::Play(vec![0.0; 4800].into(), 0.5))
                .is_err()
        );
        assert!(!studio.apply(Action::SilencePads).unwrap().running);
        let mut invalid = snap.controls;
        invalid.gain = f32::INFINITY;
        assert!(studio.apply(Action::Start(snap.route, invalid)).is_err());
        assert!(!studio.apply(Action::Stop).unwrap().running);
    }
}

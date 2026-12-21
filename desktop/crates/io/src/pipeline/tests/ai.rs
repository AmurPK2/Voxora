//! Offline host tests. The model substitute inverts the first sample of
//! each frame, optionally retaining exactly fifteen blocks of context.
use super::*;
use voxora_core::Block;

struct Fake {
    id: &'static str,
    hz: f32,
    calls: Arc<AtomicU64>,
    latency: bool,
    history: [f32; 15],
    fail_at: u64,
    race: Option<Arc<Shared>>,
}

impl Fake {
    fn new(id: &'static str) -> Self {
        Self {
            id,
            hz: 125.,
            calls: Arc::new(AtomicU64::new(0)),
            latency: false,
            history: [0.; 15],
            fail_at: u64::MAX,
            race: None,
        }
    }
}

impl voice::Render for Fake {
    fn id(&self) -> &str {
        self.id
    }
    fn input_hz(&self) -> f32 {
        self.hz
    }
    fn process(
        &mut self,
        input: &Block,
        out: &mut Block,
        clarity: f32,
    ) -> Result<(), &'static str> {
        let n = self.calls.fetch_add(1, Relaxed);
        if n == self.fail_at {
            out.fill(0.8);
            return Err("injected failure");
        }
        let mut sample = input[0];
        if self.latency {
            std::mem::swap(&mut sample, &mut self.history[n as usize % 15]);
        }
        out.fill(-sample * clarity);
        if let Some(state) = &self.race {
            state.epoch.fetch_add(2, Release);
        }
        Ok(())
    }
}

fn ai_controls(id: &str) -> Controls {
    Controls {
        effect: id.into(),
        ..controls(false)
    }
}

fn load(session: &mut Session, model: Fake) -> Result<(), String> {
    session.voice.set(
        &session.shared,
        ai_controls(model.id),
        Some(Box::new(model)),
    )
}

#[test]
fn selection_requires_exact_speaker_and_validated_pitch() {
    let (state, mut worker, _) = setup(false, 48_000);
    let mut session = pads(&mut worker, state);
    assert!(session.set_controls(ai_controls("ai:skye")).is_err());
    assert!(session.set_controls(ai_controls("ai:unknown")).is_err());
    assert!(
        session
            .voice
            .set(
                &session.shared,
                ai_controls("ai:skye"),
                Some(Box::new(Fake::new("ai:yomi")))
            )
            .is_err()
    );
    assert!(
        load(
            &mut session,
            Fake {
                hz: 130.,
                ..Fake::new("ai:skye")
            }
        )
        .is_err()
    );
    load(&mut session, Fake::new("ai:skye")).unwrap();
    for hz in [74., 301., 132., f32::NAN] {
        assert!(
            session
                .set_controls(Controls {
                    input_hz: hz,
                    ..ai_controls("ai:skye")
                })
                .is_err()
        );
    }
    assert!(session.set_controls(ai_controls("ai:yomi")).is_err());
    let mut muted = ai_controls("ai:yomi");
    muted.muted = true;
    assert!(session.set_controls(muted).is_err());
    assert_eq!(session.shared.epoch.load(Acquire) & 1, 1);
}

#[test]
fn switch_drops_queued_raw_voice_and_renders_once_for_both_paths() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut hp = worker
        .playback(Path::Monitor, 48_000, false, &state)
        .unwrap();
    let mut session = pads(&mut worker, state);
    let mut out = [0.0f32; FRAMES];
    for _ in 0..8 {
        input(&mut worker, &session.shared, 0.6);
        send.write(&mut out, 1, &session.shared);
        hp.write(&mut out, 1, &session.shared);
    }
    assert!(session.stats().send_peak > 0.5 && session.stats().monitor_peak > 0.1);
    let model = Fake::new("ai:skye");
    let calls = model.calls.clone();
    load(&mut session, model).unwrap();
    assert!(load(&mut session, Fake::new("ai:yomi")).is_err());
    send.write(&mut out, 1, &session.shared);
    assert!(out.iter().all(|x| *x == 0.));
    hp.write(&mut out, 1, &session.shared);
    assert!(out.iter().all(|x| *x == 0.));
    session
        .set_controls(Controls {
            intensity: 0.5,
            ..ai_controls("ai:skye")
        })
        .unwrap();
    for _ in 0..10 {
        ALLOCATIONS.set(Some(0));
        input(&mut worker, &session.shared, 0.6);
        send.write(&mut out, 1, &session.shared);
        let captured = out[240];
        hp.write(&mut out, 1, &session.shared);
        assert_eq!(ALLOCATIONS.replace(None), Some(0));
        assert!(captured <= 0. && out[240] <= 0.);
    }
    assert_eq!(calls.load(Relaxed), 10);
    assert!((session.stats().send_peak - 0.3).abs() < 0.01);
    assert!((session.stats().monitor_peak - 0.075).abs() < 0.01);
    load(&mut session, Fake::new("ai:yomi")).unwrap();
    input(&mut worker, &session.shared, 0.1);
    // The worker has retired the previous renderer. The control side owns it.
    assert_eq!(Arc::strong_count(&calls), 2);
    session.set_controls(ai_controls("ai:yomi")).unwrap();
    assert_eq!(Arc::strong_count(&calls), 1);
    session.set_controls(controls(false)).unwrap();
    for _ in 0..8 {
        input(&mut worker, &session.shared, 0.6);
        send.write(&mut out, 1, &session.shared);
        assert!(out[240] >= 0.);
    }
    assert!(out[240] > 0.59);
}

#[test]
fn monitor_continues_during_mute_and_buffered_inference_cannot_escape_on_unmute() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut hp = worker
        .playback(Path::Monitor, 48_000, false, &state)
        .unwrap();
    let mut session = pads(&mut worker, state);
    let mut model = Fake::new("ai:skye");
    model.latency = true;
    let calls = model.calls.clone();
    load(&mut session, model).unwrap();
    let mut out = [0.0f32; FRAMES];
    for tick in 0..50 {
        if tick == 25 {
            session
                .set_controls(Controls {
                    muted: true,
                    ..ai_controls("ai:skye")
                })
                .unwrap();
        }
        input(&mut worker, &session.shared, 0.4);
        send.write(&mut out, 1, &session.shared);
        if tick >= 25 {
            assert!(out.iter().all(|v| *v == 0.));
        }
        hp.write(&mut out, 1, &session.shared);
        if tick >= 25 {
            assert!(out[240] < -0.09);
        }
    }
    assert_eq!(calls.load(Relaxed), 50);
    session.set_controls(ai_controls("ai:skye")).unwrap();
    for tick in 0..25 {
        input(&mut worker, &session.shared, -0.2);
        send.write(&mut out, 1, &session.shared);
        assert!(out[240] >= -1e-5, "muted speech in send at {tick}");
        if tick >= 20 {
            assert!(out[240] > 0.19);
        }
        hp.write(&mut out, 1, &session.shared);
    }
    // Both toggles land before the next worker tick.
    session
        .set_controls(Controls {
            muted: true,
            ..ai_controls("ai:skye")
        })
        .unwrap();
    session.set_controls(ai_controls("ai:skye")).unwrap();
    for _ in 0..15 {
        input(&mut worker, &session.shared, 0.);
        send.write(&mut out, 1, &session.shared);
        assert!(out.iter().all(|v| v.abs() < 1e-6));
    }
}

#[test]
fn failure_and_racing_cancellation_never_pass_dry_or_stale_samples() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut session = pads(&mut worker, state);
    let mut model = Fake::new("ai:skye");
    model.race = Some(session.shared.clone());
    load(&mut session, model).unwrap();
    input(&mut worker, &session.shared, 0.5);
    assert!(send.packets.is_empty());
    let mut broken = Fake::new("ai:yomi");
    broken.fail_at = 5;
    load(&mut session, broken).unwrap();
    for _ in 0..5 {
        input(&mut worker, &session.shared, 0.5);
    }
    let mut packet = Packet::empty();
    packet.sequence = 5;
    packet.epoch = session.shared.epoch.load(Acquire);
    assert!(worker.process(&packet, &session.shared).is_err());
    let mut out = [1f32; FRAMES];
    send.write(&mut out, 1, &session.shared);
    assert!(out.iter().all(|v| *v == 0.));
    assert!(session.stats().error.unwrap().contains("AI"));
}

#[test]
fn ordinary_capture_gaps_and_one_late_result_do_not_start_the_unmute_guard() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut session = pads(&mut worker, state);
    load(&mut session, Fake::new("ai:skye")).unwrap();
    for index in [0, 2, 3, 4] {
        let mut packet = Packet::empty();
        packet.sequence = index;
        packet.len = FRAMES;
        packet.epoch = session.shared.epoch.load(Acquire);
        packet.data.fill(0.3);
        if index == 3 {
            packet.captured -= Duration::from_millis(90);
        }
        worker.process(&packet, &session.shared).unwrap();
        let processed = send.packets.pop().unwrap();
        let expected = if index == 3 { 0. } else { -0.3 };
        assert!((processed.data[240] - expected).abs() < 0.005);
    }
    assert_eq!(session.stats().overruns, 1);
    let mut invalid = Packet::empty();
    invalid.epoch = session.shared.epoch.load(Acquire);
    invalid.data.fill(f32::NAN);
    assert!(worker.process(&invalid, &session.shared).is_err());
    assert!(send.packets.is_empty());
    assert!(session.stats().error.unwrap().contains("AI"));
}

/// The fake turns every block of this 200 Hz tone into a constant zero.
/// The estimate must therefore come from the unaltered microphone path.
fn pitch_take(ai: bool, mic: bool, send: bool) -> Session {
    let state = Shared::default();
    let mut worker = Worker::default();
    let mut capture = mic.then(|| worker.capture(48_000).unwrap());
    let mut tx = send.then(|| worker.playback(Path::Send, 48_000, false, &state).unwrap());
    let mut hp = worker
        .playback(Path::Monitor, 48_000, false, &state)
        .unwrap();
    let mut session = pads(&mut worker, state);
    if ai {
        load(&mut session, Fake::new("ai:skye")).unwrap();
    } else {
        session.set_controls(controls(false)).unwrap();
    }
    let tone: Block =
        std::array::from_fn(|n| 0.25 * (n as f32 * std::f32::consts::TAU / 240.).sin());
    if let Some(capture) = &mut capture {
        capture.read(&tone[..240], 1, &session.shared);
    }
    session.review(ReviewAction::Record).unwrap();
    if let Some(capture) = &mut capture {
        capture.read(&tone[240..], 1, &session.shared);
        let partial = worker.input.as_mut().unwrap().packets.pop().unwrap();
        worker.process(&partial, &session.shared).unwrap();
        if ai && !send {
            assert_eq!(session.stats().review_ms, 0);
        }
    }
    let mut out = [0f32; FRAMES];
    for i in 0..500 {
        let packet = if let Some(capture) = &mut capture {
            capture.read(&tone, 1, &session.shared);
            worker.input.as_mut().unwrap().packets.pop().unwrap()
        } else {
            let mut packet = Packet::empty();
            packet.sequence = i;
            packet.len = FRAMES;
            packet.data[..FRAMES].copy_from_slice(&tone);
            packet.epoch = session.shared.epoch.load(Acquire);
            packet
        };
        if i == 499 && ai && mic && !send {
            assert_eq!(session.stats().review_ms, 4990);
            assert_eq!(session.stats().review_pitch_hz, None);
        }
        ALLOCATIONS.set(Some(0));
        worker.process(&packet, &session.shared).unwrap();
        hp.write(&mut out, 1, &session.shared);
        if let Some(tx) = &mut tx {
            tx.write(&mut out, 1, &session.shared);
        }
        assert_eq!(ALLOCATIONS.replace(None), Some(0));
    }
    assert_eq!(session.stats().review_state, ReviewState::Ready);
    session
}

#[test]
fn resampled_capture_excludes_the_prearm_fft_overlap_from_calibration() {
    let state = Shared::default();
    let mut worker = Worker::default();
    let mut capture = worker.capture(44_100).unwrap();
    let _hp = worker
        .playback(Path::Monitor, 48_000, false, &state)
        .unwrap();
    let mut session = pads(&mut worker, state);
    load(&mut session, Fake::new("ai:skye")).unwrap();
    for (index, expected_ms) in [0, 0, 10].into_iter().enumerate() {
        if index == 1 {
            session.review(ReviewAction::Record).unwrap();
        }
        capture.read(&[0.3f32; 441], 1, &session.shared);
        let packet = worker.input.as_mut().unwrap().packets.pop().unwrap();
        worker.process(&packet, &session.shared).unwrap();
        assert_eq!(session.stats().review_ms, expected_ms);
    }
}

#[test]
fn pitch_calibration_is_limited_to_an_explicit_private_ai_microphone_take() {
    for (ai, mic, send) in [
        (false, true, false),
        (true, true, true),
        (true, false, false),
    ] {
        assert_eq!(pitch_take(ai, mic, send).stats().review_pitch_hz, None);
    }
    let mut session = pitch_take(true, true, false);
    assert_eq!(session.stats().review_pitch_hz, Some(200.));
    session.review(ReviewAction::Play).unwrap();
    assert_eq!(session.stats().review_pitch_hz, Some(200.));
    session.review(ReviewAction::Clear).unwrap();
    assert_eq!(session.stats().review_pitch_hz, None);
}

#[test]
fn a_new_take_mute_zero_volume_and_model_switch_revoke_pitch() {
    for action in 0..4 {
        let mut session = pitch_take(true, true, false);
        assert_eq!(session.stats().review_pitch_hz, Some(200.));
        match action {
            0 => session.review(ReviewAction::Record).unwrap(),
            1 => session
                .set_controls(Controls {
                    muted: true,
                    ..ai_controls("ai:skye")
                })
                .unwrap(),
            2 => session
                .set_controls(Controls {
                    monitor_gain: 0.,
                    ..ai_controls("ai:skye")
                })
                .unwrap(),
            _ => load(&mut session, Fake::new("ai:yomi")).unwrap(),
        }
        assert_eq!(session.stats().review_pitch_hz, None);
    }
}

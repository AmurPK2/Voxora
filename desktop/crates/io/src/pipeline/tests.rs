//! No device handles, prerecorded speech, wall-clock sleeps or OS defaults.
use super::*;
use std::{
    alloc::{GlobalAlloc, Layout, System},
    cell::Cell,
};

struct Watched;
thread_local! {
    static ALLOCATIONS: Cell<Option<u64>> = const { Cell::new(None) };
}

fn count() {
    ALLOCATIONS.with(|slot| {
        if let Some(count) = slot.get() {
            slot.set(Some(count + 1));
        }
    });
}

// SAFETY: this test-only hook records a thread-local integer and forwards the
// original pointer, layout and result unchanged to the system allocator.
unsafe impl GlobalAlloc for Watched {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        count();
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, p: *mut u8, layout: Layout) {
        count();
        unsafe { System.dealloc(p, layout) }
    }
}

#[global_allocator]
static ALLOCATOR: Watched = Watched;

fn controls(muted: bool) -> Controls {
    Controls {
        effect: Effect::Bypass.to_string(),
        gain: 1.0,
        monitor_gain: 0.25,
        intensity: 1.0,
        muted,
    }
}

fn setup(stable: bool, rate: u32) -> (Shared, Worker, Playback) {
    let state = Shared::default();
    state.update(controls(false)).unwrap();
    let mut worker = Worker::default();
    let send = worker.playback(Path::Send, rate, stable, &state).unwrap();
    (state, worker, send)
}

fn input(worker: &mut Worker, state: &Shared, value: f32) {
    let mut packet = Packet::empty();
    packet.data[..FRAMES].fill(value);
    packet.len = FRAMES;
    packet.sequence = state.frames.load(Relaxed) / FRAMES as u64;
    packet.epoch = state.epoch.load(Relaxed);
    worker.process(&packet, state).unwrap();
}

fn pads(worker: &mut Worker, state: Shared) -> Session {
    let (clips, player) = clips::channel();
    worker.clips = Some(player);
    Session {
        shared: Arc::new(state),
        clips,
        streams: Vec::new(),
        worker: None,
    }
}

#[test]
fn pads_mix_after_dsp_and_stop_without_dropping_queued_voice() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut monitor = worker
        .playback(Path::Monitor, 44_100, false, &state)
        .unwrap();
    let mut session = pads(&mut worker, state);
    let mut out = [0.0f32; FRAMES];
    let mut headphones = [0.0f32; 441];
    session.play_clip(vec![0.6; 48_000].into(), 0.5).unwrap();
    for _ in 0..8 {
        input(&mut worker, &session.shared, 0.2);
        send.write(&mut out, 1, &session.shared);
        monitor.write(&mut headphones, 1, &session.shared);
    }
    assert!((session.stats().send_peak - 0.5).abs() < 0.01);
    assert!((session.stats().monitor_peak - 0.125).abs() < 0.01);
    session.stop_clips();
    for _ in 0..10 {
        input(&mut worker, &session.shared, 0.2);
        send.write(&mut out, 1, &session.shared);
        monitor.write(&mut headphones, 1, &session.shared);
        assert!(out.iter().all(|x| (x - 0.2).abs() < 0.01));
        assert!(headphones.iter().all(|x| (x - 0.05).abs() < 0.01));
    }
    assert_eq!(session.stats().underruns, 0);
    assert_eq!(session.stats().overruns, 0);
}

#[test]
fn mute_discards_active_and_pending_pads_on_both_paths_across_rapid_toggles() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut monitor = worker
        .playback(Path::Monitor, 48_000, false, &state)
        .unwrap();
    let mut session = pads(&mut worker, state);
    let mut out = [0.0f32; FRAMES];
    let clip: Arc<[f32]> = vec![0.4; 4_800].into();
    session.play_clip(clip.clone(), 0.8).unwrap();
    for _ in 0..6 {
        input(&mut worker, &session.shared, 0.);
        send.write(&mut out, 1, &session.shared);
        monitor.write(&mut out, 1, &session.shared);
    }
    assert!(session.stats().send_peak > 0.3 && session.stats().monitor_peak > 0.07);
    session.play_clip(clip.clone(), 0.9).unwrap();
    session.set_controls(controls(true)).unwrap();
    assert!(session.play_clip(clip, 1.).is_err());
    session.set_controls(controls(false)).unwrap();
    for _ in 0..16 {
        input(&mut worker, &session.shared, 0.);
        send.write(&mut out, 1, &session.shared);
        assert!(out.iter().all(|x| x.abs() < 1e-6));
        monitor.write(&mut out, 1, &session.shared);
        assert!(out.iter().all(|x| x.abs() < 1e-6));
    }
    assert!(send.playing && monitor.playing);
}

#[test]
fn preview_only_pad_is_not_pitch_shifted_and_retires_without_allocations() {
    let state = Shared::default();
    state
        .update(Controls {
            effect: "deep".into(),
            ..controls(false)
        })
        .unwrap();
    let mut worker = Worker::default();
    let mut monitor = worker
        .playback(Path::Monitor, 48_000, false, &state)
        .unwrap();
    let mut session = pads(&mut worker, state);
    let mut out = [0.0f32; FRAMES];
    let clip: Arc<[f32]> = vec![0.4; 2_400].into();
    let weak = Arc::downgrade(&clip);
    session.play_clip(clip, 1.).unwrap();
    for i in 0..13 {
        ALLOCATIONS.set(Some(0));
        input(&mut worker, &session.shared, 0.);
        monitor.write(&mut out, 1, &session.shared);
        let count = ALLOCATIONS.replace(None);
        assert_eq!(count, Some(0));
        if i == FAST {
            assert!((out[240] - 0.1).abs() < 0.005);
        }
        if i >= 10 {
            assert!(out.iter().all(|x| x.abs() < 1e-6));
        }
    }
    // The control thread, never the DSP worker, releases the last PCM reference.
    assert!(weak.upgrade().is_some());
    session.play_clip(vec![0.; 2_400].into(), 0.).unwrap();
    assert!(weak.upgrade().is_none());
}

#[test]
fn invalid_pads_and_excessive_triggers_are_rejected() {
    let (state, mut worker, _send) = setup(false, 48_000);
    let mut session = pads(&mut worker, state);
    for (n, sample, gain) in [
        (2_399, 0., 1.),
        (960_001, 0., 1.),
        (2_400, f32::NAN, 0.),
        (2_400, -1.1, 0.4),
        (2_400, 0., -1.),
        (2_400, 0., f32::INFINITY),
    ] {
        assert!(session.play_clip(vec![sample; n].into(), gain).is_err());
    }
    let clip: Arc<[f32]> = vec![1.0; 2_400].into();
    for _ in 0..8 {
        session.play_clip(clip.clone(), 1.).unwrap();
    }
    assert!(session.play_clip(clip.clone(), 1.).is_err());
    input(&mut worker, &session.shared, 0.);
    session.play_clip(clip, 1.).unwrap();
}

#[test]
fn only_send_rebuffers_after_stall() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut monitor = worker
        .playback(Path::Monitor, 48_000, true, &state)
        .unwrap();
    let mut out = [0.0f32; FRAMES];
    for _ in 0..8 {
        send.write(&mut out, 1, &state);
    }
    assert_eq!(state.snapshot().underruns, 0);
    for i in 0..FAST {
        input(&mut worker, &state, 0.2);
        send.write(&mut out, 1, &state);
        assert_eq!(send.playing, i == FAST - 1);
        monitor.write(&mut out, 1, &state);
    }
    for _ in 0..FAST {
        send.write(&mut out, 1, &state);
    }
    assert_eq!(state.snapshot().underruns, 1);
    assert_eq!(send.prefill, STABLE);
    assert_eq!(monitor.prefill, FAST);
    for i in 0..STABLE {
        input(&mut worker, &state, 0.2);
        send.write(&mut out, 1, &state);
        assert_eq!(send.playing, i == STABLE - 1);
        monitor.write(&mut out, 1, &state);
        assert!(state.snapshot().monitor_peak > 0.04);
    }
}

#[test]
fn emergency_mute_flushes_pending_audio_even_if_unmuted_between_callbacks() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut monitor = worker
        .playback(Path::Monitor, 48_000, false, &state)
        .unwrap();
    let mut out = [0.0f32; FRAMES];
    for _ in 0..7 {
        input(&mut worker, &state, 0.6);
        send.write(&mut out, 1, &state);
        monitor.write(&mut out, 1, &state);
    }
    assert!(state.snapshot().send_peak > 0.5);
    let bad = Controls {
        gain: f32::NAN,
        ..controls(true)
    };
    assert!(state.update(bad).is_err());
    input(&mut worker, &state, 0.6);
    monitor.write(&mut out, 1, &state);
    assert!(state.snapshot().monitor_peak > 0.1);
    assert_eq!(state.snapshot().send_peak, 0.);
    assert!(
        state
            .update(Controls {
                monitor_gain: 1.,
                ..controls(false)
            })
            .is_err()
    );
    assert_eq!(state.epoch.load(Acquire) & 1, 1);
    state.update(controls(false)).unwrap();
    for i in 0..10 {
        input(&mut worker, &state, 0.);
        send.write(&mut out, 1, &state);
        assert!(
            out.iter().all(|sample| sample.abs() < 1e-6),
            "replayed on block {i}"
        );
        monitor.write(&mut out, 1, &state);
    }
    assert!(send.playing);
    state.update(controls(true)).unwrap();
    send.write(&mut out, 1, &state);
    assert!(out.iter().all(|sample| *sample == 0.0));
}

#[test]
fn leaving_bypass_discards_queued_dry_speech() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut out = [0.0f32; FRAMES];
    for _ in 0..7 {
        input(&mut worker, &state, 0.5);
        send.write(&mut out, 1, &state);
    }
    assert!(state.snapshot().send_peak > 0.4);
    state
        .update(Controls {
            effect: "radio".into(),
            ..controls(false)
        })
        .unwrap();
    send.write(&mut out, 1, &state);
    assert!(out.iter().all(|x| *x == 0.0));
    assert!(send.packets.is_empty());
}

#[test]
fn stalled_monitor_never_holds_up_sender() {
    let (state, mut worker, mut send) = setup(false, 48_000);
    let mut monitor = worker
        .playback(Path::Monitor, 48_000, false, &state)
        .unwrap();
    let mut out = [0.0f32; FRAMES];
    for i in 0..40 {
        input(&mut worker, &state, 0.2);
        send.write(&mut out, 1, &state);
        if i >= FAST {
            assert!(state.snapshot().send_peak > 0.1);
        }
    }
    assert!(state.snapshot().overruns > 0);
    assert_eq!(state.snapshot().underruns, 0);
    monitor.write(&mut out, 1, &state);
    assert!(monitor.packets.slots() <= FAST);
}

#[test]
fn converters_handle_variable_quantum_stereo_and_integer_formats_without_callback_allocations() {
    for rate in [44_100, 48_000, 96_000] {
        let (state, mut worker, mut send) = setup(false, rate);
        let mut capture = worker.capture(rate).unwrap();
        let n = rate as usize / 100;
        let mut source = [0i16; MAX * 2];
        for frame in source.as_chunks_mut::<2>().0 {
            frame[0] = -8192;
            frame[1] = 8192;
        }
        let mut output = [0i16; MAX * 2];
        for i in 0..12 {
            ALLOCATIONS.set(Some(0));
            capture.read(&source[..510], 2, &state);
            capture.read(&source[510..2 * n], 2, &state);
            let count = ALLOCATIONS.replace(None);
            assert_eq!(count, Some(0));
            let packet = worker.input.as_mut().unwrap().packets.pop().unwrap();
            assert_eq!(packet.len, n);
            assert!(packet.data[..n].iter().all(|s| *s == -0.25));
            worker.process(&packet, &state).unwrap();
            ALLOCATIONS.set(Some(0));
            send.write(&mut output[..318], 2, &state);
            send.write(&mut output[318..2 * n], 2, &state);
            let count = ALLOCATIONS.replace(None);
            assert_eq!(count, Some(0));
            if i > FAST + 1 {
                assert!(
                    output[..2 * n]
                        .as_chunks::<2>()
                        .0
                        .iter()
                        .all(|f| f[0] == f[1] && f[0] < -6000)
                );
            }
        }
        assert_eq!(state.snapshot().underruns, 0);
        assert_eq!(state.snapshot().frames, 12 * 480);
    }
}

fn simulate(rate: u32, ppm: i32, stable: bool, stall: usize, ticks: usize) {
    let (state, mut worker, mut send) = setup(stable, rate);
    let n = rate as usize / 100;
    let mut packet = Packet::empty();
    for (i, sample) in packet.data[..FRAMES].iter_mut().enumerate() {
        *sample = 0.2 * (i as f32 * std::f32::consts::TAU / 120.).sin();
    }
    packet.len = FRAMES;
    let mut out = [0.0f32; MAX];
    let mut supplied = 0;
    let mut silent = 0;
    for tick in 0..ticks {
        let due = (tick as f64 / (1.0 + ppm as f64 * 1e-6)) as usize + 1;
        if !(600..600 + stall).contains(&(tick % 1000)) {
            while supplied < due {
                packet.captured = Instant::now();
                packet.sequence = supplied as u64;
                worker.process(&packet, &state).unwrap();
                supplied += 1;
            }
        }
        send.write(&mut out[..n], 1, &state);
        if tick > 8 && out[..n].iter().all(|x| x.abs() < 0.01) {
            silent += 1;
        }
        assert!(out[..n].iter().all(|x| x.is_finite() && x.abs() <= 0.98));
    }
    let stats = state.snapshot();
    let fallback = !stable && stall == 5;
    assert_eq!(
        stats.underruns,
        u64::from(fallback),
        "rate {rate}, ppm {ppm}, stall {stall}, {stats:?}"
    );
    assert_eq!(stats.overruns, 0);
    assert!(stats.send_drift_ppm.abs() <= 900.0);
    assert!(stats.send_queue_ms < 90.0);
    assert!(silent <= if fallback { 8 } else { 0 });
}

#[test]
fn short_and_long_stalls() {
    simulate(44_100, 100, false, 2, 800);
    simulate(48_000, -100, false, 5, 800);
    simulate(96_000, 300, true, 5, 800);
}

#[test]
#[ignore = "accelerated 108-minute matrix, run in release mode"]
fn independent_clocks() {
    for rate in [44_100, 48_000, 96_000] {
        for ppm in [-300, -100, 100, 300] {
            for (stable, stall) in [(false, 2), (false, 5), (true, 5)] {
                simulate(rate, ppm, stable, stall, 18_000);
            }
        }
    }
}

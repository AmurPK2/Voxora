//! Prepare the optional headphone branch on the control thread, swap only
//! at a processing boundary, and return the retired DSP state for disposal.
use super::*;

pub(in crate::pipeline) struct Updates {
    incoming: Consumer<Option<Output>>,
    retired: Producer<Option<Output>>,
}

pub(crate) struct MonitorControl {
    submit: Producer<Option<Output>>,
    reclaim: Consumer<Option<Output>>,
    pending: bool,
    send_id: String,
    id: Option<String>,
    stream: Option<cpal::Stream>,
}

impl Worker {
    pub(crate) fn monitor_control(
        &mut self,
        send_id: String,
        id: Option<String>,
        stream: Option<cpal::Stream>,
    ) -> MonitorControl {
        let (submit, incoming) = RingBuffer::new(1);
        let (retired, reclaim) = RingBuffer::new(1);
        self.outputs.reserve(1);
        self.monitor_changes = Some(Updates { incoming, retired });
        MonitorControl {
            submit,
            reclaim,
            pending: false,
            send_id,
            id,
            stream,
        }
    }
}

impl Updates {
    pub(super) fn apply(&mut self, outputs: &mut Vec<Output>) {
        if self.retired.is_full() {
            return;
        }
        let Ok(next) = self.incoming.pop() else {
            return;
        };
        // Only sessions that already have a send output install this channel.
        // That output remains at index zero throughout the session.
        let mut old = if outputs.len() > 1 {
            outputs.pop()
        } else {
            None
        };
        if let Some(output) = &mut old
            && let Some(tape) = &mut output.tape
        {
            tape.erase();
        }
        if let Some(output) = next {
            outputs.push(output);
        }
        // Exactly one producer. Capacity was checked before pop.
        let _ = self.retired.push(old);
    }
}

impl MonitorControl {
    pub(crate) fn start(&self) -> Result<(), String> {
        if let Some(stream) = &self.stream {
            stream
                .play()
                .map_err(|e| format!("Cannot start headphones. {e}"))?;
        }
        Ok(())
    }

    fn settled(&mut self) -> bool {
        if self.pending && self.reclaim.pop().is_ok() {
            self.pending = false;
        }
        !self.pending
    }

    pub(crate) fn ready(&mut self) -> bool {
        self.settled() && self.stream.is_some()
    }

    pub(crate) fn replace(
        &mut self,
        id: Option<String>,
        state: &Arc<Shared>,
    ) -> Result<(), String> {
        if self.id == id {
            return Ok(());
        }
        if id.as_ref() == Some(&self.send_id) {
            return Err("Use separate devices for headphones and send.".into());
        }
        if !self.settled() {
            return Err("Wait for the previous headphone change.".into());
        }
        let (stream, output) = if let Some(endpoint) = &id {
            // No input or send handle is opened when switching headphones.
            let route = Route {
                input: None,
                send: None,
                monitor: Some(endpoint.clone()),
                stable: false,
            };
            let (mut streams, mut prepared) = backend::prepare(route, state)?;
            let stream = streams.pop().ok_or("Missing headphone output.")?;
            stream
                .play()
                .map_err(|e| format!("Cannot start headphones. {e}"))?;
            (Some(stream), prepared.outputs.pop())
        } else {
            (None, None)
        };
        state.review.clear();
        self.submit
            .push(output)
            .map_err(|_| "Headphone switch unavailable.")?;
        self.pending = true;
        self.stream = stream;
        self.id = id;
        state.monitor.peak.store(0, Relaxed);
        state.monitor.queued.store(0, Relaxed);
        state.monitor.drift.store(0, Relaxed);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn output_block(
        worker: &mut Worker,
        shared: &Shared,
        value: f32,
        tx: &mut Playback,
        hp: &mut Playback,
    ) -> (f32, f32) {
        let mut input = Packet::empty();
        input.data[..FRAMES].fill(value);
        input.len = FRAMES;
        input.sequence = shared.frames.load(Relaxed) / FRAMES as u64;
        input.epoch = shared.epoch.load(Acquire);
        worker.process(&input, shared).unwrap();
        let mut send = [0.; FRAMES];
        let mut monitor = [0.; 441];
        tx.write::<f32>(&mut send, 1, shared);
        hp.write::<f32>(&mut monitor, 1, shared);
        (send[240], monitor[220])
    }

    fn settings() -> Controls {
        Controls {
            effect: "bypass".into(),
            input_hz: 125.,
            gain: 1.,
            intensity: 1.,
            monitor_gain: 0.25,
            muted: false,
        }
    }

    #[test]
    fn private_replay_cannot_replace_live_send_or_survive_mute() {
        let shared = Shared::default();
        shared.update(settings()).unwrap();
        let mut worker = Worker::default();
        let mut tx = worker.playback(Path::Send, 48000, false, &shared).unwrap();
        let mut hp = worker
            .playback(Path::Monitor, 44100, false, &shared)
            .unwrap();
        let mut pump = |v| output_block(&mut worker, &shared, v, &mut tx, &mut hp);
        shared.review.command(ReviewAction::Record).unwrap();
        for _ in 0..500 {
            pump(0.4);
        }
        assert_eq!(shared.snapshot().review_state, ReviewState::Ready);
        // Move live speech to the opposite polarity before pressing play.
        for _ in 0..10 {
            pump(-0.2);
        }
        shared.review.command(ReviewAction::Play).unwrap();
        for n in 0..500 {
            let (live, headset) = pump(-0.2);
            assert!((live + 0.2).abs() < 0.005, "replay leaked at {n}");
            if n > 8 {
                assert!(
                    (headset - 0.1).abs() < 0.005,
                    "monitor did not receive the private take"
                );
            }
        }
        for _ in 0..10 {
            pump(-0.2);
        }
        assert!((pump(-0.2).1 + 0.05).abs() < 0.005);
        shared.review.command(ReviewAction::Play).unwrap();
        for _ in 0..8 {
            pump(-0.2);
        }
        shared
            .update(Controls {
                muted: true,
                ..settings()
            })
            .unwrap();
        assert_eq!(shared.snapshot().review_state, ReviewState::Empty);
        for _ in 0..16 {
            let (live, hp) = pump(-0.2);
            assert_eq!(live, 0.);
            assert!(hp <= 0.001, "replay leaked after mute");
        }
        assert!(shared.review.command(ReviewAction::Play).is_err());
    }

    #[test]
    fn adding_then_removing_headphones_keeps_the_sender_clock_and_level() {
        let shared = Arc::new(Shared::default());
        shared.update(settings()).unwrap();
        let mut worker = Worker::default();
        let mut tx = worker.playback(Path::Send, 48000, false, &shared).unwrap();
        let mut control = worker.monitor_control("sender".into(), None, None);
        let mut prepared = Worker::default();
        let mut hp = prepared
            .playback(Path::Monitor, 44100, false, &shared)
            .unwrap();
        assert!(control.replace(Some("sender".into()), &shared).is_err());
        for n in 0..80 {
            if n == 20 || n == 60 {
                assert!(control.settled());
                assert!(control.submit.push(prepared.outputs.pop()).is_ok());
                control.pending = true;
            }
            let (send, monitor) = output_block(&mut worker, &shared, 0.32, &mut tx, &mut hp);
            if n >= 6 {
                assert!((send - 0.32).abs() < 0.005);
            }
            if (30..60).contains(&n) {
                assert!((monitor - 0.08).abs() < 0.005);
            }
            if n >= 60 {
                assert_eq!(worker.outputs.len(), 1);
            }
        }
        assert!(control.settled());
        assert_eq!(shared.frames.load(Relaxed), 80 * 480);
        assert_eq!(shared.send.prefill.load(Relaxed), FAST as u32);
    }

    #[test]
    fn turning_off_monitor_cancels_an_unfinished_take() {
        let shared = Shared::default();
        shared.update(settings()).unwrap();
        shared.review.command(ReviewAction::Record).unwrap();
        shared
            .update(Controls {
                monitor_gain: 0.,
                ..settings()
            })
            .unwrap();
        assert_eq!(shared.review.snapshot(), (ReviewState::Empty, 0, None));
    }
}

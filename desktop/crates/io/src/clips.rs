//! One clip at a time, decoded and owned outside the device callbacks.
//! The control thread reclaims retired PCM buffers through a second SPSC.
use super::*;
use rtrb::{Consumer, Producer, RingBuffer};
use voxora_core::Block;

const LIMIT: usize = 8;

struct Clip {
    samples: Arc<[f32]>,
    gain: f32,
    cursor: usize,
    generation: u64,
}

pub(super) struct Sender {
    commands: Producer<Clip>,
    retired: Consumer<Clip>,
    outstanding: usize,
}

pub(super) struct Player {
    commands: Consumer<Clip>,
    retired: Producer<Clip>,
    active: Option<Clip>,
    generation: u64,
}

pub(super) struct Pad {
    pub audio: Block,
    pub generation: u64,
}

pub(super) fn channel() -> (Sender, Player) {
    let (send, receive) = RingBuffer::new(LIMIT);
    let (release, retired) = RingBuffer::new(LIMIT);
    (
        Sender {
            commands: send,
            retired,
            outstanding: 0,
        },
        Player {
            commands: receive,
            retired: release,
            active: None,
            generation: 0,
        },
    )
}

impl Sender {
    pub fn enqueue(
        &mut self,
        state: &Shared,
        samples: Arc<[f32]>,
        gain: f32,
    ) -> Result<(), String> {
        let generation = state.clip_generation.load(Acquire);
        if !state.running() || state.epoch.load(Acquire) & 1 != 0 {
            return Err("Start an unmuted voice or preview before playing a pad.".into());
        }
        if !(2_400..=960_000).contains(&samples.len())
            || !(0.0..=1.0).contains(&gain)
            || samples.iter().any(|x| !(-1.0..=1.0).contains(x))
        {
            return Err(
                "Use 50 ms to 20 seconds of normalized mono 48 kHz audio and gain 0–1.".into(),
            );
        }
        while self.retired.pop().is_ok() {
            self.outstanding -= 1;
        }
        if self.outstanding == LIMIT {
            return Err("Pads pressed too quickly. Let the next audio block start.".into());
        }
        self.commands
            .push(Clip {
                samples,
                gain,
                generation,
                cursor: 0,
            })
            .map_err(|_| "Soundboard is busy.")?;
        self.outstanding += 1;
        Ok(())
    }
}

impl Player {
    fn retire(&mut self) {
        if let Some(clip) = self.active.take() {
            // Each outstanding command reserves one return slot before submission.
            let returned = self.retired.push(clip);
            debug_assert!(returned.is_ok());
        }
    }

    pub fn next(&mut self, state: &Shared) -> Pad {
        let generation = state.clip_generation.load(Acquire);
        let mut pad = Pad {
            audio: [0.; 480],
            generation: self.generation,
        };
        if generation != self.generation {
            self.retire();
            self.generation = generation;
            // Mark this whole block obsolete. The shared sinc resampler needs
            // one voice-only block to overwrite the preceding 64-tap clip tail.
            return pad;
        }
        for _ in 0..LIMIT {
            if self
                .commands
                .peek()
                .is_ok_and(|next| next.generation > generation)
            {
                break;
            }
            let Ok(next) = self.commands.pop() else { break };
            self.retire();
            self.active = Some(next);
        }
        let Some(clip) = self.active.as_mut() else {
            return pad;
        };
        if clip.generation != generation || state.epoch.load(Acquire) & 1 != 0 {
            self.retire();
            return pad;
        }
        let length = clip.samples.len();
        let count = (length - clip.cursor).min(pad.audio.len());
        for frame in &mut pad.audio[..count] {
            // Short tapers also handle imported WAVs cut at nonzero crossings.
            let edge = clip.cursor.min(length - clip.cursor - 1).min(120);
            *frame = clip.samples[clip.cursor] * clip.gain * (edge as f32 / 120.);
            clip.cursor += 1;
        }
        if clip.cursor == length {
            self.retire();
        }
        pad
    }
}

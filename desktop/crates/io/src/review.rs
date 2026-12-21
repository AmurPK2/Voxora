//! Short private take on the headphone branch. Audio never leaves this
//! branch. A single atomic publishes the phase, block count and optional
//! pitch suggestion together, so Clear also revokes an in-flight estimate.
use serde::{Deserialize, Serialize};
use std::sync::atomic::{
    AtomicU64,
    Ordering::{AcqRel, Acquire, Release},
};
use voxora_core::{Block, PitchTracker};

const BLOCKS: usize = 500;
const PHASE_MASK: u64 = 3;
// 2 phase bits, 9 count bits (0–500), 9 pitch bits (0 or 75–300 Hz).
const PITCH: u64 = 1 << 11;
const SERIAL: u64 = 1 << 20;
const PITCH_MASK: u64 = SERIAL - PITCH;
const EMPTY: u64 = 0;
const RECORDING: u64 = 1;
const READY: u64 = 2;
const PLAYING: u64 = 3;

#[derive(Debug, Copy, Clone, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ReviewAction {
    Record,
    Play,
    Clear,
}

#[derive(Default, Debug, PartialEq, Eq, Serialize, Deserialize, Clone, Copy)]
#[serde(rename_all = "lowercase")]
pub enum ReviewState {
    #[default]
    Empty,
    Recording,
    Ready,
    Playing,
}

// One atomic transition per block prevents a delayed completion from undoing
// a concurrent Clear, even if another recording has already been armed.
#[derive(Default)]
pub(super) struct Transport {
    word: AtomicU64,
    invalidation: AtomicU64,
}

fn offset(word: u64) -> usize {
    ((word & (PITCH - 1)) >> 2) as usize
}

impl Transport {
    pub fn generation(&self) -> u64 {
        self.invalidation.load(Acquire)
    }
    pub fn recording(&self) -> u64 {
        let word = self.word.load(Acquire);
        if word & PHASE_MASK == RECORDING {
            word & !(SERIAL - 1)
        } else {
            0
        }
    }
    pub fn snapshot(&self) -> (ReviewState, u32, Option<f32>) {
        let word = self.word.load(Acquire);
        let state = match word & PHASE_MASK {
            RECORDING => ReviewState::Recording,
            READY => ReviewState::Ready,
            PLAYING => ReviewState::Playing,
            _ => ReviewState::Empty,
        };
        let hz = (word & PITCH_MASK) / PITCH;
        let pitch = (matches!(state, ReviewState::Ready | ReviewState::Playing) && hz != 0)
            .then_some(hz as f32);
        (state, offset(word) as u32 * 10, pitch)
    }

    pub fn clear(&self) {
        self.clear_tape(false);
    }

    /// Flush queued headphone packets on voice swaps even with an empty tape.
    pub fn invalidate(&self) {
        self.clear_tape(true);
    }

    fn clear_tape(&self, flush: bool) {
        let word = self.word.load(Acquire);
        // Commands have one writer. Only that writer can advance the serial.
        self.word
            .store((word & !(SERIAL - 1)).wrapping_add(SERIAL), Release);
        if flush || word & PHASE_MASK != EMPTY {
            self.invalidation.fetch_add(2, AcqRel);
        }
    }

    pub fn command(&self, action: ReviewAction) -> Result<(), String> {
        let old = self.word.load(Acquire);
        let phase = old & PHASE_MASK;
        let next = match action {
            ReviewAction::Clear => {
                self.clear();
                return Ok(());
            }
            ReviewAction::Play if phase == READY => PLAYING | (old & PITCH_MASK),
            ReviewAction::Play => return Err("Record a complete take first.".into()),
            ReviewAction::Record if phase == READY || phase == EMPTY => RECORDING,
            ReviewAction::Record => return Err("Clear or finish the current take first.".into()),
        };
        self.word
            .compare_exchange(
                old,
                (old & !(SERIAL - 1)).wrapping_add(SERIAL) | next,
                AcqRel,
                Acquire,
            )
            .map(|_| ())
            .map_err(|_| "Voice test changed. Try again.".into())
    }
}

pub(super) struct Tape {
    blocks: Vec<Block>,
    used: bool,
    tracker: PitchTracker,
}

impl Tape {
    pub fn new() -> Self {
        Self {
            blocks: vec![[0.; 480]; BLOCKS],
            used: false,
            tracker: PitchTracker::default(),
        }
    }
    pub fn erase(&mut self) {
        if self.used {
            self.blocks.fill([0.; 480]);
            self.tracker.reset();
            self.used = false;
        }
    }

    /// Called exclusively after the monitor DSP, before pad mixing. Playback
    /// replaces the monitor for exactly five seconds. Live DSP stays warm.
    pub fn step(
        &mut self,
        transport: &Transport,
        block: &mut Block,
        generation: u64,
        calibration: Option<(&Block, u64)>,
    ) {
        let word = transport.word.load(Acquire);
        if generation != transport.generation() {
            return;
        }
        let phase = word & PHASE_MASK;
        let i = offset(word);
        let mut pitch = word & PITCH_MASK;
        match phase {
            RECORDING => {
                if let Some((mono, recording)) = calibration {
                    // An input block can predate the command even when the
                    // worker sees RECORDING. Exclude partial and queued audio.
                    if recording != word & !(SERIAL - 1) {
                        return;
                    }
                    if i == 0 {
                        self.tracker.reset();
                    }
                    self.tracker.push(mono);
                    if i + 1 == BLOCKS {
                        pitch = self.tracker.estimate().unwrap_or(0.) as u64 * PITCH;
                        self.tracker.reset();
                    }
                }
                self.blocks[i] = *block;
                self.used = true;
            }
            PLAYING => {
                *block = self.blocks[i];
                if i == 0 || i + 1 == BLOCKS {
                    for (n, sample) in block.iter_mut().enumerate() {
                        let k = if i == 0 { n } else { 479 - n };
                        *sample *= (k as f32 / 144.).min(1.);
                    }
                }
            }
            EMPTY if self.used => {
                self.erase();
                return;
            }
            _ => return,
        }
        let next = if i + 1 == BLOCKS { READY } else { phase };
        let updated = (word & !(SERIAL - 1)) | pitch | (((i + 1) as u64) << 2) | next;
        if transport
            .word
            .compare_exchange(word, updated, AcqRel, Acquire)
            .is_err()
            && phase == PLAYING
        {
            block.fill(0.);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_explicitly_armed_audio_can_be_replayed() {
        let bus = Transport::default();
        let mut tape = Tape::new();
        let mut dry = [0.3; 480];
        tape.step(&bus, &mut dry, bus.generation(), None);
        assert!(!tape.used);
        assert!(bus.command(ReviewAction::Play).is_err());
        bus.command(ReviewAction::Record).unwrap();
        for _ in 0..499 {
            tape.step(&bus, &mut dry, bus.generation(), None);
        }
        assert_eq!(bus.snapshot(), (ReviewState::Recording, 4990, None));
        assert!(bus.command(ReviewAction::Play).is_err());
        tape.step(&bus, &mut dry, bus.generation(), None);
        assert_eq!(bus.snapshot(), (ReviewState::Ready, 5000, None));
        bus.command(ReviewAction::Play).unwrap();
        for _ in 0..500 {
            let mut current = [-0.2; 480];
            tape.step(&bus, &mut current, bus.generation(), None);
            assert_eq!(current[240], 0.3);
        }
        assert_eq!(bus.snapshot(), (ReviewState::Ready, 5000, None));
        bus.clear();
        tape.step(&bus, &mut dry, bus.generation(), None);
        assert!(tape.blocks.iter().flatten().all(|x| *x == 0.));
        assert_eq!(bus.snapshot(), (ReviewState::Empty, 0, None));
    }
}

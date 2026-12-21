//! Short private take on the headphone branch. Audio never leaves this
//! branch. The control thread exchanges only a phase and block count.
use serde::{Deserialize, Serialize};
use std::sync::atomic::{
    AtomicU64,
    Ordering::{AcqRel, Acquire, Release},
};
use voxora_core::Block;

const BLOCKS: usize = 500;
const PHASE_MASK: u64 = 3;
const SERIAL: u64 = 1 << 16;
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
    ((word & (SERIAL - 1)) >> 2) as usize
}

impl Transport {
    pub fn generation(&self) -> u64 {
        self.invalidation.load(Acquire)
    }
    pub fn snapshot(&self) -> (ReviewState, u32) {
        let word = self.word.load(Acquire);
        let state = match word & PHASE_MASK {
            RECORDING => ReviewState::Recording,
            READY => ReviewState::Ready,
            PLAYING => ReviewState::Playing,
            _ => ReviewState::Empty,
        };
        (state, offset(word) as u32 * 10)
    }

    pub fn clear(&self) {
        let word = self.word.load(Acquire);
        // Commands have one writer. The worker can change only phase/offset.
        self.word
            .store((word & !(SERIAL - 1)).wrapping_add(SERIAL), Release);
        if word & PHASE_MASK != EMPTY {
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
            ReviewAction::Play if phase == READY => PLAYING,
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
}

impl Tape {
    pub fn new() -> Self {
        Self {
            blocks: vec![[0.; 480]; BLOCKS],
            used: false,
        }
    }
    pub fn erase(&mut self) {
        if self.used {
            self.blocks.fill([0.; 480]);
            self.used = false;
        }
    }

    /// Called exclusively after the monitor DSP, before pad mixing. Playback
    /// replaces the monitor for exactly five seconds. Live DSP stays warm.
    pub fn step(&mut self, transport: &Transport, block: &mut Block) {
        let word = transport.word.load(Acquire);
        let phase = word & PHASE_MASK;
        let i = offset(word);
        match phase {
            RECORDING => {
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
        let updated = (word & !(SERIAL - 1)) | (((i + 1) as u64) << 2) | next;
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
        tape.step(&bus, &mut dry);
        assert!(!tape.used);
        assert!(bus.command(ReviewAction::Play).is_err());
        bus.command(ReviewAction::Record).unwrap();
        for _ in 0..499 {
            tape.step(&bus, &mut dry);
        }
        assert_eq!(bus.snapshot(), (ReviewState::Recording, 4990));
        assert!(bus.command(ReviewAction::Play).is_err());
        tape.step(&bus, &mut dry);
        assert_eq!(bus.snapshot(), (ReviewState::Ready, 5000));
        bus.command(ReviewAction::Play).unwrap();
        for _ in 0..500 {
            let mut current = [-0.2; 480];
            tape.step(&bus, &mut current);
            assert_eq!(current[240], 0.3);
        }
        assert_eq!(bus.snapshot(), (ReviewState::Ready, 5000));
        bus.clear();
        tape.step(&bus, &mut dry);
        assert!(tape.blocks.iter().flatten().all(|x| *x == 0.));
        assert_eq!(bus.snapshot(), (ReviewState::Empty, 0));
    }
}

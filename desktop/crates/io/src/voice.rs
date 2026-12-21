//! Prepared voices cross only at DSP block boundaries. The upper half of
//! Shared::preset holds a DSP index or an AI generation, the lower half the
//! intensity. A raced publication can yield silence, never another voice.
use super::*;
use rtrb::{Consumer, Producer, RingBuffer};
use std::time::Duration;
use voxora_core::Block;

pub(super) const AI_FLAG: u32 = 1 << 31;
const GUARD_BLOCKS: u8 = 15;

pub(super) trait Render: Send {
    fn id(&self) -> &str;
    fn input_hz(&self) -> f32;
    fn process(&mut self, input: &Block, out: &mut Block, clarity: f32)
    -> Result<(), &'static str>;
}

impl Render for voxora_ai::Renderer {
    fn id(&self) -> &str {
        voxora_ai::Renderer::id(self)
    }
    fn input_hz(&self) -> f32 {
        voxora_ai::Renderer::input_hz(self)
    }
    fn process(
        &mut self,
        input: &Block,
        out: &mut Block,
        clarity: f32,
    ) -> Result<(), &'static str> {
        voxora_ai::Renderer::process(self, input, out, clarity)
    }
}

type Prepared = Box<dyn Render>;

pub(super) fn boxed(renderer: voxora_ai::Renderer) -> Prepared {
    Box::new(renderer)
}

struct Swap {
    code: u32,
    renderer: Option<Prepared>,
}

pub(super) struct Control {
    submit: Producer<Swap>,
    reclaim: Consumer<Option<Prepared>>,
    pending: bool,
    current: Option<(&'static str, f32)>,
    serial: u32,
}

#[derive(Default)]
pub(super) struct Engine {
    changes: Option<(Consumer<Swap>, Producer<Option<Prepared>>)>,
    renderer: Option<Prepared>,
    code: u32,
    last_epoch: Option<u64>,
    silence: u8,
}

pub(super) fn channel() -> (Control, Engine) {
    let (submit, incoming) = RingBuffer::new(1);
    let (retire, reclaim) = RingBuffer::new(1);
    (
        Control {
            submit,
            reclaim,
            pending: false,
            current: None,
            serial: 0,
        },
        Engine {
            changes: Some((incoming, retire)),
            ..Engine::default()
        },
    )
}

impl Control {
    pub fn set(
        &mut self,
        state: &Shared,
        controls: Controls,
        ai: Option<Prepared>,
    ) -> Result<(), String> {
        state.check(&controls)?;
        let target = voxora_ai::find(&controls.effect).map(|v| (v.id, controls.input_hz));
        let code = if let Some((id, hz)) = target {
            match &ai {
                Some(engine) if engine.id() != id || engine.input_hz() != hz => {
                    return Err(
                        "The prepared model does not match this speaker or input pitch.".into(),
                    );
                }
                None if self.current != target => {
                    return Err("Load the selected AI voice for this input pitch first.".into());
                }
                Some(_) => AI_FLAG | self.serial.wrapping_add(1),
                None => AI_FLAG | self.serial,
            }
        } else {
            if ai.is_some() {
                return Err("Choose an AI voice before loading a model.".into());
            }
            let effect = controls.effect.parse::<Effect>()?;
            Effect::ALL
                .iter()
                .position(|e| *e == effect)
                .ok_or("Unknown effect.")? as u32
        };
        if self.pending && self.reclaim.pop().is_ok() {
            self.pending = false;
        }
        if self.current != target || ai.is_some() {
            if self.pending {
                return Err("Wait for the previous voice switch to finish.".into());
            }
            self.submit
                .push(Swap { code, renderer: ai })
                .map_err(|_| "Voice switch unavailable.")?;
            self.pending = true;
            self.current = target;
            if target.is_some() {
                self.serial = code & !AI_FLAG;
            }
        }
        state.publish(controls, code);
        Ok(())
    }
}

/// Both branches share this immutable main transform. Monitor replay and
/// pad mixing happen later, after copying the result to each branch.
pub(super) enum Main<'a> {
    Dsp(&'a Block, Effect, f32),
    Converted(&'a Block, bool),
}

fn measure(state: &Shared, elapsed: Duration) {
    let micros = elapsed.as_micros() as u64;
    state.ai_max_us.fetch_max(micros, Relaxed);
    if micros >= 10_000 {
        state.ai_misses.fetch_add(1, Relaxed);
    }
}

impl Engine {
    fn apply(&mut self) {
        let Some((incoming, retire)) = &mut self.changes else {
            return;
        };
        if retire.is_full() {
            return;
        }
        let Ok(next) = incoming.pop() else { return };
        // One producer, with a return slot reserved for every accepted swap.
        let old = std::mem::replace(&mut self.renderer, next.renderer);
        let returned = retire.push(old);
        debug_assert!(returned.is_ok());
        self.code = next.code;
        self.last_epoch = None;
        self.silence = 0;
    }

    pub fn render<'a>(
        &mut self,
        state: &Shared,
        input: &'a Block,
        out: &'a mut Block,
        epoch: u64,
        captured: Instant,
    ) -> Result<Option<Main<'a>>, ()> {
        let preset = state.preset.load(Acquire);
        self.apply();
        if state.epoch.load(Acquire) != epoch {
            return Ok(None);
        }
        let code = (preset >> 32) as u32;
        let intensity = f32::from_bits(preset as u32);
        if code & AI_FLAG == 0 {
            if self.renderer.is_some() {
                return Ok(None);
            }
            let effect = Effect::ALL.get(code as usize).ok_or(())?;
            return Ok(Some(Main::Dsp(input, *effect, intensity)));
        }
        if self.code != code {
            return Ok(None);
        }
        let Some(renderer) = &mut self.renderer else {
            return Err(());
        };
        if self
            .last_epoch
            .is_some_and(|previous| previous != epoch && epoch & 1 == 0)
        {
            // Flush up to 150 ms of model context with fresh capture blocks.
            // These are processed normally for the private monitor.
            self.silence = GUARD_BLOCKS;
        }
        self.last_epoch = Some(epoch);
        let start = Instant::now();
        let result = renderer.process(input, out, intensity);
        measure(state, start.elapsed());
        if (state.preset.load(Acquire) >> 32) as u32 != code {
            return Ok(None);
        }
        if result.is_err() || !out.iter().all(|value| value.is_finite()) {
            state.fault.store(AI_FAILED, Release);
            return Err(());
        }
        if state.epoch.load(Acquire) != epoch {
            return Ok(None);
        }
        if captured.elapsed() > Duration::from_millis(80) {
            state.overruns.fetch_add(1, Relaxed);
            out.fill(0.);
            return Ok(Some(Main::Converted(out, true)));
        }
        let suppress = self.silence != 0;
        self.silence = self.silence.saturating_sub(1);
        Ok(Some(Main::Converted(out, suppress)))
    }
}

#[test]
fn model_deadlines_are_separate_from_device_deadlines() {
    let state = Shared::default();
    for micros in [9_999, 10_000, 15_451, 170] {
        measure(&state, Duration::from_micros(micros));
    }
    let stats = state.snapshot();
    assert_eq!(stats.ai_max_us, 15_451);
    assert_eq!(stats.ai_misses, 2);
    assert_eq!(stats.deadline_misses, 0);
}

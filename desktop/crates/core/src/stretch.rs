//! Unique native ownership. Construction, processing, reset and destruction
//! belong on the worker, never the audio callback. Native exceptions yield
//! silence and latch a fault until reset. See src/stretch.cpp.
use crate::Block;
use std::{ffi::c_void, ptr::NonNull};

unsafe extern "C" {
    fn voxora_create() -> *mut c_void;
    fn voxora_destroy(handle: *mut c_void);
    fn voxora_clear(handle: *mut c_void) -> bool;
    fn voxora_shift(
        handle: *mut c_void,
        src: *const f32,
        dst: *mut f32,
        pitch: f32,
        formant: f32,
    ) -> bool;
}

pub(crate) struct Shifter {
    handle: Option<NonNull<c_void>>,
    healthy: bool,
}

// SAFETY: The native object owns plain in-memory DSP state only. It has
// no thread affinity, no callbacks and no global state. Access requires &mut.
unsafe impl Send for Shifter {}

impl Shifter {
    pub fn new() -> Self {
        // SAFETY: No arguments. A non-null return is owned until Drop.
        let handle = NonNull::new(unsafe { voxora_create() });
        Self {
            handle,
            healthy: handle.is_some(),
        }
    }

    pub fn reset(&mut self) {
        if let Some(handle) = self.handle {
            // SAFETY: This is the sole live owner and &mut excludes processing.
            self.healthy = unsafe { voxora_clear(handle.as_ptr()) };
        }
    }

    pub fn healthy(&self) -> bool {
        self.healthy
    }

    pub fn shift(&mut self, input: &Block, output: &mut Block, pitch: f32, formant: f32) -> bool {
        if let Some(handle) = self.handle.filter(|_| self.healthy) {
            // SAFETY: The live handle is exclusively borrowed. Both arrays
            // contain exactly 480 contiguous f32s, are disjoint and outlive
            // this synchronous 1-channel call, which retains neither pointer.
            self.healthy = unsafe {
                voxora_shift(
                    handle.as_ptr(),
                    input.as_ptr(),
                    output.as_mut_ptr(),
                    pitch,
                    formant,
                )
            } && output.iter().all(|x| x.is_finite());
        }
        self.healthy
    }
}

impl Drop for Shifter {
    fn drop(&mut self) {
        if let Some(handle) = self.handle {
            // SAFETY: The only destructor for this non-Clone handle.
            unsafe { voxora_destroy(handle.as_ptr()) };
        }
    }
}

#[test]
fn reset_clears_pending_voice() {
    let mut shift = Shifter::new();
    let mut block = [0.; 480];
    for _ in 0..8 {
        assert!(shift.shift(&[0.3; 480], &mut block, 6., 4.));
    }
    shift.reset();
    assert!(shift.healthy());
    for _ in 0..12 {
        assert!(shift.shift(&[0.; 480], &mut block, 6., 4.));
        assert!(block.iter().all(|v| v.abs() < 1e-6));
    }
}

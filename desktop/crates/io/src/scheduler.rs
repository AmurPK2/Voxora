//! A best-effort MMCSS registration belongs to the processing thread only.
//! No global timer, service configuration or process priority is changed.
use windows_sys::{
    Win32::{
        Foundation::HANDLE,
        System::Threading::{AvRevertMmThreadCharacteristics, AvSetMmThreadCharacteristicsW},
    },
    core::w,
};

// A HANDLE is a raw pointer, keeping this guard !Send and !Sync.
pub(super) struct AudioTask(HANDLE);

impl AudioTask {
    pub fn enter() -> Self {
        let mut index = 0;
        // SAFETY: static NUL-terminated task name and a valid mutable index for
        // this call. A missing or disabled MMCSS service returns a null handle.
        Self(unsafe { AvSetMmThreadCharacteristicsW(w!("Audio"), &mut index) })
    }
}

impl Drop for AudioTask {
    fn drop(&mut self) {
        if !self.0.is_null() {
            // SAFETY: unique registration, released once on the registering thread.
            unsafe {
                AvRevertMmThreadCharacteristics(self.0);
            }
        }
    }
}

//! Minimal Windows VST3 host for the single pinned Beatrice audio component.
//! No controller, plugin search path, GUI or arbitrary preset loading.
use super::{Verified, Voice};
use std::{
    collections::BTreeMap,
    ffi::c_void,
    io::{Cursor, Seek, SeekFrom},
    os::windows::ffi::OsStrExt,
    path::Path,
    ptr::null_mut,
    sync::Mutex,
};
use voxora_core::Block;
use vst3::{
    Class, ComPtr, ComWrapper, Interface,
    Steinberg::{Vst::*, *},
    uid,
};
use windows_sys::Win32::{
    Foundation::{FreeLibrary, HMODULE},
    System::LibraryLoader::{GetProcAddress, LOAD_LIBRARY_SEARCH_SYSTEM32, LoadLibraryExW},
};

const CID: TUID = uid(0xb0eabf53, 0xeaa94cc0, 0x8f52c995, 0x9d91057b);
type Entry = unsafe extern "system" fn() -> bool;
type Symbol = unsafe extern "system" fn() -> isize;
type Factory = unsafe extern "system" fn() -> *mut IPluginFactory;

// VST InitDll and ExitDll must balance even when two voices overlap during
// a live switch. Only construction and retirement touch this mutex.
static USERS: Mutex<BTreeMap<usize, usize>> = Mutex::new(BTreeMap::new());
struct Module(usize);

impl Module {
    fn open(path: &Path) -> Result<(Self, ComPtr<IPluginFactory>), String> {
        let name: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
        let mut users = USERS.lock().map_err(|_| "Voice loader unavailable")?;
        // SAFETY: verify() accepted the full plugin pack and returned an
        // absolute path. Only system DLLs may resolve as native dependencies.
        unsafe {
            let h = LoadLibraryExW(name.as_ptr(), null_mut(), LOAD_LIBRARY_SEARCH_SYSTEM32);
            if h.is_null() {
                return Err(format!(
                    "Windows could not open Beatrice. {}",
                    std::io::Error::last_os_error()
                ));
            }
            let (Some(init), Some(get), Some(_)) = (
                GetProcAddress(h, c"InitDll".as_ptr().cast()),
                GetProcAddress(h, c"GetPluginFactory".as_ptr().cast()),
                GetProcAddress(h, c"ExitDll".as_ptr().cast()),
            ) else {
                FreeLibrary(h);
                return Err("Missing Beatrice exports.".into());
            };
            let key = h as usize;
            if !users.contains_key(&key) && !std::mem::transmute::<Symbol, Entry>(init)() {
                FreeLibrary(h);
                return Err("Beatrice did not initialize.".into());
            }
            *users.entry(key).or_default() += 1;
            let factory = ComPtr::from_raw(std::mem::transmute::<Symbol, Factory>(get)());
            drop(users);
            let module = Self(key);
            let factory = factory.ok_or("No VST3 factory.")?;
            Ok((module, factory))
        }
    }
}
impl Drop for Module {
    fn drop(&mut self) {
        let mut users = USERS.lock().unwrap_or_else(|e| e.into_inner());
        let Some(count) = users.get_mut(&self.0) else {
            return;
        };
        *count -= 1;
        let last = *count == 0;
        if last {
            users.remove(&self.0);
        }
        let h = self.0 as HMODULE;
        // SAFETY: last field of Plugin. All pointers obtained from this
        // module are released before the final exit/unload call.
        unsafe {
            if last && let Some(exit) = GetProcAddress(h, c"ExitDll".as_ptr().cast()) {
                std::mem::transmute::<Symbol, Entry>(exit)();
            }
            FreeLibrary(h);
        }
    }
}

struct Host;
impl Class for Host {
    type Interfaces = (IHostApplication,);
}
#[allow(non_snake_case)]
impl IHostApplicationTrait for Host {
    unsafe fn getName(&self, out: *mut String128) -> tresult {
        if out.is_null() {
            return kInvalidArgument;
        }
        let mut name = [0; 128];
        for (ch, unit) in name.iter_mut().zip("Voxora".encode_utf16()) {
            *ch = unit;
        }
        // SAFETY: the host ABI provides a writable String128.
        unsafe {
            out.write(name);
        }
        kResultOk
    }
    unsafe fn createInstance(&self, _: *mut TUID, _: *mut TUID, obj: *mut *mut c_void) -> tresult {
        if !obj.is_null() {
            unsafe {
                obj.write(null_mut());
            }
        }
        kNoInterface
    }
}

struct State(Mutex<Cursor<Vec<u8>>>);
impl Class for State {
    type Interfaces = (IBStream,);
}
impl IBStreamTrait for State {
    unsafe fn read(&self, buf: *mut c_void, size: i32, count: *mut i32) -> tresult {
        if buf.is_null() || !(0..=1_048_576).contains(&size) {
            return kInvalidArgument;
        }
        let Ok(mut stream) = self.0.lock() else {
            return kResultFalse;
        };
        // The component may hand us uninitialised output memory. Copy to the
        // raw pointer directly without forming a reference to unread bytes.
        let pos = stream.position() as usize;
        let bytes = stream.get_ref();
        let n = (size as usize).min(bytes.len().saturating_sub(pos));
        if n > 0 {
            // SAFETY: our private component state cannot overlap the buffer
            // provided by the VST. Its size is at least n bytes.
            unsafe {
                std::ptr::copy_nonoverlapping(bytes.as_ptr().add(pos), buf.cast::<u8>(), n);
            }
            stream.set_position((pos + n) as u64);
        }
        if !count.is_null() {
            unsafe {
                count.write(n as i32);
            }
        }
        if n == size as usize {
            kResultOk
        } else {
            kResultFalse
        }
    }
    unsafe fn write(&self, _: *mut c_void, _: i32, _: *mut i32) -> tresult {
        kNotImplemented
    }
    unsafe fn seek(&self, pos: i64, mode: i32, out: *mut i64) -> tresult {
        let Ok(mut stream) = self.0.lock() else {
            return kResultFalse;
        };
        let from = match mode {
            0 if pos >= 0 => SeekFrom::Start(pos as u64),
            1 => SeekFrom::Current(pos),
            2 => SeekFrom::End(pos),
            _ => return kInvalidArgument,
        };
        let Ok(n) = stream.seek(from) else {
            return kResultFalse;
        };
        if !out.is_null() {
            unsafe {
                out.write(n as i64);
            }
        }
        kResultOk
    }
    unsafe fn tell(&self, pos: *mut i64) -> tresult {
        if pos.is_null() {
            return kInvalidArgument;
        }
        let Ok(stream) = self.0.lock() else {
            return kResultFalse;
        };
        unsafe {
            pos.write(stream.position() as i64);
        }
        kResultOk
    }
}

fn model_state(path: &Path, voice: Voice, pitch: f32) -> Result<ComPtr<IBStream>, String> {
    // This exact rc.3 component chunk matches 2.4 engine.py. These are real
    // model speaker numbers, separate from Voxora's local profile IDs.
    let bytes = path
        .to_str()
        .ok_or("The voice model path must be UTF-8.")?
        .as_bytes();
    if bytes.len() > 32768 {
        return Err("Voice path too long.".into());
    }
    let mut buf = vec![0u8; 4];
    buf.extend(1i16.to_le_bytes());
    buf.extend(2i32.to_le_bytes());
    buf.extend((bytes.len() as i32).to_le_bytes());
    buf.extend(bytes);
    buf.extend(2i16.to_le_bytes());
    buf.extend(0i32.to_le_bytes());
    buf.extend(voice.speaker.to_le_bytes());
    for (id, v) in [(3i16, voice.timbre), (4, pitch), (9, 1.), (14, 0.)] {
        buf.extend(id.to_le_bytes());
        buf.extend(1i32.to_le_bytes());
        buf.extend(f64::from(v).to_le_bytes());
    }
    let size = (buf.len() - 4) as i32;
    buf[..4].copy_from_slice(&size.to_le_bytes());
    Ok(ComWrapper::new(State(Mutex::new(Cursor::new(buf))))
        .to_com_ptr()
        .unwrap())
}

pub(super) struct Plugin {
    processing: bool,
    active: bool,
    initialized: bool,
    processor: ComPtr<IAudioProcessor>,
    component: ComPtr<IComponent>,
    _host: ComPtr<IHostApplication>,
    _module: Module,
}

fn check(status: tresult, label: &str) -> Result<(), String> {
    if status != kResultOk {
        Err(format!("Beatrice {label} failed ({status})."))
    } else {
        Ok(())
    }
}

impl Plugin {
    pub fn load(paths: Verified, voice: Voice, pitch: f32) -> Result<Self, String> {
        let state = model_state(&paths.model, voice, pitch)?;
        let (module, factory) = Module::open(&paths.plugin)?;
        let mut raw = null_mut();
        // SAFETY: the pinned factory returns a refcounted instance for
        // IComponent::IID. Its VST objects stay alive until before module drop.
        unsafe {
            check(
                factory.createInstance(CID.as_ptr(), IComponent::IID.as_ptr().cast(), &mut raw),
                "component",
            )?;
            drop(factory);
            let component =
                ComPtr::<IComponent>::from_raw(raw.cast()).ok_or("Missing component.")?;
            let processor = component
                .cast::<IAudioProcessor>()
                .ok_or("Missing audio processor.")?;
            let host = ComWrapper::new(Host)
                .to_com_ptr::<IHostApplication>()
                .unwrap();
            let mut plugin = Self {
                processing: false,
                active: false,
                initialized: false,
                processor,
                component,
                _host: host,
                _module: module,
            };
            let p = &plugin.processor;
            let c = &plugin.component;
            check(c.initialize(plugin._host.as_ptr().cast()), "initialization")?;
            plugin.initialized = true;
            let mut ins = SpeakerArr::kMono;
            let mut outs = ins;
            check(
                p.setBusArrangements(&mut ins, 1, &mut outs, 1),
                "mono audio",
            )?;
            check(p.canProcessSampleSize(0), "32-bit audio")?;
            let mut setup = ProcessSetup {
                processMode: 0,
                symbolicSampleSize: 0,
                maxSamplesPerBlock: 480,
                sampleRate: 48000.,
            };
            check(p.setupProcessing(&mut setup), "48 kHz setup")?;
            check(c.setState(state.as_ptr()), "model loading")?;
            for direction in [0, 1] {
                let mut arr = 0;
                check(p.getBusArrangement(direction, 0, &mut arr), "bus layout")?;
                if arr != SpeakerArr::kMono {
                    return Err("Beatrice requires a mono voice route.".into());
                }
                check(c.activateBus(0, direction, 0, 1), "audio bus")?;
            }
            check(c.setActive(1), "activation")?;
            plugin.active = true;
            let status = p.setProcessing(1);
            if status != kNotImplemented {
                check(status, "processing")?;
            }
            plugin.processing = true;
            Ok(plugin)
        }
    }

    pub fn process(&mut self, input: &mut Block, output: &mut Block) -> Result<(), &'static str> {
        let mut src = input.as_mut_ptr();
        let mut dst = output.as_mut_ptr();
        let mut from = AudioBusBuffers {
            numChannels: 1,
            silenceFlags: 0,
            __field0: AudioBusBuffers__type0 {
                channelBuffers32: &mut src,
            },
        };
        let mut to = AudioBusBuffers {
            numChannels: 1,
            silenceFlags: 0,
            __field0: AudioBusBuffers__type0 {
                channelBuffers32: &mut dst,
            },
        };
        let mut data = ProcessData {
            processMode: 0,
            symbolicSampleSize: 0,
            numSamples: 480,
            numInputs: 1,
            numOutputs: 1,
            inputs: &mut from,
            outputs: &mut to,
            inputParameterChanges: null_mut(),
            outputParameterChanges: null_mut(),
            inputEvents: null_mut(),
            outputEvents: null_mut(),
            processContext: null_mut(),
        };
        output.fill(0.);
        // SAFETY: unique, active processor. Both mono blocks and bus pointer
        // arrays are disjoint, valid for all 480 frames and never retained.
        if unsafe { self.processor.process(&mut data) } != kResultOk
            || !output.iter().all(|x| x.is_finite())
            || (output == input && input.iter().any(|x| x.abs() > 0.00001))
        {
            output.fill(0.);
            return Err("AI voice stopped. Select the pack again.");
        }
        Ok(())
    }
}
impl Drop for Plugin {
    fn drop(&mut self) {
        // SAFETY: no other owner is processing. Reverse only completed steps.
        unsafe {
            if self.processing {
                self.processor.setProcessing(0);
            }
            if self.active {
                self.component.setActive(0);
            }
            if self.initialized {
                self.component.terminate();
            }
        }
    }
}

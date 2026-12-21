//! Local, optional 2.4 voice packs.
mod catalog;
pub use catalog::*;
#[cfg(all(windows, target_arch = "x86_64"))]
mod host;
#[cfg(all(windows, target_arch = "x86_64"))]
mod speech;
use std::path::{Path, PathBuf};
use voxora_core::Block;

pub const SUPPORTED: bool = cfg!(all(windows, target_arch = "x86_64"));

pub fn discover() -> Option<PathBuf> {
    if let Some(path) = std::env::var_os("VOXORA_24_ROOT") {
        return Some(path.into());
    }
    if let Ok(exe) = std::env::current_exe()
        && let Some(folder) = exe.parent()
    {
        if let Ok(root) = std::fs::read_to_string(folder.join("voice-root.txt")) {
            let root = PathBuf::from(root.trim());
            if root.is_absolute() {
                return Some(root);
            }
        }
        if folder.join("model").is_dir() && folder.join("plugins").is_dir() {
            return Some(folder.into());
        }
    }
    let data = PathBuf::from(std::env::var_os("LOCALAPPDATA")?);
    [data.join("Programs/Voxora"), data.join("Voxora")]
        .into_iter()
        .find(|root| root.join("model").is_dir() && root.join("plugins").is_dir())
}

fn pitch(voice: Voice, hz: f32) -> f32 {
    let limit = if voice.group == "Anime" { 19. } else { 16. };
    ((24. * (voice.target_hz / hz).log2()).round_ties_even() * 0.5).clamp(-12., limit)
}

pub struct Renderer {
    voice: Voice,
    hz: f32,
    #[cfg(all(windows, target_arch = "x86_64"))]
    plugin: host::Plugin,
    #[cfg(all(windows, target_arch = "x86_64"))]
    channel: speech::Channel,
}

impl Renderer {
    pub fn id(&self) -> &str {
        self.voice.id
    }
    pub fn input_hz(&self) -> f32 {
        self.hz
    }
    pub fn shift(&self) -> f32 {
        pitch(self.voice, self.hz)
    }
    pub fn prepare(root: &Path, id: &str, hz: f32) -> Result<Self, String> {
        let voice = find(id).ok_or("Unknown AI voice.")?;
        if !(75.0..=300.).contains(&hz) {
            return Err("Natural pitch must be 75–300 Hz.".into());
        }
        #[cfg(not(all(windows, target_arch = "x86_64")))]
        {
            let _ = (root, voice);
            Err("The 2.4 voice plugin requires Windows x64.".into())
        }
        #[cfg(all(windows, target_arch = "x86_64"))]
        {
            let paths = verify(root, voice)?;
            let mut plugin = host::Plugin::load(paths, voice, pitch(voice, hz))?;
            let mut out = [0.; 480];
            for _ in 0..8 {
                plugin.process(&mut [1e-10; 480], &mut out)?;
            }
            Ok(Self {
                voice,
                hz,
                plugin,
                channel: speech::Channel::new(),
            })
        }
    }
    pub fn process(
        &mut self,
        input: &Block,
        out: &mut Block,
        clarity: f32,
    ) -> Result<(), &'static str> {
        out.fill(0.);
        #[cfg(not(all(windows, target_arch = "x86_64")))]
        {
            let _ = (input, clarity);
            Err("The 2.4 voice plugin requires Windows x64.")
        }
        #[cfg(all(windows, target_arch = "x86_64"))]
        {
            let mut drive = self.channel.prepare(input);
            self.plugin.process(&mut drive, out)?;
            self.channel.finish(out, clarity);
            Ok(())
        }
    }
}

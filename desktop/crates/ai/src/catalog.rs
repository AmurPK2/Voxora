//! Read-only 2.4 asset discovery. No directory scans for candidate plug-ins.
//! Only pinned paths and speaker indices from engine.py can be selected.
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{
    fmt::Write,
    fs::{self, File},
    io::Read,
    path::{Component, Path, PathBuf},
};

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Voice {
    pub id: &'static str,
    pub name: &'static str,
    pub bank: &'static str,
    pub speaker: i32,
    pub target_hz: f32,
    pub timbre: f32,
    pub group: &'static str,
    pub description: &'static str,
}

macro_rules! voices {
    ($( $id:literal, $name:literal, $bank:literal, $speaker:literal, $target:literal, $tone:literal, $group:literal, $description:literal; )*) => {
        pub const VOICES: &[Voice] = &[$(
            Voice {
                id: concat!("ai:", $id), name: $name, bank: $bank, speaker: $speaker,
                target_hz: $target, timbre: $tone, group: $group, description: $description,
            },
        )*];
    }
}

// Profile IDs above 255 in engine.py map to a bank and an actual speaker.
// Never pass those legacy profile IDs to the VST3 speaker parameter.
voices! {
    "lina", "Lina", "beatrice", 3, 196., 0., "Studio", "Natural";
    "maelle", "Maëlle", "beatrice", 4, 179., 0., "Studio", "Warm";
    "skye", "Skye", "beatrice", 10, 202., 0.5, "Studio", "Bright";
    "zoe", "Zoé", "beatrice", 14, 193., 0., "Studio", "Soft";
    "ida", "Ida", "p323", 0, 213., 0.5, "Studio", "Clear";
    "mira", "Mira", "p238", 0, 202., 1., "Studio", "Light";
    "ella", "Ella", "vctk150", 0, 210., 1.5, "Studio", "Airy";
    "nora", "Nora", "p231", 0, 195., 0.5, "Studio", "Full";
    "hitsugi", "Hitsugi", "gokrack", 10, 204., 0., "Anime", "VTuber";
    "kurage", "Kurage", "kurage", 0, 226., 0., "Anime", "E-girl";
    "ohoshi", "Ohoshi", "gokrack", 7, 232., 0., "Anime", "Bright anime";
    "tsukuyomi", "Tsukuyomi", "gokrack", 1, 238., 0., "Anime", "Sweet anime";
    "yomi", "Yomi", "gokrack", 0, 217., 0., "Anime", "Soft";
    "mahiro", "Mahiro", "gokrack", 4, 209., 0., "Anime", "Light";
    "shigure", "Shigure", "shigure", 0, 198., 0., "Anime", "Warm";
    "yui", "Yui", "gokrack", 11, 192., 0., "Anime", "Deeper";
}

pub fn find(id: &str) -> Option<Voice> {
    VOICES.iter().copied().find(|v| v.id == id)
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CatalogVoice {
    pub id: &'static str,
    pub name: &'static str,
    pub description: &'static str,
    /// Synthetic envelope lag in 48 kHz samples. Excludes devices and queuing.
    pub latency_samples: usize,
    pub bank: &'static str,
    pub speaker: i32,
    pub group: &'static str,
    pub available: bool,
    pub target_hz: f32,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Catalog {
    pub voices: Vec<CatalogVoice>,
    pub message: String,
    pub credits: &'static str,
}

const CREDITS: &str = concat!(
    "Studio · Optional local packs\n\n",
    "Project Beatrice 2.0.0-rc.3 (MIT) © 2024–2026 Project Beatrice and Contributors.\n",
    "https://prj-beatrice.com/\n",
    "See LICENSE.txt and LICENSES_BUNDLED.txt in the installed plugin folder.\n",
    "Studio models by fox3000foxy (French multispeaker) and Nekochu (VCTK).\n",
    "https://huggingface.co/fox3000foxy/beatrice-fr-multispeaker\n",
    "https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample\n",
    "Model, source corpus and performer terms apply separately. Review the publisher's terms before sharing or commercial use.\n\n",
    include_str!("../../../../Stemmer.txt")
);

const PLUGIN_DIR: &str = "plugins/beatrice_2.0.0-rc.3";
const PLUGIN: &str = "beatrice_2.0.0-rc.3.vst3/Contents/x86_64-win/beatrice_2.0.0-rc.3.vst3";
const PLUGIN_FILES: &[&str] = &[
    PLUGIN,
    "beatrice_2.0.0-rc.3.vst3/Contents/Resources/moduleinfo.json",
    "LICENSE.txt",
    "LICENSES_BUNDLED.txt",
];
const PLUGIN_HASH: &str = "1f014d9f77c5f4fd85304c44614c121f62d25fd9408fd4ef48c3a66fd1ca0b7e";
const LIMIT: u64 = 16 * 1024 * 1024;

struct Bank {
    id: &'static str,
    model: &'static str,
    hash: &'static str,
}

// Same release manifest, lexical ordering and text normalization as scripts/voices.py.
const BANKS: &[Bank] = &[
    Bank {
        id: "beatrice",
        model: "beatrice_paraphernalia_data_00020000.toml",
        hash: "49ab21c55bf9c404b529ff42526a547b4f630e15a6223c1554eb74621c318f10",
    },
    Bank {
        id: "p323",
        model: "beatrice_paraphernalia_p323_00000480.toml",
        hash: "71961b33d5753e9100f9a47902f422226997233fd0301088d9182f47f197f069",
    },
    Bank {
        id: "p238",
        model: "beatrice_paraphernalia_p238_00000510.toml",
        hash: "e86c7706b6d5badf48f8303fc5e4026bac1b75f14e34d2255c9320ec9861f49f",
    },
    Bank {
        id: "p231",
        model: "beatrice_paraphernalia_p231_00000330.toml",
        hash: "16e53640a379599d3603541ace71b53dedb141399b42db1a52dc2bea0b39e292",
    },
    Bank {
        id: "vctk150",
        model: "beatrice_paraphernalia_All_F_removed-silence_00016050.toml",
        hash: "2ecdbeddb0f320e42f8b7740532a5705ebf9ee50ac06d8ad0887eafadc5c919b",
    },
    Bank {
        id: "gokrack",
        model: "GokRackVoiceCollection.toml",
        hash: "d5ea24f5bac195e868320d9dd6adbc711f40ae5d566a183ea15da292c9df3931",
    },
    Bank {
        id: "kurage",
        model: "beatrice_paraphernalia_kurage_00005000.toml",
        hash: "831aa60970dbdeb0fe5887bad3133051d7cf51350497c9629aa2856e50df0be3",
    },
    Bank {
        id: "shigure",
        model: "beatrice_paraphernalia_shigure_00005000.toml",
        hash: "bbc877270a01cf6b2049386613b8ff0d8011599fa432a30e704605714e964af7",
    },
];

impl Bank {
    fn files(&self) -> Vec<&'static str> {
        let mut names = vec![
            self.model,
            "phone_extractor.bin",
            "pitch_estimator.bin",
            "speaker_embeddings.bin",
            "waveform_generator.bin",
        ];
        if !matches!(self.id, "shigure" | "kurage") {
            names.push("embedding_setter.bin");
        }
        if !matches!(self.id, "beatrice" | "gokrack") {
            names.push("formant_shift_embeddings.bin");
        }
        match self.id {
            "gokrack" => names.extend([
                "kikoto-ei.png",
                "kikoto-kurage.png",
                "kikoto-mahiro.png",
                "koharune-ami.png",
                "naraku-yui.png",
                "nohoshio_ohoshi.png",
                "onikuru_kurumi.png",
                "souka_mone.png",
                "tatoeba-yomi.png",
                "tokina-shigure.png",
                "tsukuyomi-chan.png",
                "vtuber_coffin.png",
            ]),
            "p323" => names.push("p323.png"),
            "p238" => names.push("p238.png"),
            "p231" => names.push("p231.png"),
            _ => names.push("noimage.png"),
        }
        names
    }
}

#[derive(Debug)]
pub struct Verified {
    pub plugin: PathBuf,
    pub model: PathBuf,
    // Keep the exact handle used for hashing open through LoadLibraryExW.
    // Windows denies both writes and deletion while the host owns Verified.
    pub(crate) _guard: File,
}

fn local_root(root: &Path) -> Result<PathBuf, String> {
    const BAD: &str = "Choose an existing local Voxora 2.4 installation folder.";
    if !root.is_absolute() {
        return Err(BAD.into());
    }
    #[cfg(windows)]
    fn disk_path(path: &Path) -> bool {
        use std::path::Prefix;
        matches!(path.components().next(), Some(Component::Prefix(p))
            if matches!(p.kind(), Prefix::Disk(_) | Prefix::VerbatimDisk(_)))
    }
    #[cfg(windows)]
    if !disk_path(root) {
        return Err(BAD.into());
    }
    let path = root.canonicalize().map_err(|_| BAD)?;
    if !path.is_dir() {
        return Err(BAD.into());
    }
    #[cfg(windows)]
    {
        // Beatrice's TOML loader expects a conventional absolute drive path.
        if !disk_path(&path) {
            return Err(BAD.into());
        }
        let text = path.to_str().ok_or(BAD)?;
        let normal = PathBuf::from(text.strip_prefix(r"\\?\").unwrap_or(text));
        if normal.canonicalize().map_err(|_| BAD)? != path {
            return Err(BAD.into());
        }
        Ok(normal)
    }
    #[cfg(not(windows))]
    Ok(path)
}

// All relative components come from private, compile-time allowlists. Reject
// redirects before reading a member, including junctions below the chosen root.
fn checked_path(root: &Path, relative: &str) -> Result<PathBuf, String> {
    let mut current = root.to_owned();
    for part in Path::new(relative).components() {
        let Component::Normal(part) = part else {
            return Err("Invalid pack path.".into());
        };
        current.push(part);
        let info = fs::symlink_metadata(&current).map_err(|_| format!("Missing {relative}."))?;
        #[cfg(windows)]
        let redirect = {
            use std::os::windows::fs::MetadataExt;
            info.file_attributes() & 0x400 != 0 // FILE_ATTRIBUTE_REPARSE_POINT
        };
        #[cfg(not(windows))]
        let redirect = info.file_type().is_symlink();
        if redirect || !(info.is_file() || info.is_dir()) {
            return Err(format!("Unexpected link or device in {relative}."));
        }
    }
    Ok(current)
}

fn member_hash(name: &str, bytes: &[u8]) -> [u8; 32] {
    let mut hash = Sha256::new();
    if name.ends_with(".toml") || name.ends_with(".txt") || name.ends_with(".json") {
        for line in bytes.split_inclusive(|b| *b == b'\n') {
            if let Some(prefix) = line.strip_suffix(b"\r\n") {
                hash.update(prefix);
                hash.update(b"\n");
            } else {
                hash.update(line);
            }
        }
    } else {
        hash.update(bytes);
    }
    hash.finalize().into()
}

fn fingerprint(
    mut names: Vec<&str>,
    mut read: impl FnMut(&str) -> Result<Vec<u8>, String>,
) -> Result<String, String> {
    names.sort_unstable();
    let mut hash = Sha256::new();
    for name in names {
        let bytes = read(name)?;
        if bytes.len() as u64 > LIMIT {
            return Err(format!("Oversized {name}."));
        }
        hash.update(name.as_bytes());
        hash.update([0]);
        hash.update(member_hash(name, &bytes));
    }
    let mut result = String::with_capacity(64);
    for byte in hash.finalize() {
        write!(&mut result, "{byte:02x}").expect("writing to String is infallible");
    }
    Ok(result)
}

fn member(folder: &Path, name: &str) -> Result<Vec<u8>, String> {
    let path = checked_path(folder, name)?;
    let file = File::open(path).map_err(|_| format!("Cannot open {name}."))?;
    read_file(&file, name)
}

fn read_file(file: &File, name: &str) -> Result<Vec<u8>, String> {
    let mut bytes = Vec::new();
    file.take(LIMIT + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| format!("Cannot read {name}."))?;
    Ok(bytes)
}

fn plugin(root: &Path) -> Result<(PathBuf, File), String> {
    let folder = checked_path(root, PLUGIN_DIR)?;
    let binary = checked_path(&folder, PLUGIN)?;
    // A different native module must never be discovered alongside the VST.
    // The host still needs a restricted DLL search path at load time.
    let mut modules = fs::read_dir(binary.parent().ok_or("Invalid VST3 path.")?)
        .map_err(|_| "Cannot inspect the VST3 folder.")?;
    if !matches!(modules.next(), Some(Ok(ref entry)) if entry.path() == binary)
        || modules.next().is_some()
    {
        return Err("Unexpected files beside the Beatrice module.".into());
    }
    let mut options = File::options();
    options.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        options.share_mode(1); // FILE_SHARE_READ
    }
    let guard = options
        .open(&binary)
        .map_err(|_| "Cannot hold the Beatrice module for verification.")?;
    let digest = fingerprint(PLUGIN_FILES.to_vec(), |name| {
        if name == PLUGIN {
            read_file(&guard, name)
        } else {
            member(&folder, name)
        }
    })?;
    if digest != PLUGIN_HASH {
        return Err(
            "Beatrice plugin verification failed. Use the original 2.0.0-rc.3 pack.".into(),
        );
    }
    Ok((binary, guard))
}

fn model(root: &Path, bank: &Bank) -> Result<PathBuf, String> {
    let folder = checked_path(root, &format!("model/{}", bank.id))?;
    for entry in fs::read_dir(&folder).map_err(|_| "Cannot inspect model folder.")? {
        let path = entry.map_err(|_| "Cannot read model entry.")?.path();
        let ext = path
            .extension()
            .unwrap_or_default()
            .to_string_lossy()
            .to_ascii_lowercase();
        if matches!(ext.as_str(), "dll" | "vst3")
            || (ext == "toml" && path.file_name() != Some(bank.model.as_ref()))
        {
            return Err(format!("Unexpected model or plugin in {}.", bank.id));
        }
    }
    let actual = fingerprint(bank.files(), |name| {
        // Original GokRack archive nests portraits. Older 2.4 installs flattened them.
        if bank.id == "gokrack"
            && name.ends_with(".png")
            && folder
                .join("portraits")
                .try_exists()
                .map_err(|_| "Cannot inspect portraits.")?
        {
            return member(&folder, &format!("portraits/{name}"));
        }
        member(&folder, name)
    })?;
    if actual != bank.hash {
        return Err(format!("Verification failed for {}.", bank.id));
    }
    Ok(folder.join(bank.model))
}

/// Verify the executable and all members of the requested bank immediately
/// before use. Never trust an earlier UI availability flag to authorize a load.
pub fn verify(root: &Path, voice: Voice) -> Result<Verified, String> {
    if !VOICES.contains(&voice) {
        return Err("Unknown model or speaker.".into());
    }
    let bank = BANKS
        .iter()
        .find(|bank| bank.id == voice.bank)
        .ok_or("Unknown voice bank.")?;
    let root = local_root(root)?;
    let (plugin, guard) = plugin(&root)?;
    Ok(Verified {
        plugin,
        _guard: guard,
        model: model(&root, bank)?,
    })
}

/// Offline inventory for a blocking worker. A missing bank never disables
/// another verified bank. No model or native code is executed by discovery.
pub fn catalog(root: Option<&Path>) -> Catalog {
    let mut ready = Vec::new();
    let mut errors = Vec::new();
    let checked = root
        .ok_or_else(|| "Choose the Voxora 2.4 folder to check installed voice packs.".to_string())
        .and_then(local_root)
        .and_then(|root| plugin(&root).map(|_| root));
    match checked {
        Ok(root) => {
            for bank in BANKS {
                match model(&root, bank) {
                    Ok(_) => ready.push(bank.id),
                    Err(e) => errors.push(format!("{} — {e}", bank.id)),
                }
            }
        }
        Err(e) => errors.push(e),
    }
    let supported = crate::SUPPORTED;
    let voices = VOICES
        .iter()
        .map(|v| CatalogVoice {
            id: v.id,
            name: v.name,
            bank: v.bank,
            speaker: v.speaker,
            group: v.group,
            description: v.description,
            latency_samples: 1680,
            target_hz: v.target_hz,
            available: supported && ready.contains(&v.bank),
        })
        .collect::<Vec<_>>();
    let message = if !supported {
        "The 2.4 Beatrice plugin requires Windows x64. DSP effects remain available.".to_string()
    } else if errors.is_empty() {
        format!(
            "Verified {} local voices across {} model banks.",
            voices.len(),
            ready.len()
        )
    } else if ready.is_empty() {
        errors.join(" ")
    } else {
        let available = voices.iter().filter(|v| v.available).count();
        format!("{available} voices verified. {}", errors.join(" "))
    };
    Catalog {
        voices,
        message,
        credits: CREDITS,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashSet;

    #[test]
    fn profile_ids_select_real_model_speakers() {
        let mut ids = HashSet::new();
        let mut speakers = HashSet::new();
        assert_eq!(VOICES.len(), 16);
        for &voice in VOICES {
            assert!(ids.insert(voice.id));
            assert!(speakers.insert((voice.bank, voice.speaker)));
            assert_eq!(find(voice.id), Some(voice));
            assert!(BANKS.iter().any(|bank| bank.id == voice.bank));
            assert!(match voice.bank {
                "beatrice" => matches!(voice.speaker, 3 | 4 | 10 | 14),
                "gokrack" => matches!(voice.speaker, 0 | 1 | 4 | 7 | 10 | 11),
                _ => voice.speaker == 0,
            });
        }
        assert_eq!(find("ai:skye").unwrap().speaker, 10);
        assert_eq!(find("ai:maelle").unwrap().name, "Maëlle");
        assert_eq!(find("ai:zoe").unwrap().name, "Zoé");
        assert_eq!(find("ai:hitsugi").unwrap().bank, "gokrack");
        assert_eq!(find("ai:ida").unwrap().bank, "p323");
        assert_eq!(find("ai:../../unknown"), None);
        let invalid = Voice {
            speaker: 2110,
            ..find("ai:hitsugi").unwrap()
        };
        assert!(
            verify(Path::new("."), invalid)
                .unwrap_err()
                .contains("speaker")
        );
    }

    #[test]
    fn missing_root_keeps_credits_and_all_voices_unavailable() {
        let c = catalog(None);
        assert_eq!(c.voices.len(), 16);
        assert!(c.voices.iter().all(|v| !v.available));
        assert_eq!(c.voices.iter().filter(|v| v.group == "Studio").count(), 8);
        assert!(c.credits.contains("CC BY-NC 4.0"));
        assert!(checked_path(Path::new("."), "../outside").is_err());
        assert!(local_root(Path::new("model")).is_err());
    }

    #[test]
    fn manifest_matches_python_fingerprint_on_binary_and_crlf_data() {
        // Computed using scripts/voices.py::fingerprint on the same three byte strings.
        let expected = "74dae5362f572b42055475ee31c47632dfeecd8576974e024d1bbdf201123430";
        let run = |binary: &[u8], text: &[u8]| {
            fingerprint(vec!["two.txt", "one.bin", "config.toml"], |name| {
                Ok(match name {
                    "two.txt" => text.to_vec(),
                    "one.bin" => binary.to_vec(),
                    _ => b"\r\r\n".to_vec(),
                })
            })
            .unwrap()
        };
        assert_eq!(run(b"\r\n\x80", b"line1\r\nline2\r\n"), expected);
        assert_eq!(run(b"\r\n\x80", b"line1\nline2\n"), expected);
        assert_ne!(run(b"\n\x80", b"line1\nline2\n"), expected);
        assert_ne!(run(b"\r\n\x80", b"line1\nline3\n"), expected);
        assert_eq!(
            PLUGIN_FILES.len() + BANKS.iter().map(|b| b.files().len()).sum::<usize>(),
            75
        );
    }

    #[test]
    #[ignore = "set VOXORA_24_ROOT to a complete 2.4 installation for offline file checks"]
    fn installed_pack_fingerprints() {
        let chosen = PathBuf::from(std::env::var_os("VOXORA_24_ROOT").expect("VOXORA_24_ROOT"));
        let root = local_root(&chosen).unwrap();
        let (binary, _guard) = plugin(&root).unwrap();
        assert!(binary.starts_with(&root));
        assert!(!binary.to_string_lossy().starts_with(r"\\?\"));
        for bank in BANKS {
            let toml = model(&root, bank).unwrap();
            assert!(toml.starts_with(&root));
            assert!(!toml.to_string_lossy().starts_with(r"\\?\"));
            let config = fs::read_to_string(toml).unwrap();
            for voice in VOICES.iter().filter(|v| v.bank == bank.id) {
                assert!(
                    config
                        .lines()
                        .any(|line| line == format!("[voice.{}]", voice.speaker))
                );
            }
            println!("{} verified, {} members", bank.id, bank.files().len());
        }
        let c = catalog(Some(&chosen));
        println!("{}", c.message);
        if cfg!(all(windows, target_arch = "x86_64")) {
            assert!(c.voices.iter().all(|v| v.available));
        }
        let selected = verify(&chosen, find("ai:skye").unwrap()).unwrap();
        assert_eq!(selected.plugin, binary);
        assert!(selected.model.ends_with(BANKS[0].model));
    }
}

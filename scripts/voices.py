"""Offline importer for Voxora's optional, separately licensed AI voices.

Only the selected release's VST3, plugin notices and model assets can be
copied. Neither the app nor this utility downloads packages. No audio devices
are opened. Keep the original model cards and licenses from the publishers.
"""
import argparse
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "beatrice_2.0.0-rc.3"
VST = VERSION + ".vst3"
CONTENTS = VST + "/Contents/"
PLUGIN = (
    CONTENTS + "x86_64-win/" + VST,
    CONTENTS + "Resources/moduleinfo.json",
    "LICENSE.txt",
    "LICENSES_BUNDLED.txt",
)
WEIGHTS = ("phone_extractor.bin", "pitch_estimator.bin", "speaker_embeddings.bin",
           "waveform_generator.bin")
PORTRAITS = (
    "kikoto-ei", "kikoto-kurage", "kikoto-mahiro", "koharune-ami",
    "naraku-yui", "nohoshio_ohoshi", "onikuru_kurumi", "souka_mone",
    "tatoeba-yomi", "tokina-shigure", "tsukuyomi-chan", "vtuber_coffin",
)
SOURCES = """Read Stemmer.txt and each publisher's terms before importing.
Some voices are for personal, non-commercial use only. Keep all credits.

Collect the Windows plugin ZIP and eight Beatrice models in a dedicated folder.
Use separate subfolders for unpacked packs. Do not merge files across banks.

Project Beatrice 2.0.0-rc.3 (Windows)
  https://prj-beatrice.com/
fox3000foxy / French multispeaker (beatrice, step 20000)
  https://huggingface.co/fox3000foxy/beatrice-fr-multispeaker/tree/7cdf8890a7a0c52424f4b30bff70589c46f3a214
Nekochu / Beatrice v2 (F/p323 480 steps, p238 510, p231 330, All_F 150 epochs)
  https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample/tree/005c2f948ee9dafd7e3aa7f261b4c3a24beebeef/F
Mark-GokRack / GokRackVoiceCollection
  https://huggingface.co/GokRack/beatrice-gokrack-voice-collection/tree/6fd9a49272d4cb5e7724b17e8ca5061e2c2db2ba
yasyune / Kurage and Shigure (two separate archives)
  https://huggingface.co/yasyune/Kurage_Kikoto_Beatrice_2.0.0-beta.2/tree/main
  https://huggingface.co/yasyune/Shigure_Tokina_Beatrice_2.0.0-beta.2/tree/main

Close Voxora, then run from the project directory
  .\\.venv\\Scripts\\python.exe scripts\\voices.py --import-from "D:\\VoxoraPacks"
"""


def model_files(name, step):
    if name == "gokrack":
        return ("GokRackVoiceCollection.toml", *WEIGHTS, "embedding_setter.bin",
                *(p + ".png" for p in PORTRAITS))
    portrait = name if name.startswith("p") else "noimage"
    files = [f"beatrice_paraphernalia_{step}.toml", *WEIGHTS, portrait + ".png"]
    if name not in ("kurage", "shigure"):
        files.append("embedding_setter.bin")
    if name != "beatrice":
        files.append("formant_shift_embeddings.bin")
    return tuple(files)


# Hash the sorted, length-independent sequence of filename, NUL, SHA-256 per file.
# The allowlist is also used for output paths. ZIP member names never become paths.
BANKS = {
    "beatrice": ("data_00020000", "49ab21c55bf9c404b529ff42526a547b4f630e15a6223c1554eb74621c318f10"),
    "p323": ("p323_00000480", "71961b33d5753e9100f9a47902f422226997233fd0301088d9182f47f197f069"),
    "p238": ("p238_00000510", "e86c7706b6d5badf48f8303fc5e4026bac1b75f14e34d2255c9320ec9861f49f"),
    "p231": ("p231_00000330", "16e53640a379599d3603541ace71b53dedb141399b42db1a52dc2bea0b39e292"),
    "vctk150": ("All_F_removed-silence_00016050", "2ecdbeddb0f320e42f8b7740532a5705ebf9ee50ac06d8ad0887eafadc5c919b"),
    "gokrack": ("", "d5ea24f5bac195e868320d9dd6adbc711f40ae5d566a183ea15da292c9df3931"),
    "kurage": ("kurage_00005000", "831aa60970dbdeb0fe5887bad3133051d7cf51350497c9629aa2856e50df0be3"),
    "shigure": ("shigure_00005000", "bbc877270a01cf6b2049386613b8ff0d8011599fa432a30e704605714e964af7"),
}
PACKS = {
    "plugins/" + VERSION: (PLUGIN, "1f014d9f77c5f4fd85304c44614c121f62d25fd9408fd4ef48c3a66fd1ca0b7e"),
    **{"model/" + name: (model_files(name, step), digest)
       for name, (step, digest) in BANKS.items()},
}


def fingerprint(files):
    digest = hashlib.sha256()
    for name, data in sorted(files.items()):
        if name.endswith((".toml", ".txt", ".json")):
            data = data.replace(b"\r\n", b"\n")
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def collect(directory, pack):
    names, expected = PACKS[pack]
    files = {}
    for name in names:
        path = directory / name
        if pack == "model/gokrack" and name.endswith(".png") and not path.is_file():
            # The original pack nests portraits. Early Voxora installs flattened them.
            path = directory / "portraits" / name
        with path.open("rb") as stream:
            data = stream.read(16 * 1024 * 1024 + 1)
        if len(data) > 16 * 1024 * 1024:
            raise ValueError(f"Oversized member in {pack}: {name}")
        files[name] = data
    if fingerprint(files) != expected:
        raise ValueError(f"Unexpected content in {pack}. Check the source and version.")
    return files


def pending():
    missing = set()
    for pack in PACKS:
        directory = ROOT / pack
        if not directory.exists():
            missing.add(pack)
        else:
            collect(directory, pack)
            if pack.startswith("model/") and len(list(directory.glob("*.toml"))) != 1:
                raise ValueError(f"Expected one TOML file in {pack}.")
    return missing


def stage(source, scratch, missing):
    from zipfile import Path as ZipPath

    def copy_pack(directory, pack):
        # Verify the complete pack before writing any files from it.
        files = collect(directory, pack)
        for name, data in files.items():
            out = scratch / pack
            if pack == "model/gokrack" and name.endswith(".png"):
                out /= "portraits"
            out /= name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        missing.remove(pack)

    for pack in sorted(missing):
        marker = PACKS[pack][0][0]
        for candidate in source.rglob(Path(marker).name):
            if candidate.is_file() and candidate.as_posix().endswith("/" + marker):
                copy_pack(candidate.parents[len(Path(marker).parts) - 1], pack)
                break

    for archive in source.rglob("*.zip"):
        if not missing:
            return
        with ZipFile(archive) as z:
            for pack in sorted(missing):
                marker = PACKS[pack][0][0]
                for entry in z.namelist():
                    if entry == marker or entry.endswith("/" + marker):
                        copy_pack(ZipPath(z, at=entry[:-len(marker)]), pack)
                        break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--sources", action="store_true", help="List publisher links and versions.")
    group.add_argument("--check", action="store_true", help="Verify all installed AI packs offline.")
    group.add_argument("--import-from", type=Path, help="Dedicated folder of model folders or ZIPs.")
    args = parser.parse_args()
    if args.sources:
        print(SOURCES)
        return
    missing = pending()
    if missing and args.import_from:
        source = args.import_from.resolve(strict=True)
        if not source.is_dir():
            raise ValueError("Pass the folder containing your archives.")
        # All nine packs must be accounted for before changing the installation.
        with TemporaryDirectory(prefix=".voxora-import-", dir=ROOT) as tmp:
            scratch = Path(tmp)
            incoming = sorted(missing)
            stage(source, scratch, missing)
            if not missing:
                for pack in incoming:
                    target = ROOT / pack
                    target.parent.mkdir(exist_ok=True)
                    (scratch / pack).rename(target)
                missing = pending()
    if missing:
        raise ValueError("Missing " + ", ".join(sorted(missing)) + ". See --sources.")
    print("Verified Beatrice 2.0.0-rc.3 and all eight model banks.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, BadZipFile, KeyError, RuntimeError, ValueError) as error:
        raise SystemExit(f"Voice pack check failed. {error}")

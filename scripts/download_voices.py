"""Verified, opt-in installation of the optional Voxora voice packs.

Network access only happens inside install(), never on import or app launch.
The app's folder, model/ and plugins/ must be writable by the current user.
"""
from __future__ import annotations

import hashlib
import http.client
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from . import voices
else:
    import voices


# Each file is pinned by release or repository commit, byte length and SHA-256.
# Archive contents must also pass the same allowlist and pack fingerprints as
# the offline importer. No remote filenames are used as local filesystem paths.
_SITE = "https://prj-beatrice.com/"
_PLUGIN = "plugins/" + voices.VERSION
_HF = "https://huggingface.co/"
_FR = _HF + "fox3000foxy/beatrice-fr-multispeaker/resolve/7cdf8890a7a0c52424f4b30bff70589c46f3a214/"
_EN = _HF + "Nekochu/RVC-VCTK_Voice-sample/resolve/005c2f948ee9dafd7e3aa7f261b4c3a24beebeef/"
_GK = _HF + "GokRack/beatrice-gokrack-voice-collection/resolve/6fd9a49272d4cb5e7724b17e8ca5061e2c2db2ba/"
_KU = _HF + "yasyune/Kurage_Kikoto_Beatrice_2.0.0-beta.2/resolve/69c6155d7e716b31b4cb2fd28b9fd62f5b7395c5/"
_SH = _HF + "yasyune/Shigure_Tokina_Beatrice_2.0.0-beta.2/resolve/43c4e3aaf27aceb2b6fe74842331fd4bf013ac01/"

_ARCHIVES = {
    _PLUGIN: ("https://storage.prj-beatrice.com/beatrice_2.0.0-rc.3_win.zip",
              41075461, "fa5b05196796194155618360079eff5471cad5f58fbd108b5a0c6948ca2bf0a1"),
    "model/p323": (_EN + "F/p323/p323_beatrice-v2_480step.zip",
                   19242799, "b6cfbd846d39931d61b907af64ce090a01f580812a14ef7d88fd19b045b4c092"),
    "model/p238": (_EN + "F/p238/p238_beatrice-v2_510step.zip",
                   19061173, "dd938a4b7e66cfaf334caf3b5c82994e8ec04d07f0ec0d7c4c5a0c982ed263bc"),
    "model/p231": (_EN + "F/p231/p231_beatrice-v2_330step.zip",
                   18961558, "7663080d7e459878880334cc23a868ccb0855ebd0fed01e68f85f5a7e5187b8d"),
    "model/vctk150": (_EN + "F/All_F/All_F_beatrice-v2_combined_150epochs.zip",
                      18080865, "6c3c8664936fda4d02db1de88e297988f6f94a9449a1521deaf76e661415785f"),
    "model/gokrack": (_GK + "GokRackVoiceCollection_rc.0.zip",
                      23253216, "8d83d530277f0aca0efcaa67056b0c19c97119d27846fe4668e249cc8c5ddf25"),
    "model/kurage": (_KU + "paraphernalia_kurage_00005000.zip",
                     22505195, "62a9338c904bcb07b36336d604e068dc9ff68b88ed66348ea00b9f38b4582f10"),
    "model/shigure": (_SH + "paraphernalia_shigure_00005000.zip",
                      22504613, "ccb2f9eafc3039547272f3183d7d7e8e82d025f3219c0632e8c2edaff5f9e116"),
}
_FR_FILES = {
    "beatrice_paraphernalia_data_00020000.toml": (3228, "20e740c1befce3d0b3364ceeb3a61fbf0ce5e089a5d054d1db5f1c7771eb0525"),
    "embedding_setter.bin": (264192, "9dd953d030ec98c620393723fe3a2fd44283eefdc99e108277c5a5019f904ad2"),
    "noimage.png": (388874, "eb0ffccb330d4476f49405b6248fb080e19578bb397b6a1d8b64f1bc80eb1c5b"),
    "phone_extractor.bin": (7244608, "6802d2b5fb6d36c7bdac5589f0a3b0911a2f1967307ff6e98ce16cb7fe3915b7"),
    "pitch_estimator.bin": (3499136, "fcb47ba5250362b8c37d0ce64dee8ba074d4c43d14c524eb3e48688c282d01dc"),
    "speaker_embeddings.bin": (3452928, "2f436c76a42077c883668a5fa3d1cd2c2158351a5d5208250e6dd82fec79e614"),
    "waveform_generator.bin": (7921664, "925dc0f8daf940c3ec4531f32d55d7030270dcb0a56f57019d5a0955d27b2f27"),
}
_CARDS = {
    _EN: (900, "654a545cf34753ce1f00527e33f3275daf7b759a1000e5c1421ac88b008b0e15"),
    _FR: (376, "b865ddcc70c0c845bb3986203cb7475544b94a899c7db0a03755ba3aea1366b6"),
    _GK: (11007, "378843020c782cd90d29b21843e09dfa101f40a1d262e3a257d6c2f49278c982"),
    _KU: (412, "3652b94617eb8194bb9960aa60ee88ce4787ff6ca93d9bc0207e19d166074e0a"),
    _SH: (2471, "d8dad1496e2c0a6bcd3bf08f256d17bab3072870a01a60d4b8b244c1107e570c"),
}
_LABELS = {
    _PLUGIN: "Beatrice voice engine", "model/beatrice": "French voices",
    "model/p323": "Ida", "model/p238": "Mira", "model/p231": "Nora",
    "model/vctk150": "Ella", "model/gokrack": "GokRack voices",
    "model/kurage": "Kurage", "model/shigure": "Shigure",
}
_MIB = 1024 * 1024


class Cancelled(InterruptedError):
    """User cancelled. Verified packs already installed can be reused."""


def _check(cancelled):
    if cancelled():
        raise Cancelled("Voice setup cancelled.")


def _trusted(url):
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    return (parsed.scheme == "https" and not parsed.username and not parsed.password
            and parsed.port in (None, 443) and "\\" not in parsed.netloc
            and (host in ("prj-beatrice.com", "storage.prj-beatrice.com", "huggingface.co")
                 or host.endswith(".hf.co") or host.endswith(".huggingface.co")))


class _Redirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _trusted(newurl):
            raise ValueError("Unexpected voice download destination.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(opener, url):
    if not _trusted(url):
        raise ValueError("Invalid voice source.")
    headers = {"User-Agent": "Voxora/2.4.0 (Windows; +https://github.com/AmurPK2/Voxora)"}
    if url == _ARCHIVES[_PLUGIN][0]:
        # Follow the publisher's official Windows link from the release page.
        page = urllib.request.Request(_SITE, headers=headers)
        with opener.open(page, timeout=15) as response:
            if url.encode("ascii") not in response.read(512 * 1024):
                raise ValueError("Project Beatrice no longer lists this Windows release.")
            headers["Referer"] = response.url
    return opener.open(urllib.request.Request(url, headers=headers), timeout=20)


def _download(opener, file, dest, on_bytes, cancelled):
    url, size, digest = file
    for attempt in range(3):
        _check(cancelled)
        try:
            with _open(opener, url) as response, dest.open("wb") as out:
                if response.status != 200:
                    raise ValueError("Unexpected download status.")
                total = 0
                sha = hashlib.sha256()
                while True:
                    _check(cancelled)
                    part = response.read(min(128 * 1024, size - total + 1))
                    if not part:
                        break
                    total += len(part)
                    if total > size:
                        raise ValueError("Download exceeds the expected size.")
                    sha.update(part)
                    out.write(part)
                    on_bytes(total)
                if total < size:
                    raise http.client.IncompleteRead(b"", size - total)
                if sha.hexdigest() != digest:
                    raise ValueError("File integrity check failed. Nothing from this pack was installed.")
            return
        except urllib.error.HTTPError as error:
            error.close()
            if error.code not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"Publisher returned HTTP {error.code}. Try again later.") from None
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError):
            if attempt == 2:
                raise RuntimeError("Download interrupted. Check your connection and retry.") from None
        for _ in range(10 * (attempt + 1)):
            _check(cancelled)
            time.sleep(.1)


def _files(pack):
    """Local relative path and download spec, with archive first if present."""
    if pack == "model/beatrice":
        for name, (size, digest) in _FR_FILES.items():
            yield name, (_FR + "beatrice/" + name, size, digest)
        yield "LICENSE", (_FR + "LICENSE", 1072, "bb2ecb37308bc53d3377ff6545dde1820a008ba9a81cb49015bc191ed8305732")
        family = _FR
    else:
        spec = _ARCHIVES[pack]
        yield "package.zip", spec
        if pack == _PLUGIN:
            return
        family = next(base for base in _CARDS if spec[0].startswith(base))
    yield "README.md", (family + "README.md", *_CARDS[family])


TOTAL_BYTES = sum(spec[1] for pack in voices.PACKS for _, spec in _files(pack))


def _present(target, pack):
    if not target.exists():
        return False
    voices.collect(target, pack)
    if pack.startswith("model/") and len(list(target.glob("*.toml"))) != 1:
        raise ValueError(f"Unexpected model count in {pack}.")
    return True


def install(root: Path, progress, cancelled):
    """Install below root. progress(message, percent) and cancelled() run on the caller's thread."""
    root = Path(root).resolve()
    _check(cancelled)
    root.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(_Redirect())
    total = 0
    for pack in voices.PACKS:
        _check(cancelled)
        target = root / pack
        label = _LABELS[pack]
        files = list(_files(pack))
        size = sum(item[1] for _, item in files)
        progress("Checking " + label, total * 100 // TOTAL_BYTES)
        if target.resolve() != target:
            raise ValueError("Voice folder must be inside the app folder.")
        try:
            if _present(target, pack):
                total += size
                continue
        except (OSError, ValueError) as error:
            raise RuntimeError(f"Existing {label} files did not pass verification. "
                               "Your current files were kept.") from error
        if shutil.disk_usage(root).free < size + 64 * _MIB:
            raise OSError("Not enough space for voice setup. Free some disk space and retry.")
        try:
            with TemporaryDirectory(prefix=".voxora-import-", dir=root) as tmp:
                scratch = Path(tmp)
                staged = scratch / pack
                staged.mkdir(parents=True)
                received = 0
                last = -1

                def update(n):
                    nonlocal last
                    value = min(99, (total + received + n) * 100 // TOTAL_BYTES)
                    if value > last:
                        progress("Downloading " + label, value)
                        last = value

                for name, spec in files:
                    dest = scratch/"package.zip" if name == "package.zip" else staged/name
                    _download(opener, spec, dest, update, cancelled)
                    received += spec[1]
                _check(cancelled)
                progress("Verifying " + label, min(99, (total + size) * 100 // TOTAL_BYTES))
                if pack in _ARCHIVES:
                    missing = {pack}
                    voices.stage(scratch, scratch, missing)
                    if missing:
                        raise ValueError("Expected pack missing from the publisher's archive.")
                if not _present(staged, pack):
                    raise ValueError("Empty voice pack.")
                _check(cancelled)
                target.parent.mkdir(parents=True, exist_ok=True)
                staged.rename(target)
        except Cancelled:
            raise
        except (ValueError, RuntimeError, OSError, voices.BadZipFile) as error:
            raise RuntimeError(f"{label}: {error}") from error
        total += size
    progress("All 16 AI voices are ready", 100)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Test the installer in an isolated release build.")
    parser.add_argument("--test-root", type=Path, required=True)
    args = parser.parse_args()
    folder = args.test_root.resolve()
    if folder.parent != (voices.ROOT/"lab/release").resolve() or not folder.name.startswith("new-test"):
        parser.error("Use a lab/release/new-test* folder.")
    install(folder, lambda text, percent: print(f"{percent:3}% {text}", flush=True), lambda: False)

"""Prepare the official Windows embeddable Python and install fixed PyPI wheels.

The maintainer uses --prepare when building a release. The Windows installer
calls install() with that private Python. No system Python, registry edits,
user package locations, pip, source distributions or setup hooks are used.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory
from time import sleep
from urllib.error import HTTPError
from urllib.request import Request, HTTPRedirectHandler, build_opener
from zipfile import ZipFile


# https://www.python.org/downloads/release/python-31411/ · Windows x64 embeddable ZIP
BASE = ("https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip",
        12663205, "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964")
SEARCH_PATH = b"python314.zip\r\n.\r\n..\r\nsite-packages\r\n"
PYPI = "https://files.pythonhosted.org/packages/"

# Exact cp314/abi3 or pure Python wheels from https://pypi.org/pypi/<name>/<version>/json.
# Review filenames, package layout and SHA256 values before changing requirements.
WHEELS = (
    ("cffi==2.1.1", 187949,
     "3222ba5d678f80a030e6afbcc33dc1ae5cb45facabb61cee2c7016b8432fde48",
     "a7/06/1c3e01e3ba14c39f6d10bfbac52753b7e22259e38088e5cfe1d704918690/cffi-2.1.1-cp314-cp314-win_amd64.whl"),
    ("comtypes==1.5.0", 325563,
     "c648ed3b243b1eb3b7cb893a873d1b35104ca1c8922061f4b1efafeb255bacb5",
     "89/dc/818b43a6766800973e1611aeaff55e20cb38e36f3c499db1795838675f44/comtypes-1.5.0-py3-none-any.whl"),
    ("numpy==2.5.5", 12710543,
     "20145b11776d2f7570cd61351b156a51d3a341822282095baa819d87272bc710",
     "74/e2/494516771374b43060c1b778b371cba53d576abd3aee1275eecd73896e3b/numpy-2.5.5-cp314-cp314-win_amd64.whl"),
    ("pedalboard==0.9.26", 3806550,
     "64862c6bddc46a853280dc0375ca92460cb3644ac11b203ec403e8a49df7fedb",
     "c9/87/a76ffe0d9a669b5c36fc9dbb1e1b4919b64342b3abc1c18e4850a91a975b/pedalboard-0.9.26-cp314-cp314-win_amd64.whl"),
    ("psutil==7.2.2", 137737,
     "eb7e81434c8d223ec4a219b5fc1c47d0417b12be7ea866e24fb5ad6e84b3d988",
     "b4/90/e2159492b5426be0c1fef7acba807a03511f97c5f86b3caeda6ad92351a7/psutil-7.2.2-cp37-abi3-win_amd64.whl"),
    ("pycaw==20260927", 28463,
     "d5b162a87536956af8dfa0fc53b1c77870a30706445ffd7f92a2ed184f65ddf4",
     "af/79/baf93a0a0b53a886f6a84ac05dd8491068c8a7c54db4ccd247acdcff9d1c/pycaw-20260927-py3-none-any.whl"),
    ("pycparser==3.12", 62600,
     "a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e",
     "b6/ae/315bbeee126a769cbde43cf4908acb4b40408d8bf8bbf334dd7368d8dadf/pycparser-3.12-py3-none-any.whl"),
    ("PySide6_Essentials==6.12.1", 81906382,
     "b5b31abbf2d5c64e8b756d81b198744ef62b0a3c47f0e33ca87523fdd369a9ea",
     "6f/f0/8db372b4730d9a847edd7c1007f23a468e5ee529a322a2e7d26fc788186f/pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl"),
    ("scipy==1.18.1", 37362755,
     "78a0d7c918e74a232394117160e7e3db503377572a45bcef8826e4ab8a35feba",
     "52/94/d73da0d28f16c45bb9b0a5691b91610b0275c5ef0eb5e43c87cf2dc1bf31/scipy-1.18.1-cp314-cp314-win_amd64.whl"),
    ("shiboken6==6.12.1", 1284082,
     "2f1946526681a6b18c5cb9bc3dd40c30d1eb1e074d5ae092ab05ecdd9b50b8ff",
     "d7/6e/afda9ab9c5a148af65ac154815b1a857407e35c3b9a629bf08bceb308ff2/shiboken6-6.12.1-cp310-abi3-win_amd64.whl"),
    ("sounddevice==0.5.6", 1009630,
     "7f4162f514f007b0bf25a3ccfed3f1705bc2ec311888a90232729eec4f57a4f4",
     "8d/3e/cbc593c31a5f0d817b3fe97e64aa8461bd0f55cb07b67ce1b776296ae336/sounddevice-0.5.6-py3-none-win_amd64.whl"),
)

_MARKER = ".voxora-wheels"
_VERSION = sha256("".join(row[2] for row in WHEELS).encode("ascii")).hexdigest()


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "Unexpected redirect", headers, fp)


def _cancel(cancelled):
    if cancelled():
        raise InterruptedError("Setup cancelled")


def _check(data, size, digest):
    return len(data) == size and sha256(data).hexdigest() == digest


def _download(url, size, digest, report, cancelled):
    """A small, fixed allowlist. No cookies, authentication or redirected URLs."""
    request = Request(url, headers={"User-Agent": "Voxora-Setup/2.4"})
    for attempt in range(3):
        _cancel(cancelled)
        try:
            with build_opener(_NoRedirect()).open(request, timeout=25) as response:
                if response.status != 200 or response.url != url:
                    raise ValueError("Unexpected package source")
                data = bytearray()
                while len(data) <= size:
                    _cancel(cancelled)
                    chunk = response.read(min(512*1024, size + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    report(len(data))
            if len(data) < size:
                raise OSError("The download ended early")
            if not _check(data, size, digest):
                raise ValueError("A downloaded package failed verification")
            return data
        except InterruptedError:
            raise
        except OSError:
            if attempt == 2:
                raise
            sleep(attempt + 1)


def _unpack(data, target, cancelled, advance):
    """Only called with the verified bytes, never a mutable path to an archive."""
    with ZipFile(BytesIO(data)) as z:
        total = sum(info.file_size for info in z.infolist())
        done = last = 0
        for info in z.infolist():
            _cancel(cancelled)
            parts = info.filename.removesuffix("/").split("/")
            if (any(part in ("", ".", "..") or "\\" in part or ":" in part
                    or part.endswith((" ", ".")) or os.path.isreserved(part) for part in parts)
                    or stat.S_ISLNK(info.external_attr >> 16) or parts[0].endswith(".data")):
                raise ValueError("Unexpected package layout")
            if info.is_dir():
                continue
            dst = target.joinpath(*parts)
            dst.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, dst.open("xb") as out:
                shutil.copyfileobj(src, out, 256*1024)
            done += info.file_size
            if done - last >= 512*1024 or done == total:
                advance(done/total)
                last = done


def prepare(root):
    """Build an empty private runtime, including the Python distribution license."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / "runtime"
    if target.exists():
        raise FileExistsError("Use a fresh staging folder for the runtime build")
    data = _download(*BASE, lambda n: None, lambda: False)
    with TemporaryDirectory(dir=root) as folder:
        package = Path(folder) / "runtime"
        _unpack(data, package, lambda: False, lambda p: None)
        for name in ("python.exe", "pythonw.exe", "python314.dll", "LICENSE.txt"):
            if not (package/name).is_file():
                raise ValueError("Incomplete Python archive")
        (package / "python314._pth").write_bytes(SEARCH_PATH)
        package.rename(target)


def installed(root):
    """Quick, offline check of a completed, atomic wheel installation."""
    site = Path(root) / "runtime" / "site-packages"
    try:
        return ((site/_MARKER).read_text(encoding="ascii") == _VERSION
                and all((site/path).is_file() for path in (
                    "PySide6/QtCore.pyd", "PySide6/plugins/platforms/qwindows.dll",
                    "shiboken6/Shiboken.pyd", "numpy/__init__.py", "scipy/__init__.py",
                    "pedalboard/__init__.py", "sounddevice.py", "pycaw/pycaw.py",
                    "comtypes/__init__.py", "psutil/__init__.py",
                    "cffi/__init__.py", "pycparser/__init__.py")))
    except (OSError, UnicodeError):
        return False


def install(root, progress, cancelled):
    """Stage wheels privately, retain verified downloads on failure, then publish once."""
    root = Path(root).resolve()
    runtime = root / "runtime"
    site = runtime / "site-packages"
    _cancel(cancelled)
    if (runtime/"python314._pth").read_bytes() != SEARCH_PATH:
        raise RuntimeError("The private Python runtime is incomplete")
    if installed(root):
        progress("Runtime ready", 100)
        return
    if site.exists():
        raise RuntimeError("Runtime files are incomplete. Use a fresh installation folder.")
    cache = runtime / ".wheels"
    cache.mkdir(exist_ok=True)
    if cache.is_symlink() or cache.is_junction():
        raise ValueError("Unexpected download cache")
    total = sum(row[1] for row in WHEELS)
    completed = 0
    with TemporaryDirectory(prefix=".runtime-", dir=runtime) as folder:
        package = Path(folder) / "site-packages"
        for label, size, digest, key in WHEELS:
            _cancel(cancelled)
            name = label.split("==")[0]
            path = cache / Path(key).name
            progress(f"Checking {name}", int(99 * completed / total))
            data = None
            if path.is_file() and not path.is_symlink() and path.stat().st_size == size:
                data = path.read_bytes()
            if data is None or not _check(data, size, digest):
                def report(n):
                    progress(f"Downloading {name}", int(99 * (completed + .75*n) / total))
                try:
                    data = _download(PYPI + key, size, digest, report, cancelled)
                except InterruptedError:
                    raise
                except OSError as exc:
                    raise RuntimeError(f"Could not download {name} from PyPI. Check your connection and retry.") from exc
                temp = Path(folder) / "download"
                temp.write_bytes(data)
                temp.replace(path)

            def advance(ratio):
                progress(f"Installing {name}", int(99 * (completed + (.75 + .25*ratio)*size) / total))
            _unpack(data, package, cancelled, advance)
            completed += size
            del data
        _cancel(cancelled)
        (package / _MARKER).write_text(_VERSION, encoding="ascii")
        package.rename(site)
    for _, _, _, key in WHEELS:
        try:
            (cache / Path(key).name).unlink(missing_ok=True)
        except OSError:
            pass
    try:
        cache.rmdir()
    except OSError:
        pass
    progress("Runtime ready", 100)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", required=True, type=Path, metavar="APP_ROOT")
    prepare(parser.parse_args().prepare)

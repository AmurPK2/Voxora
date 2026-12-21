"""Optional virtual microphone setup after a user clicks Set up VB-CABLE.

VB-CABLE by VB-Audio is donationware. Support the publisher at
https://www.vb-cable.com/ and review https://vb-audio.com/Services/licensing.htm.
Only the original publisher's installer requests elevation. No silent switches,
device changes or driver downloads during detection, startup or application use.
"""
import ctypes as c
from ctypes.wintypes import DWORD, HANDLE, LPCWSTR, WORD
import hashlib
import io
import os
from pathlib import Path
import tempfile
import urllib.request
from uuid import UUID
import zipfile

URL = "https://vb-audio.com/Cable/"
_ARCHIVE = "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip"
_BYTES = 1324680
_SHA256 = "bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90"
_SETUP = "VBCABLE_Setup_x64.exe"
_SETUP_SHA256 = "734c35dfa6d98f48782a451633ceb471166ec70d60482fd89a1123d0ee3c4f41"


def _devices():
    # WinMM device capabilities require no open audio streams or Python packages.
    fields = [("mid", WORD), ("pid", WORD), ("version", DWORD),
              ("name", c.c_wchar * 32), ("formats", DWORD),
              ("channels", WORD), ("reserved", WORD)]
    winmm = c.WinDLL("winmm.dll")

    def names(prefix, extra):
        caps = type("Caps", (c.Structure,), {"_fields_": fields + extra})
        query = getattr(winmm, prefix + "GetDevCapsW")
        query.argtypes = [c.c_size_t, c.POINTER(caps), c.c_uint]
        for i in range(getattr(winmm, prefix + "GetNumDevs")()):
            item = caps()
            if query(i, c.byref(item), c.sizeof(item)) == 0:
                yield item.name

    return tuple(names("waveIn", [])), tuple(names("waveOut", [("support", DWORD)]))


def _route(inputs, outputs):
    # WinMM product names are capped at 31 characters, including the key
    # fragments below. Require both sides of the same virtual cable.
    for label, source, sink in (
            ("VB-CABLE", "CABLE Output (", "CABLE Input ("),
            ("SteelSeries Sonar", "Sonar - Microphone", "Sonar - Microphone"),
            ("HitPaw", "HitPaw Virtual", "HitPaw Virtual")):
        if any(source in i for i in inputs) and any(sink in o for o in outputs):
            return label
    return ""


def detect():
    """Return a supported route label or an empty string. No device names leave the PC."""
    try:
        return _route(*_devices())
    except OSError:
        return ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _download():
    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(_ARCHIVE, timeout=30) as response:
        return response.read(_BYTES + 1)


def _prepare(raw, directory):
    if len(raw) != _BYTES or hashlib.sha256(raw).hexdigest() != _SHA256:
        raise RuntimeError(f"VB-CABLE download did not match the verified release. See {URL}")
    with zipfile.ZipFile(io.BytesIO(raw)) as package:
        for entry in package.infolist():
            # The verified package has a flat layout. Never follow archive paths.
            name = entry.filename
            if not name or name in (".", "..") or any(ch in name for ch in "/\\:"):
                raise RuntimeError("Unexpected path in the VB-CABLE download.")
            with (directory / name).open("xb") as stream:
                stream.write(package.read(entry))
    installer = directory / _SETUP
    if hashlib.sha256(installer.read_bytes()).hexdigest() != _SETUP_SHA256:
        raise RuntimeError("The VB-CABLE setup program changed.")
    return installer


def _check_signature(installer):
    class File(c.Structure):
        _fields_ = [("size", DWORD), ("path", LPCWSTR), ("file", HANDLE), ("subject", HANDLE)]

    class Trust(c.Structure):
        _fields_ = [("size", DWORD), ("policy", HANDLE), ("sip", HANDLE), ("ui", DWORD),
                    ("revoke", DWORD), ("choice", DWORD), ("file", c.POINTER(File)),
                    ("state", DWORD), ("handle", HANDLE), ("url", LPCWSTR),
                    ("flags", DWORD), ("context", DWORD), ("signature", HANDLE)]

    # WINTRUST_ACTION_GENERIC_VERIFY_V2. The pinned package already fixes the
    # exact publisher and binary. Additionally require Windows to trust its signature.
    action = UUID("00aac56b-cd44-11d0-8cc2-00c04fc295ee")
    guid = (c.c_ubyte * 16).from_buffer_copy(action.bytes_le)
    info = File(c.sizeof(File), str(installer))
    trust = Trust(size=c.sizeof(Trust), ui=2, choice=1, file=c.pointer(info))
    verify = c.WinDLL("wintrust.dll").WinVerifyTrust
    verify.argtypes = [HANDLE, c.c_void_p, c.POINTER(Trust)]
    verify.restype = c.c_long
    if verify(HANDLE(-1), guid, c.byref(trust)) != 0:
        raise RuntimeError("Windows could not verify the VB-CABLE installer signature.")


def _interactive(installer):
    """Open the vendor UI with normal UAC and retain the files until it exits."""
    class Execute(c.Structure):
        _fields_ = [("size", DWORD), ("mask", DWORD), ("owner", HANDLE), ("verb", LPCWSTR),
                    ("file", LPCWSTR), ("args", LPCWSTR), ("directory", LPCWSTR),
                    ("show", c.c_int), ("instance", HANDLE), ("ids", HANDLE),
                    ("class_name", LPCWSTR), ("key", HANDLE), ("hotkey", DWORD),
                    ("icon", HANDLE), ("process", HANDLE)]

    shell = c.WinDLL("shell32.dll", use_last_error=True)
    kernel = c.WinDLL("kernel32.dll", use_last_error=True)
    ole = c.WinDLL("ole32.dll")
    # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC, SW_SHOWNORMAL.
    info = Execute(size=c.sizeof(Execute), mask=0x140, verb="runas",
                   file=str(installer), directory=str(installer.parent), show=1)
    initialized = ole.CoInitializeEx(None, 2) in (0, 1)
    try:
        if not shell.ShellExecuteExW(c.byref(info)):
            error = c.get_last_error()
            if error == 1223:
                return "VB-CABLE setup was cancelled."
            raise c.WinError(error)
        if not info.process:
            raise RuntimeError("Windows could not track the VB-CABLE setup window.")
        try:
            if kernel.WaitForSingleObject(HANDLE(info.process), DWORD(-1)) != 0:
                raise c.WinError(c.get_last_error())
        finally:
            kernel.CloseHandle(HANDLE(info.process))
    finally:
        if initialized:
            ole.CoUninitialize()
    return "VB-CABLE setup closed. If you installed the driver, restart Windows before using it."


def setup():
    """Explicit, optional follow-up only. Run on a worker and show the returned text."""
    try:
        inputs, outputs = _devices()
        existing = _route(inputs, outputs)
        if existing:
            return f"{existing} is already available. Select it in Voxora."
        if any("VB-Audio Virtual" in name for name in (*inputs, *outputs)):
            return "VB-CABLE is already present. Enable both devices or restart Windows."
        raw = _download()
        with tempfile.TemporaryDirectory(prefix="Voxora-Cable-", dir=os.environ["LOCALAPPDATA"],
                                         ignore_cleanup_errors=True) as tmp:
            installer = _prepare(raw, Path(tmp))
            _check_signature(installer)
            return _interactive(installer)
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise RuntimeError(f"Could not open VB-CABLE setup. Try again or visit {URL}") from exc


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--detect", action="store_true", required=True)
    parser.parse_args()
    print(detect())

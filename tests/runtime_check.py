"""Offline installer tests. No package downloads, app settings, audio or real installs."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import runtime as rt


def wheel(*names):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name in names:
            archive.writestr(name, b"fixture")
    return stream.getvalue()


def ignore(*_):
    pass


def running():
    return False


class RuntimeChecks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        (self.runtime / "python314._pth").write_bytes(rt.SEARCH_PATH)
        self.site = self.runtime / "site-packages"
        self.cache = self.runtime / ".wheels"
        # Forbid real networking even if a test misses a mock.
        guard = patch.object(rt, "build_opener", side_effect=AssertionError("Unexpected network access"))
        guard.start()
        self.addCleanup(guard.stop)

    def test_pins(self):
        required = (ROOT / "requirements.txt").read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(required, [row[0] for row in rt.WHEELS])
        for label, size, digest, key in rt.WHEELS:
            self.assertGreater(size, 0)
            self.assertEqual(32, len(bytes.fromhex(digest)))
            self.assertRegex(key, r"^[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]+/[A-Za-z0-9_.-]+\.whl$")
            self.assertEqual(Path(key).name.split("-")[:2], label.lower().split("=="))

    def test_cache_cancel_resume(self):
        a = wheel("numpy/__init__.py", "scipy/__init__.py", "pedalboard/__init__.py",
                  "sounddevice.py", "pycaw/pycaw.py", "comtypes/__init__.py", "psutil/__init__.py")
        b = wheel("PySide6/QtCore.pyd", "PySide6/plugins/platforms/qwindows.dll",
                  "shiboken6/Shiboken.pyd", "cffi/__init__.py", "pycparser/__init__.py")
        rows = [(n, len(data), sha256(data).hexdigest(), n + ".whl") for n, data in (("a",a),("b",b))]
        self.cache.mkdir()
        # Same length as a valid wheel. Hash mismatches force a new download.
        (self.cache / "a.whl").write_bytes(b"x" * len(a))
        progress = []
        with patch.object(rt, "WHEELS", rows), patch.object(rt, "_download", side_effect=[a,b]) as loader:
            with self.assertRaises(InterruptedError):
                rt.install(self.root, ignore, lambda: loader.call_count > 0)
            self.assertFalse(self.site.exists())
            self.assertEqual((self.cache / "a.whl").read_bytes(), a)
            rt.install(self.root, lambda text, value: progress.append(value), running)
            self.assertTrue(rt.installed(self.root))
            self.assertEqual(loader.call_count, 2)
            self.assertEqual(progress, sorted(progress))
            self.assertEqual(progress[-1], 100)
            self.assertFalse(self.cache.exists())
            rt.install(self.root, ignore, running)
            self.assertEqual(loader.call_count, 2)
            (self.site / "PySide6/QtCore.pyd").unlink()
            self.assertFalse(rt.installed(self.root))

    def test_reject_invalid_data(self):
        for key in ("../outside", "/absolute", "c:/dir", "bad\\..\\outside", "AUX.txt", "name:stream",
                    "x.data/unsafe", "folder./file"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                rt._unpack(wheel(key), self.site, running, ignore)
        self.assertFalse(self.site.exists())
        self.assertFalse((self.runtime / "outside").exists())

    def test_incorrect_checksum(self):
        data = BytesIO(b"bad")
        data.status = 200
        data.url = rt.PYPI + "fixture.whl"
        with patch.object(rt, "build_opener") as opener:
            opener.return_value.open.return_value = data
            with self.assertRaises(ValueError):
                rt._download(data.url, 3, sha256(b"new").hexdigest(), ignore, running)
        self.assertFalse(self.site.exists())

    def test_never_replaces_unknown_folder(self):
        self.site.mkdir()
        sentinel = self.site / "existing"
        sentinel.write_text("preserve")
        with self.assertRaises(RuntimeError):
            rt.install(self.root, ignore, running)
        self.assertEqual(sentinel.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()

"""No network, audio devices, real installers, or UAC calls. Run from the project root."""
from pathlib import Path
from unittest.mock import patch
import hashlib
import io
import os
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import virtual_mic as mic


def package(name="readme.txt"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(name, b"notes")
        archive.writestr(mic._SETUP, b"test bytes")
    return data.getvalue()


class VirtualMicTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=temp.name))
        self.raw = package()
        self.enterContext(patch.multiple(
            mic, _BYTES=len(self.raw), _SHA256=hashlib.sha256(self.raw).hexdigest(),
            _SETUP_SHA256=hashlib.sha256(b"test bytes").hexdigest()))
        self.devices = self.enterContext(patch.object(mic, "_devices", return_value=((), ())))
        self.download = self.enterContext(patch.object(mic, "_download", return_value=self.raw))
        self.check = self.enterContext(patch.object(mic, "_check_signature"))
        self.run = self.enterContext(patch.object(mic, "_interactive", return_value="reboot"))

    def test_recognized_pairs_do_not_download(self):
        for label, capture, playback in (
                ("VB-CABLE", "CABLE Output (VB-Audio Virtual Cable)", "CABLE Input (VB-Audio Virtual Cable)"),
                ("SteelSeries Sonar", "SteelSeries Sonar - Microphone", "SteelSeries Sonar - Microphone"),
                ("HitPaw", "Microphone (HitPaw Virtual Audio)", "Line (HitPaw Virtual Audio)")):
            self.devices.return_value = ([capture[:31]], [playback[:31]])
            self.assertEqual(mic.detect(), label)
            self.assertIn(label, mic.setup())
        self.download.assert_not_called()
        self.run.assert_not_called()

    def test_partial_install_does_not_start_uninstaller(self):
        self.devices.return_value = (["CABLE Output (VB-Audio Virtual Cable)"], ["Speakers"])
        self.assertEqual(mic.detect(), "")
        self.assertIn("already present", mic.setup())
        self.download.assert_not_called()

    def test_detection_is_read_only(self):
        self.devices.return_value = (["USB Microphone"], ["Headphones"])
        self.assertEqual(mic.detect(), "")
        self.devices.side_effect = OSError("Unavailable")
        self.assertEqual(mic.detect(), "")
        with self.assertRaises(RuntimeError):
            mic.setup()
        self.download.assert_not_called()
        self.run.assert_not_called()

    def test_mock_installation(self):
        def display(installer):
            self.check.assert_called_once_with(installer)
            self.assertEqual(installer.read_bytes(), b"test bytes")
            self.assertEqual((installer.parent / "readme.txt").read_bytes(), b"notes")
            return "installer closed"
        self.run.side_effect = display
        self.assertEqual(mic.setup(), "installer closed")
        self.assertFalse(any(self.root.iterdir()))
        self.run.assert_called_once()

    def test_block_invalid_archives(self):
        for raw in (self.raw[:-1], self.raw + b"X", b"X" + self.raw[1:]):
            self.download.return_value = raw
            with self.assertRaises(RuntimeError):
                mic.setup()
        bad = package("../bad.txt")
        self.download.return_value = bad
        with patch.multiple(mic, _BYTES=len(bad), _SHA256=hashlib.sha256(bad).hexdigest()):
            with self.assertRaises(RuntimeError):
                mic.setup()
        self.download.return_value = self.raw
        with patch.object(mic, "_SETUP_SHA256", "0" * 64):
            with self.assertRaises(RuntimeError):
                mic.setup()
        self.assertFalse(any(self.root.iterdir()))
        self.check.assert_not_called()
        self.run.assert_not_called()

    def test_invalid_signature(self):
        self.check.side_effect = RuntimeError("invalid signature")
        with self.assertRaisesRegex(RuntimeError, "signature"):
            mic.setup()
        self.assertFalse(any(self.root.iterdir()))
        self.run.assert_not_called()

    def test_network_error(self):
        self.download.side_effect = OSError("Offline")
        with self.assertRaisesRegex(RuntimeError, "vb-audio.com"):
            mic.setup()
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()

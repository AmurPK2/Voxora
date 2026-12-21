"""Offline tests for one-click voice setup. No app files or devices are used."""
from __future__ import annotations

import hashlib
import io
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import download_voices as dv


class Reply(io.BytesIO):
    status = 200
    url = dv._SITE


def spec(data):
    return dv._HF + "test.zip", len(data), hashlib.sha256(data).hexdigest()


def archive(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("source/" + name, data)
        z.writestr("../../unexpected.txt", "not part of the allowlist")
    return buf.getvalue()


class Verify(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.root = self.temp / "install"
        self.get = self.enterContext(patch.object(dv, "_open"))
        self.enterContext(patch.object(dv.time, "sleep"))
        self.dest = self.temp / "test.bin"

    def test_manifest(self):
        self.assertEqual(set(dv._ARCHIVES) | {"model/beatrice"}, set(dv.voices.PACKS))
        self.assertEqual(set(dv._FR_FILES), set(dv.voices.PACKS["model/beatrice"][0]))
        self.assertLess(dv.TOTAL_BYTES, 220_000_000)
        for pack in dv.voices.PACKS:
            for _, (url, n, digest) in dv._files(pack):
                self.assertTrue(dv._trusted(url))
                self.assertLess(n, 42_000_000)
                self.assertGreater(n, 0)
                self.assertEqual(len(bytes.fromhex(digest)), 32)
        for url in ("https://www.huggingface.co.invalid/", "http://huggingface.co/",
                    "https://user:pass@huggingface.co/", "https://hf.co.invalid/",
                    "https://huggingface.co:10443/", "file:///bad"):
            self.assertFalse(dv._trusted(url))
            with self.assertRaises(ValueError):
                dv._Redirect().redirect_request(None, None, 302, "", {}, url)

    def fetch(self, responses, cancelled=lambda: False):
        self.get.side_effect = responses
        dv._download(None, spec(b"abc"), self.dest, lambda _: None, cancelled)

    def test_integrity(self):
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.fetch([Reply(b"bad")])
        with self.assertRaisesRegex(ValueError, "size"):
            self.fetch([Reply(b"abcd")])

    def test_transient_errors(self):
        self.fetch([TimeoutError(), Reply(b"short"[:2]), Reply(b"abc")])
        self.assertEqual(self.dest.read_bytes(), b"abc")
        self.assertEqual(self.get.call_count, 3)

    def test_http_errors(self):
        error = urllib.error.HTTPError("private-signed-redirect", 403, "", {}, None)
        with self.assertRaisesRegex(RuntimeError, "HTTP 403") as result:
            self.fetch([error])
        self.assertNotIn("private-signed", str(result.exception))
        self.assertEqual(self.get.call_count, 1)

    def test_cancelled(self):
        with self.assertRaises(dv.Cancelled):
            self.fetch([Reply(b"abc")], lambda: True)
        self.get.assert_not_called()
        cancelled = Mock(side_effect=[False, False, True])
        with self.assertRaises(dv.Cancelled):
            self.fetch([Reply(b"abc")], cancelled)

    def test_resume_and_keep_existing_files(self):
        first, second = "model/a", "model/b"
        payload = b"mock data"
        blob = archive("voice.toml", payload)
        fingerprint = dv.voices.fingerprint({"voice.toml": payload})
        packs = {folder: (("voice.toml",), fingerprint) for folder in (first, second)}
        self.enterContext(patch.object(dv.voices, "PACKS", packs))
        self.enterContext(patch.object(dv, "_ARCHIVES", dict.fromkeys(packs, spec(blob))))
        self.enterContext(patch.object(dv, "_LABELS", {first:"One",second:"Two"}))
        self.enterContext(patch.object(dv, "_files", return_value=[("package.zip", spec(blob))]))
        self.enterContext(patch.object(dv, "TOTAL_BYTES", len(blob)*2))
        self.root.mkdir()
        prefs = self.root / "valg.json"
        prefs.write_bytes(b"unchanged")
        steps = []
        done = [False]

        def progress(text, value):
            steps.append(value)
            done[0] = done[0] or text == "Verifying Two"

        self.get.side_effect = [Reply(blob), Reply(blob)]
        with self.assertRaises(dv.Cancelled):
            dv.install(self.root, progress, lambda: done[0])
        self.assertTrue((self.root/first).is_dir())
        self.assertFalse((self.root/second).exists())
        self.assertFalse(list(self.temp.rglob("unexpected.txt")))
        self.assertFalse(list(self.root.glob(".voxora-import-*")))
        steps.clear()
        self.get.reset_mock()
        self.get.side_effect = [Reply(blob)]
        dv.install(self.root, progress, lambda:False)
        self.assertEqual(self.get.call_count, 1)
        self.assertEqual(steps, sorted(steps))
        self.assertEqual(steps[-1], 100)
        self.get.reset_mock()
        self.get.side_effect = AssertionError("Repeated downloads")
        dv.install(self.root, progress, lambda:False)
        marker = self.root/first/"voice.toml"
        marker.write_bytes(b"existing changed file")
        with self.assertRaisesRegex(RuntimeError, "kept"):
            dv.install(self.root, progress, lambda:False)
        self.assertEqual(marker.read_bytes(), b"existing changed file")
        self.assertEqual(prefs.read_bytes(), b"unchanged")
        self.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()

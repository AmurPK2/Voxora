"""Exercise the actual soundboard with an offline owner and in-memory audio."""
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from pedalboard.io import AudioFile
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from PySide6.QtCore import Qt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from soundboard import Board, NAMES, RATE, MAX_BYTES, _read, _prepare
from visuals import THEME, Backdrop


class Host(Backdrop):
    def __init__(self, prefs=None):
        super().__init__()
        self.pick = prefs or {}
        self.mode = 'idle'
        self.calls = []
        self.level = None
        self.board = Board(self)
        self.setAttribute(Qt.WA_DontShowOnScreen)

    def play_pad(self, i, data):
        self.calls.append((i, data))
        self.board.set_playing(i)

    def stop_pads(self):
        self.board.set_playing(None)

    def set_pad_gain(self):
        self.level = self.board.gain()


def check_audio(x):
    assert x.ndim == 1 and x.dtype == np.float32 and x.flags.c_contiguous
    assert 0 < len(x) <= 20 * RATE
    assert np.isfinite(x).all() and .01 < np.max(abs(x)) <= .681
    assert x[0] == 0 == x[-1]


def test_codecs():
    # Real encoders, real decoders. Mock only the file source to avoid saving clips.
    for fmt, seconds in [('flac', 1), ('mp3', 1), ('wav', 21)]:
        tone = np.sin(2*np.pi*220*np.arange(24000*seconds)/24000).astype('f') * .25
        encoded = AudioFile.encode(np.vstack([tone, -tone]), 24000, fmt, 2)
        with patch.object(Path, 'is_file', return_value=True), \
             patch.object(Path, 'stat', return_value=SimpleNamespace(st_size=len(encoded))), \
             patch('pedalboard.io.AudioFile', side_effect=lambda name: AudioFile(io.BytesIO(encoded))):
            data = _read(ROOT / ('stereo.' + fmt))
        check_audio(data)
        assert .96*RATE <= len(data) < 1.1*RATE if seconds == 1 else len(data) == 20*RATE
    for bad in (np.zeros(5000), np.full(5000, np.nan), np.ones(150)):
        try:
            _prepare(bad)
        except ValueError:
            continue
        raise AssertionError('Invalid sound accepted')
    with patch.object(Path, 'is_file', return_value=True), \
         patch.object(Path, 'stat', return_value=SimpleNamespace(st_size=MAX_BYTES+1)):
        try:
            _read(ROOT/'over-limit.wav')
        except ValueError:
            pass
        else:
            raise AssertionError('Oversized file accepted')


def test_board():
    q = QApplication.instance() or QApplication([])
    q.setStyle('Fusion')
    q.setStyleSheet(THEME)
    window = Host()
    b = window.board
    window.show()
    for w, h in ((754, 190), (800, 206), (980, 236)):
        window.resize(w, h)
        b.setGeometry(0, 0, w, h)
        q.processEvents()
        assert b.minimumSizeHint().width() <= w and b.minimumSizeHint().height() <= h
        assert not window.grab().isNull()
        for pad in b.pads:
            assert pad.isVisible() and b.rect().contains(pad.geometry())
    assert len(b.pads) == 8 and [p.text() for p in b.pads] == list(NAMES)
    assert not b.stop.isEnabled()
    for i, pad in enumerate(b.pads):
        pad.click()
        assert len(window.calls) == i+1 and window.calls[-1][0] == i
        check_audio(window.calls[-1][1])
        assert b.stop.isEnabled() and b.playing == i
        assert sum(p.playing for p in b.pads) == 1
    b.stop.click()
    assert b.playing is None
    from tempfile import TemporaryDirectory
    from scipy.io.wavfile import write
    fixture = TemporaryDirectory(dir=ROOT/'tests')
    path = str(Path(fixture.name)/'source.wav')
    t = np.arange(int(RATE*7.5))/RATE
    write(path,RATE,(.25*np.sin(2*np.pi*327*t)).astype('f'))
    # Invoke the real QAction handlers but suppress all native dialogs.
    with patch.object(QFileDialog, 'getOpenFileName', return_value=(path, 'wav')), patch.object(QMessageBox,'warning'):
        b.pads[0].choose.trigger()
    assert b.pads[0].text() == 'source' and b.paths[0] == path
    b.pads[0].click()
    data = window.calls[-1][1]
    check_audio(data)
    assert 7.4*RATE < len(data) < 7.6*RATE
    b.slider.setValue(45)
    assert b.gain() == window.level == .45
    saved = json.loads(json.dumps(window.pick))
    second = Host(saved)
    assert second.board.gain() == .45 and second.board.pads[0].text() == 'source'
    with patch.object(QMessageBox, 'warning') as warn:
        assert not b.replace(0, str(ROOT/'missing.wav'))
        assert warn.called and b.audio[0] is data
    for mode in ('send', 'live'):
        window.mode = mode
        b.refresh()
        assert not b.pads[0].options.isEnabled() and b.pads[0].isEnabled()
        assert not b.replace(0, '') and b.paths[0] == path
        with patch('pedalboard.io.AudioFile', side_effect=AssertionError('Decoded during live trigger')):
            b.trigger(0)
            assert window.calls[-1][1] is data
        b.slider.setValue(29)
        assert window.level == .29
    window.mode = 'idle'
    b.refresh()
    b.pads[0].reset.trigger()
    assert b.paths[0] == '' and b.pads[0].text() == NAMES[0]
    assert not b.stop.isEnabled() and b.pads[0].options.isEnabled()
    saved['soundboard']['files'][0] = str(ROOT/'never-existed.wav')
    missing = Host(saved)
    missing.board.trigger(0)
    assert not missing.calls and 'Missing' in missing.board.note.text()
    window.close()
    second.close()
    missing.close()
    fixture.cleanup()


if __name__ == '__main__':
    test_codecs()
    test_board()
    print('Board PASS: 8 pads, WAV/FLAC/MP3, clipping, 20s limit, file errors, volume, restore and live mode')

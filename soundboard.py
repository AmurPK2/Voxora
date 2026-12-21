"""Voxora soundboard: prepare clips on the UI thread, never in an audio callback."""
from __future__ import annotations

from pathlib import Path
from functools import lru_cache
import numpy as np
from scipy.signal import butter, sosfilt
from PySide6.QtCore import Qt, QSize, QPointF, QRectF
from PySide6.QtGui import (QPainter, QPen, QColor, QFont, QPolygonF,
                           QRadialGradient)
from PySide6.QtWidgets import (QWidget, QAbstractButton, QToolButton, QMenu, QFileDialog,
                               QSlider, QSizePolicy, QVBoxLayout, QGridLayout, QMessageBox)

from glass import PALETTE, surface, shade, ramp, font
from visuals import button, label, icon, row

RATE = 48000
MAX_SECONDS = 20
MAX_BYTES = 24 * 1024**2
NAMES = ('Bleep', 'Drumroll', 'Rimshot', 'Level up', 'Air horn', 'Crickets', 'Buzzer', 'Chime')
_LENGTHS = (.64, 1.75, 1.48, .95, 1.05, 1.60, .72, 1.72)


def _prepare(audio):
    """Downmix, remove rumble, soften edges and level-match without peak clipping."""
    if audio.ndim == 2:
        mono = audio.mean(axis=0)
        if audio.shape[0] == 2:
            # Opposed stereo channels can cancel when averaged.
            levels = np.mean(audio**2, axis=1)
            if np.mean(mono**2) < .025 * max(levels):
                mono = audio[np.argmax(levels)]
        audio = mono
    if len(audio) < RATE // 20 or not np.isfinite(audio).all():
        raise ValueError('Choose a clip with at least 50 ms of usable sound.')
    y = sosfilt(butter(2, 35, fs=RATE, btype='highpass', output='sos'), audio).astype('f')
    y[:144] *= np.linspace(0., 1., 144)
    y[-576:] *= np.linspace(1., 0., 576)
    peak = float(np.max(np.abs(y)))
    if not np.isfinite(peak) or peak < .0001:
        raise ValueError('This clip is silent. Choose another sound.')
    energy = np.mean(y[:len(y)//960*960].reshape(-1, 960)**2, axis=1)
    active = energy[energy > max(energy.max() * .005, 1e-12)]
    rms = float(np.sqrt(active.mean())) if len(active) else peak
    y *= min(.68 / peak, .13 / rms)
    return np.ascontiguousarray(y)


def _read(path):
    from pedalboard.io import AudioFile
    path = Path(path)
    if not path.is_absolute() or path.drive.startswith('\\\\') or path.suffix.lower() not in ('.wav', '.mp3', '.flac'):
        raise ValueError('Select a local WAV, MP3 or FLAC file.')
    if not path.is_file():
        raise ValueError('The file is missing. Select it again or restore the original sound.')
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Choose an audio file of 24 MB or less.')
    with AudioFile(str(path)) as src:
        if src.num_channels not in (1, 2) or not 8000 <= src.samplerate <= 192000:
            raise ValueError('Choose mono or stereo audio between 8 and 192 kHz.')
        data = src.resampled_to(RATE).read(MAX_SECONDS * RATE)
    return _prepare(data)


@lru_cache(maxsize=8)
def _stock(i):
    """Original, deterministic synthesis. No downloads, samples or external instruments."""
    y = np.zeros(round(_LENGTHS[i] * RATE))
    rng = np.random.default_rng(7200 + i)

    def add(start, duration, sound):
        j = round(start * RATE)
        part = y[j:j+round(duration*RATE)]
        t = np.arange(len(part)) / RATE
        env = np.minimum(1, t/.003) * np.clip((duration-t)/.018, 0, 1)
        part += env * sound(t)

    def tone(f, t):
        return np.sin(2*np.pi*f*t)

    def noise(t, lo, hi):
        return sosfilt(butter(2, (lo, hi), fs=RATE, btype='bandpass', output='sos'),
                       rng.normal(size=len(t)))

    if i == 0:
        add(0, .64, lambda t: tone(965, t))
    elif i == 1:
        for n in range(25):
            add(.058*n, .18, lambda t: (.24 + n/34) * np.exp(-34*t) * (
                .55*tone(190 + 8*(n%2), t) + noise(t, 800, 7900)))
        add(1.51, .24, lambda t: np.exp(-16*t)*(tone(178, t) + noise(t, 2800, 10500)))
    elif i == 2:
        for start, hz in ((0, 152), (.155, 98)):
            add(start, .30, lambda t: np.exp(-19*t)*(tone(hz, t) + .3*noise(t, 1100, 5200)))
        add(.394, 1.08, lambda t: np.exp(-4.3*t) * (.78*noise(t, 4300, 14800)
                                                  + .6*tone(238, t)*np.exp(-30*t)))
    elif i in (3, 7):
        sequence = (523, 659, 784, 1047) if i == 3 else (659, 988, 1318)
        for n, hz in enumerate(sequence):
            add((.104 if i == 3 else .178)*n, .60 if i == 3 else 1.36,
                lambda t: (tone(hz, t)+.21*tone(2.006*hz, t)*np.exp(-5*t))
                          * np.exp((-8 if i == 3 else -3.7)*t))
    elif i == 4:
        for start, duration in ((0, .19), (.265, .78)):
            def brass(t):
                bend = t - .015*(1-np.exp(-30*t)) - .065*np.maximum(t-duration+.13, 0)**2
                return sum(tone(hz*h, bend)/h for hz in (349, 437, 522) for h in range(1, 7))
            add(start, duration, brass)
    elif i == 5:
        for burst in (0, .51, 1.09):
            for n in range(5):
                add(burst+.051*n, .042, lambda t: np.sin(np.pi*t/.042)**2
                    * tone(3830 - 11*n, t + .00018*tone(64, t)))
    else:
        for start in (0, .38):
            add(start, .31, lambda t: np.tanh(3*(tone(112, t)+.47*tone(119, t))))
    return _prepare(y)


class Pad(QAbstractButton):
    def __init__(self, index, board):
        super().__init__(board)
        self.index = index
        self.playing = False
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(148, 67)
        self.options = QToolButton(self)
        self.options.setText('•••')
        self.options.setFixedSize(29, 24)
        self.options.setCursor(Qt.PointingHandCursor)
        self.options.setAccessibleName(f'Pad {index+1} options')
        self.options.setToolTip('Choose an audio file or restore this pad')
        self.options.setStyleSheet("""
            QToolButton { background:transparent; color:#68646b; border:none;
                border-radius:10px; font-size:10px; font-weight:600; }
            QToolButton:hover, QToolButton:focus { color:#a23e0b; background:#ffe9da; }
            QToolButton:disabled { color:#b2adb3; }
            QToolButton::menu-indicator { image:none; }
        """)
        self.menu = QMenu(self)
        self.menu.setStyleSheet("""
            QMenu { background:white; border:1px solid #e4dee0; padding:5px; }
            QMenu::item { padding:8px 14px; border-radius:8px; }
            QMenu::item:selected { background:#ffe9da; color:#8a320c; }
            QMenu::item:disabled { color:#929099; }
        """)
        self.choose = self.menu.addAction('Choose audio file…')
        self.reset = self.menu.addAction('Restore ' + NAMES[index])
        self.choose.triggered.connect(lambda: board.choose(index))
        self.reset.triggered.connect(lambda: board.replace(index, ''))
        self.options.setMenu(self.menu)
        self.options.setPopupMode(QToolButton.InstantPopup)
        self.clicked.connect(lambda: board.trigger(index))

    def sizeHint(self):
        return QSize(202, 83)

    def resizeEvent(self, event):
        self.options.move(self.width()-40, 10)
        super().resizeEvent(event)

    def contextMenuEvent(self, event):
        if self.options.isEnabled():
            self.menu.popup(event.globalPos())

    def describe(self, path, audio):
        title = Path(path).stem if path else NAMES[self.index]
        self.setText(title)
        self.setAccessibleName(f'Play pad {self.index + 1}, {title}')
        self.reset.setEnabled(bool(path))
        self.duration = f'{len(audio)/RATE:.1f}s' if audio is not None else 'Missing'
        if audio is None:
            self.shape = ()
        else:
            # The display is computed from the exact clip only when assigned.
            count = 40
            part = np.abs(audio[:len(audio)//count*count].reshape(count, -1))
            amp = np.sqrt(part.mean(axis=1))
            self.shape = (amp / max(.001, amp.max())).tolist()
        hint = path or 'Built-in sound'
        self.setToolTip(f'{title}  ·  {self.duration}  ·  Key {self.index+1}\n{hint}')
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hot = self.underMouse()
        dy = 1 if self.isDown() else (-1 if hot and getattr(self.window(), 'motion', False) else 0)
        box = QRectF(self.rect()).adjusted(4, 3+dy, -4, -6+dy)
        light, color, dark = PALETTE[self.index]
        surface(self, p, box, 19, shade(light, 72) if self.playing else None, hot or self.playing)
        if self.hasFocus() or hot or self.playing:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#923904' if self.hasFocus() else color), 1.5))
            p.drawRoundedRect(box, 19, 19)
        mid = box.center().y()
        x = 34 if self.width() >= 196 else 29
        r = 18 if self.width() >= 196 else 15
        p.setPen(Qt.NoPen)
        p.setBrush(ramp(QRadialGradient(x-r*.45, mid-r*.7, r*1.9),
                        [(0,'#ffffff'),(.26,light),(.62,color),(1,dark)]))
        p.drawEllipse(QPointF(x, mid), r, r)
        p.setBrush(shade(dark, 130))
        p.drawEllipse(QPointF(x, mid+1), r*.7, r*.7)
        p.setBrush(QColor('#ffffff'))
        if self.playing:
            for n, h in enumerate((4, 7, 5)):
                p.drawRoundedRect(QRectF(x-5.5+4*n, mid-h+1, 3, 2*h), 1.5, 1.5)
        else:
            p.drawPolygon(QPolygonF([QPointF(x-3, mid-5), QPointF(x-3, mid+7), QPointF(x+7, mid+1)]))
        left = x + r + 10
        right = box.right() - 14
        p.setPen(QColor('#27282f'))
        p.setFont(font(15 if self.width() >= 196 else 14, QFont.DemiBold))
        w = int(right-left-45)
        p.drawText(QRectF(left, mid-23, w, 23), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.text(), Qt.ElideRight, w))
        p.setPen(QColor('#68656b'))
        p.setFont(font(12))
        p.drawText(QRectF(right-40, mid+2, 41, 22), Qt.AlignVCenter | Qt.AlignRight, self.duration)
        p.setFont(font(11, QFont.DemiBold))
        p.drawText(QRectF(right-39, box.top()+7, 17, 24), Qt.AlignCenter, str(self.index+1))
        if self.shape:
            length = right - left - 44
            bars = max(5, min(40, int(length / 3.5)))
            for n in range(bars):
                edge = left + length*n/bars
                h = max(.5, 7.7*self.shape[int(40*n/bars)])
                p.setPen(QPen(shade(dark if self.playing else color, 220), 2.15, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(edge,mid+13-h), QPointF(edge,mid+13+h))
        p.end()


class Board(QWidget):
    """Presents the sounds. Owner routes and mixes them using the existing session."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.playing = None
        self.setMaximumHeight(240)
        prefs = owner.pick.get('soundboard', {})
        if not isinstance(prefs, dict):
            prefs = {}
        paths = prefs.get('files')
        vol = prefs.get('volume')
        self.paths = [p if isinstance(p, str) else '' for p in paths] if isinstance(paths, list) and len(paths)==8 else ['']*8
        self.audio = []
        self.pads = []
        self.note = label('', 'dim')
        self.note.setTextFormat(Qt.PlainText)
        self.note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(vol if isinstance(vol, int) and 0 <= vol <= 100 else 60)
        self.slider.setFixedSize(126, 25)
        self.slider.setCursor(Qt.PointingHandCursor)
        self.slider.setAccessibleName('Soundboard volume')
        self.value = label(f'{self.slider.value()}%', 'value')
        self.value.setFixedWidth(38)
        self.stop = button('  Stop pads', 'primary')
        self.stop.setIcon(icon('stop', '#ffffff'))
        self.stop.setFixedSize(136, 44)
        self.stop.setStyleSheet("""
            QPushButton#primary { border-radius:21px; padding:6px 12px; font-size:15px; }
            QPushButton#primary:disabled { color:#f8f8fa; border-color:#9c9ca3;
                background:qlineargradient(x1:0,y1:0,x2:.7,y2:1,stop:0 #aaaab2,stop:1 #81818a); }
        """)
        self.stop.clicked.connect(lambda: owner.stop_pads())
        layout = QVBoxLayout(self)
        layout.setSpacing(2)
        layout.setContentsMargins(0, 0, 0, 0)
        header = row(label('Soundboard', 'head'), self.note, label('Volume'), self.slider,
                     self.value, self.stop, gap=10)
        header.setContentsMargins(8, 0, 6, 3)
        header.setStretch(1, 1)
        layout.addLayout(header)
        grid = QGridLayout()
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(2)
        for i, path in enumerate(self.paths):
            pad = Pad(i, self)
            self.pads.append(pad)
            try:
                audio = _read(path) if path else _stock(i)
            except Exception:
                # Never silently swap another sound under a missing assignment.
                audio = None
            self.audio.append(audio)
            pad.describe(path, audio)
            grid.addWidget(pad, i//4, i%4)
        layout.addLayout(grid, 1)
        self.slider.valueChanged.connect(self._volume)
        self.refresh()

    def gain(self):
        return self.slider.value()/100.

    def _remember(self):
        self.owner.pick['soundboard'] = dict(files=self.paths.copy(), volume=self.slider.value())

    def _volume(self):
        self.value.setText(f'{self.slider.value()}%')
        self._remember()
        self.owner.set_pad_gain()

    def set_playing(self, index):
        self.playing = index
        for i, pad in enumerate(self.pads):
            pad.playing = i == index
            pad.update()
        self.stop.setEnabled(index is not None)

    def refresh(self):
        idle = self.owner.mode == 'idle'
        self.stop.setEnabled(self.playing is not None)
        for pad in self.pads:
            pad.options.setEnabled(idle)
            pad.setEnabled(self.owner.mode in ('idle', 'live', 'send'))
        note = 'Headphones only until Start.' if idle else 'Pads follow your live audio.'
        self.note.setText(note)
        self.note.setToolTip(note)

    def trigger(self, index):
        if self.owner.mode not in ('idle', 'live', 'send') or not 0 <= index < len(self.pads):
            return
        data = self.audio[index]
        if data is None:
            self.note.setText('Missing audio. Choose another file.')
            self.note.setToolTip(self.note.text())
            return
        self.refresh()
        self.owner.play_pad(index, data)

    def choose(self, index):
        if self.owner.mode != 'idle':
            return
        path, _ = QFileDialog.getOpenFileName(
            self, 'Choose audio · First 20 seconds · Up to 24 MB', '',
            'Sound clips (*.wav *.mp3 *.flac)')
        if path:
            self.replace(index, path)

    def replace(self, index, path):
        if self.owner.mode != 'idle':
            return False
        try:
            clip = _read(path) if path else _stock(index)
        except Exception as exc:
            detail = str(exc) if isinstance(exc, ValueError) else 'Choose a readable WAV, MP3 or FLAC file.'
            QMessageBox.warning(self, 'Could not load audio', detail)
            return False
        if self.playing == index:
            self.owner.stop_pads()
        self.paths[index] = str(path)
        self.audio[index] = clip
        self.pads[index].describe(str(path), clip)
        self._remember()
        self.refresh()
        return True

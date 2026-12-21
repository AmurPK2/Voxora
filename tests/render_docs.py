"""Capture the GitHub visuals with Voxora's own Qt widgets and sample device labels.

Run from the repository root on Windows. No audio streams, user settings,
or UI interaction. Only docs/hero.png and docs/voxora.png are written.
"""
from pathlib import Path
import os
import sys
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.update(QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2',
                  QT_FONT_DPI='96', QT_ENABLE_HIGHDPI_SCALING='0')

import sounddevice as sd
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QPainter, QFont, QColor, QFontDatabase
from PySide6.QtWidgets import QApplication

import app
import glass
from visuals import BRAND, THEME, logo


def blocked(*args, **kwargs):
    raise AssertionError('Unexpected hardware or preferences access')


def devices():
    return [dict(name='USB Microphone', index=1, default_samplerate=48000,
                 max_input_channels=1)], [
        dict(name='CABLE Input (VB-Audio Virtual Cable)', index=2,
             default_samplerate=48000, max_output_channels=2),
        dict(name='Studio Headphones', index=3,
             default_samplerate=48000, max_output_channels=2)]


class Banner(glass.Backdrop):
    """A wide header using the app's wallpaper, logo and voice icons."""
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing |
                         QPainter.SmoothPixmapTransform)
        mark = logo(224)
        mark.setDevicePixelRatio(2)
        p.drawPixmap(60, 74, mark)
        face = QFont('Segoe UI')
        face.setPixelSize(92)
        face.setWeight(QFont.DemiBold)
        face.setLetterSpacing(QFont.AbsoluteSpacing, -5)
        p.setFont(face)
        p.setPen(QColor('#22232a'))
        p.drawText(QPointF(190, 160), BRAND)
        face.setWeight(QFont.Normal)
        face.setPixelSize(30)
        face.setLetterSpacing(QFont.AbsoluteSpacing, -.75)
        p.setFont(face)
        p.setPen(QColor('#454651'))
        p.drawText(QPointF(62, 230), 'Real-time voice changer for Windows')
        for x, y, r, color in ((757, 202, 48, 3), (978, 93, 32, 1),
                                (1051, 153, 21, 4), (897, 146, 82, 0),
                                (983, 219, 58, 2)):
            glass.sphere(p, x, y, r, color)
        p.end()


def export(q, w, width, height, name):
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.resize(width, height)
    w.show()
    w.setFocus()
    q.processEvents()
    assert w.size().width() == width and w.size().height() == height
    pix = w.grab()
    assert pix.width() == 2*width and pix.height() == 2*height
    out = ROOT / 'docs' / name
    out.parent.mkdir(exist_ok=True)
    if not pix.save(str(out)):
        raise OSError(out)
    print(name, pix.width(), pix.height(), out.stat().st_size)
    w.hide()


if __name__ == '__main__':
    q = QApplication([])
    assert q.platformName() == 'offscreen'
    for font in ('segoeui.ttf', 'seguisb.ttf', 'segoeuib.ttf'):
        path = Path(os.environ['WINDIR'])/'Fonts'/font
        if QFontDatabase.addApplicationFont(str(path)) < 0:
            raise OSError(path)
    assert 'Segoe UI' in QFontDatabase.families()
    q.setStyle('Fusion')
    q.setStyleSheet(THEME)
    fake = Mock()
    fake.activate.side_effect = blocked
    with patch.multiple(sd, InputStream=blocked, OutputStream=blocked, Stream=blocked,
                        rec=blocked, play=blocked, query_devices=blocked,
                        query_hostapis=blocked), patch.multiple(
            app, ai_installed=lambda:True, PREFS=ROOT/'docs'/'dummy.json', Routing=lambda *args: fake, Session=blocked,
            endpoints=devices, capture_defaults=blocked, check_sender=blocked,
            prefs=lambda: dict(ai=True, new_voices=True, ai_name='Skye', auto=True,
                               delivery='natural')), patch.object(app.Window, 'save', blocked):
        export(q, Banner(), 1152, 336, 'hero.png')
        export(q, app.Window(), 1030, 804, 'voxora.png')

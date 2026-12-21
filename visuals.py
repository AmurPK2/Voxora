"""Voxora UI palette, vector icons and level meters."""
from PySide6.QtCore import Qt, QSize, QRectF, QPointF
from PySide6.QtGui import QPainter, QPen, QColor, QIcon, QPixmap, QLinearGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget, QPushButton, QLabel, QHBoxLayout
from glass import (Backdrop, Card, Glass, Segments, Switch, Trace, panel, ramp, shade)

from pathlib import Path

BRAND = 'Voxora'
VERSION = '2.3.0'
RELEASE = 'Aurora'
AUTHOR = 'AmurPK2'

THEME = """
QWidget { color:#303136; font-family:'Segoe UI'; font-size:14px; }
QDialog#app, QMessageBox { background:#f6f6f8; }
QLabel { background:transparent; }
QLabel#title { font-size:25px; font-weight:600; letter-spacing:-1px; }
QLabel#voice { font-size:43px; font-weight:500; letter-spacing:-2px; }
QLabel#head { font-size:21px; font-weight:500; letter-spacing:-.65px; }
QLabel#state { font-size:17px; font-weight:600; letter-spacing:-.35px; }
QLabel#dim { color:#54555e; font-size:13px; }
QLabel#local { color:#91400f; font-size:13px; font-weight:600; }
QLabel#value { color:#9e3b08; font-weight:600; }
QLabel#meta { color:#5b5c65; font-size:14px; }
QPushButton { border:1px solid rgba(255,255,255,245); border-bottom-color:rgba(111,103,108,56); border-radius:18px; padding:8px 16px;
    color:#303137; font-weight:500; background:qlineargradient(x1:0,y1:0,x2:.6,y2:1,stop:0 #ffffff,stop:1 rgba(255,255,255,137)); }
QPushButton:hover { background:white; border-color:#d5d4d9; }
QPushButton:pressed { background:#e7e7ec; }
QPushButton:focus,QComboBox:focus { border:1px solid #b9430b; }
QPushButton#primary, QPushButton#stop { background:qlineargradient(x1:.1,y1:0,x2:.82,y2:1,stop:0 #484952,stop:1 #22232a);
    color:white; border:1px solid #383841; border-top-color:#666771; border-radius:23px; padding:10px 22px; font-weight:600; font-size:16px; }
QPushButton#primary:hover { background:#17181d; }
QPushButton#primary:pressed { background:#111116; }
QPushButton#primary:focus { border:2px solid #ff691e; }
QPushButton#stop { background:#bf390d; border-color:#a1340e; }
QPushButton#stop:hover { background:#952e08; }
QPushButton#link, QPushButton#foot { color:#a23e0b; font-size:13px; background:transparent; border:1px solid transparent; padding:3px; border-radius:6px; }
QPushButton#foot { color:#55565e; font-weight:400; }
QPushButton#foot:hover, QPushButton#link:hover { color:#a33d02; background:rgba(255,255,255,160); }
QPushButton#link:focus,QPushButton#foot:focus { border:1px solid #bd4d14; }
QPushButton#tab { border:1px solid transparent; color:#54545e; background:transparent; border-radius:18px; padding:7px 15px; min-height:18px; }
QPushButton#tab:checked { color:#212129; font-weight:600; }
QPushButton#tab:hover { color:#943a07; }
QPushButton#tab:focus { border:1px solid #b94812; }
QPushButton#card, QPushButton#switch { padding:0; border:none; background:transparent; }
QPushButton#route { padding:7px 13px; border:1px solid #e2dada; background:#fff5eb; color:#983809; border-radius:16px; }
QPushButton#route:hover { background:#ffe3cb; }
QPushButton:disabled, QPushButton#primary:disabled,
QPushButton#link:disabled,QPushButton#route:disabled { color:#898991; border-color:transparent; background:rgba(237,237,241,110); }
QPushButton#tab:disabled { color:#73737d; background:transparent; border-color:transparent; }
QPushButton#tab:checked:disabled { color:#303136; }
QPushButton#foot:disabled, QPushButton#link:disabled { background:transparent; }
QComboBox { background:rgba(255,255,255,158); border:1px solid rgba(99,97,106,58);
    border-radius:12px; padding:6px 10px; min-height:20px; font-size:14px; }
QComboBox:hover { background:rgba(255,255,255,225); border-color:#b9b7be; }
QComboBox::drop-down { border:none; width:30px; }
QComboBox::down-arrow { image:url(assets/down.svg); width:14px; height:14px; }
QComboBox QAbstractItemView { background:#fff; border:1px solid #dbdbe1; color:#303136; selection-background-color:#ffe6d6; selection-color:#6c2c0e; outline:none; padding:5px; }
QComboBox:disabled { color:#77777f; background:rgba(232,232,235,125); }
QSlider::groove:horizontal { height:6px; background:rgba(128,128,142,55); border-radius:3px; }
QSlider::sub-page:horizontal { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #ff9949,stop:1 #ff601a); border-radius:3px; }
QSlider::handle:horizontal { width:18px; margin:-7px 0; background:white; border-radius:10px; border:1px solid #c1bac0; }
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus { border:2px solid #ef6013; }
QToolTip { background:#2e3038; color:white; border:0; padding:6px; }
"""

ICONS = {
    'mic':'<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 11a7 7 0 0 0 14 0m-7 7v4m-4 0h8"/>',
    'listen':'<path d="M3 15v-3a9 9 0 0 1 18 0v3"/><rect x="3" y="12" width="5" height="9" rx="2"/><rect x="16" y="12" width="5" height="9" rx="2"/>',
    'send':'<path d="M3 10 21 3l-7 18-3-8-8-3zm8 3L21 3"/>',
    'play':'<path d="M6 4l14 8-14 8Z" fill="#ffffff"/>',
    'stop':'<rect x="5" y="5" width="14" height="14" rx="2" fill="#ffffff"/>',
    'tune':'<path d="M4 10v4m4-9v14m4-11v8m4-13v18m4-12v6"/>',
    'down':'<path d="m5 9 7 7 7-7"/>',
    'reset':'<path d="M3 4v6h6M3 10a9 9 0 1 1 2 8"/>',
    'pause':'<path d="M8 5v14m8-14v14"/>',
    'resume':'<path d="M6 4l14 8-14 8Z"/>',
    'flask':'<path d="M9 3h6m-5 0v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8"/>',
    'levels':'<path d="M3 7h4m4 0h10M3 17h10m4 0h4"/><circle cx="9" cy="7" r="2"/><circle cx="15" cy="17" r="2"/>',
    'github':'<path d="M9 21v-3.2c-4.2 1.3-4.2-2-6-2.5m12 5.7v-3.4c0-1-.3-1.6-.9-2 3.1-.4 6.4-1.6 6.4-6a4.9 4.9 0 0 0-1.4-3.4 4.8 4.8 0 0 0-.2-3.4c-1.4 0-2.4.6-3.8 1.5a12.3 12.3 0 0 0-6.2 0C7.5 3.4 6.5 2.8 5.1 2.8a4.8 4.8 0 0 0-.2 3.4 4.9 4.9 0 0 0-1.4 3.4c0 4.4 3.3 5.6 6.4 6-.5.5-.9 1.2-.9 2.1"/>',
}
def svg(key, color='#3b3c44'):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none">{ICONS[key]}</svg>'

def icon(key, color='#3b3c44'):
    pix = QPixmap(64,64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    QSvgRenderer(svg(key,color).encode()).render(p)
    p.end()
    return QIcon(pix)


def logo(size=128):
    pix = QPixmap(size,size)
    pix.fill(Qt.transparent)
    art=QSvgRenderer(str(Path(__file__).resolve().parent/'assets/Voxora.svg'))
    if not art.isValid():
        raise ValueError('Voxora.svg is missing or invalid.')
    p=QPainter(pix)
    art.render(p)
    p.end()
    return pix


def label(text, name=''):
    widget = QLabel(text)
    widget.setObjectName(name)
    return widget


def button(text, name='', glyph=None):
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setCursor(Qt.PointingHandCursor)
    if glyph:
        widget.setIcon(icon(glyph))
        widget.setIconSize(QSize(18,18))
    return widget


def row(*items, gap=10):
    box = QHBoxLayout()
    box.setSpacing(gap)
    for item in items:
        if item is None:
            box.addStretch()
        elif isinstance(item,int):
            box.addSpacing(item)
        else:
            box.addWidget(item)
    return box


class Meter(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(12)
        self.setMinimumWidth(97)
        self.level=0.

    def put(self,value):
        new=max(value,self.level*.7) if value is not None else 0.
        if new<.0001:
            new=0.
        if new!=self.level:
            self.level=new
            self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        amt=min(1.,max(0.,self.level)**.36)
        n=max(12,self.width()//6)
        for i in range(n):
            color='#dcdce2' if i/n>=amt else ('#de3914' if i/n>.89 else '#fb6a1f')
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(i*self.width()/n,1,self.width()/n-2,10),1.7,1.7)
        p.end()

"""Cached silk ribbons and translucent surfaces for FjordVoice."""
from functools import lru_cache
import math

from PySide6.QtCore import (QRect, QPoint, QPointF, QRectF, Qt, QTimer, QEvent, QSize,
                             QVariantAnimation, QEasingCurve)
from PySide6.QtGui import (QBrush, QColor, QFont, QPainter, QPainterPath, QPen,
                           QPixmap, QLinearGradient, QRadialGradient, QCursor)
from PySide6.QtWidgets import (QApplication, QFrame, QVBoxLayout, QWidget,
                               QPushButton, QSizePolicy, QHBoxLayout)


def shade(hex_color, alpha):
    color = QColor(hex_color)
    color.setAlpha(alpha)
    return color


def ramp(gradient, stops):
    for at, color in stops:
        gradient.setColorAt(at, QColor(color))
    return gradient


@lru_cache(maxsize=1)
def sky():
    # Render once. Paint operations after that only scale and offset pixmaps.
    width, height = 1760, 1370
    canvas = QPixmap(width, height)
    canvas.fill(QColor('#f6f6f8'))
    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing)
    def glow(x,y,r,stops):
        p.fillRect(canvas.rect(),ramp(QRadialGradient(width*x,height*y,width*r),stops))
    glow(.68,.31,.82,[(0,'#ffffff'),(.48,'#f8f8fa'),(1,'#eaedf2')])
    glow(.79,.60,.38,[(0,'#ffe3ca'),(.55,'#7fffe7cf'),(1,'#00ffddbb')])
    glow(.19,.83,.35,[(0,'#8acfd4df'),(1,'#00e0e4ee')])
    def strand(a,b,colors,count,alpha,weight):
        gradient=ramp(QLinearGradient(0,0,width,0),colors)
        for i in range(count+1):
            f=i/count
            coords=[(u+(v-u)*f)*(height if k%2 else width) for k,(u,v) in enumerate(zip(a,b))]
            shape=QPainterPath(QPointF(*coords[:2]))
            shape.cubicTo(*coords[2:8])
            shape.cubicTo(*coords[8:14])
            p.setOpacity(alpha*(.29+.71*abs(2*f-1)**1.55))
            p.setPen(QPen(QBrush(gradient),weight*(1.32 if i in (0,count) else 1.0)))
            p.drawPath(shape)
        p.setOpacity(1.)
    warm=[(0,'#ffac72'),(.25,'#ffdbc1'),(.48,'#ff8640'),(.7,'#fc590c'),(.91,'#ff7738'),(1,'#ffb479')]
    cool=[(0,'#999fab'),(.27,'#e4e7ed'),(.56,'#a9acb5'),(.82,'#f4f4f6'),(1,'#afb2ba')]
    light=[(0,'#ffffff'),(.32,'#e8ffffff'),(.7,'#fff6e7'),(1,'#ffffff')]
    strand((-.04,.38,.16,.92,.34,.93,.53,.73,.72,.54,.74,.025,1.06,.06),
           (-.04,.76,.13,.93,.27,.88,.53,.82,.76,.76,.85,.30,1.06,.19),cool,43,.50,1.2)
    strand((-.04,.83,.18,.62,.4,.98,.54,.83,.68,.67,.81,.26,1.04,.22),
           (-.04,.96,.16,.65,.34,.94,.54,.81,.72,.69,.9,.57,1.04,.70),light,49,.9,1.7)
    strand((-.04,.78,.15,.64,.29,.9,.51,.76,.77,.60,.77,.15,1.05,.12),
           (-.04,.65,.14,.89,.35,.85,.51,.64,.68,.43,.83,.67,1.05,.21),warm,63,.8,1.68)
    strand((-.04,.76,.17,.64,.31,.89,.51,.76,.76,.60,.8,.24,1.05,.18),
           (-.04,.74,.17,.62,.30,.86,.51,.75,.74,.62,.84,.36,1.05,.21),light,14,.93,1.62)
    strand((-.04,.64,.14,.92,.32,.85,.51,.64,.65,.47,.87,.6,1.05,.39),
           (-.04,.87,.14,.82,.30,.73,.51,.82,.73,.92,.91,.51,1.05,.52),light,25,.9,1.5)
    strand((-.04,1.05,.18,.61,.32,.72,.52,.84,.74,1.03,.86,.83,1.05,.54),
           (-.04,.90,.16,.7,.4,.91,.52,.91,.71,.91,.89,.68,1.05,.46),cool,34,.36,1.1)
    p.end()
    blur=canvas.scaled(40,31,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
    blur=blur.scaled(125,97,Qt.IgnoreAspectRatio,Qt.SmoothTransformation).scaled(
        31,24,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
    return canvas,blur


def paint_sky(p, widget, soft=False):
    window=widget.window()
    point=widget.mapTo(window,QPoint())
    offset=QPointF() if soft else getattr(window,'drift',QPointF())
    w,h=window.width(),window.height()
    rect=QRectF(-point.x()-14+offset.x(),-point.y()-10+offset.y(),w+28,h+20)
    image=sky()[int(soft)]
    if soft:
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(rect,image,QRectF(image.rect()))
        return
    # Cache the scaled backdrop at the actual pixel ratio of this screen.
    ratio=min(window.devicePixelRatioF(),1.6)
    key=(w,h,ratio)
    if getattr(window,'_key',None)!=key:
        size=QSize(round((w+28)*ratio),round((h+20)*ratio))
        window._layer=image.scaled(size,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
        window._layer.setDevicePixelRatio(ratio)
        window._key=key
    p.drawPixmap(rect.topLeft(),window._layer)


def _base_surface(widget,p,rect,radius,tint=None,pressed=False):
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    for expand,down,alpha in [(3,3,4),(2,2,6),(1,1,9)]:
        p.setBrush(shade('#403445',alpha))
        p.drawRoundedRect(rect.adjusted(-expand,-expand+down,expand,expand+down),radius+expand,radius+expand)
    p.save()
    path=QPainterPath()
    path.addRoundedRect(rect,radius,radius)
    p.setClipPath(path)
    paint_sky(p,widget,True)
    gradient=QLinearGradient(rect.topLeft(),rect.bottomRight())
    gradient.setColorAt(0,shade('#ffffff',216 if pressed else 173))
    gradient.setColorAt(.79,shade('#ffffff',111 if pressed else 70))
    gradient.setColorAt(1,shade('#ffffff',159 if pressed else 100))
    p.fillRect(rect,gradient)
    if tint:
        p.fillRect(rect,tint)
    p.restore()
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QBrush(ramp(QLinearGradient(rect.topLeft(),rect.bottomRight()),
                 [(0,'#ffffff'),(.54,'#aaffffff'),(1,'#faffffff')])),1.5))
    p.drawRoundedRect(rect,radius,radius)


def surface(widget,p,rect,radius,tint=None,pressed=False):
    window=widget.window()
    ratio=min(window.devicePixelRatioF(),1.6)
    pos=widget.mapTo(window,QPoint())
    key=(rect,window.size(),pos,ratio,tint,pressed)
    if getattr(widget,'_surface_key',None)!=key:
        pix=QPixmap(math.ceil(widget.width()*ratio),math.ceil(widget.height()*ratio))
        pix.setDevicePixelRatio(ratio)
        pix.fill(Qt.transparent)
        base=QPainter(pix)
        _base_surface(widget,base,rect,radius,tint,pressed)
        base.end()
        widget._surface_key=key
        widget._surface=pix
    p.drawPixmap(0,0,widget._surface)
    p.setRenderHint(QPainter.Antialiasing)
    cursor=getattr(window,'shine',None)
    if cursor is not None:
        center=cursor-QPointF(pos)
        if rect.adjusted(-151,-151,151,151).contains(center):
            g=QRadialGradient(center,150)
            g.setColorAt(0,shade('#ffffff',181))
            g.setColorAt(1,shade('#ffffff',0))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(rect,radius,radius)


class Backdrop(QWidget):
    """Only animate pointer displacement while the active window is changing."""
    def __init__(self):
        super().__init__()
        self.drift=QPointF()
        self.shine=None
        self.motion=True
        self._aim=None
        self._motion_timer=QTimer(self)
        self._motion_timer.setInterval(32)
        self._motion_timer.timeout.connect(self._ease)
        self.setAttribute(Qt.WA_Hover)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def paintEvent(self,event):
        p=QPainter(self)
        paint_sky(p,self)
        p.end()

    def set_motion(self,enabled):
        self.motion=enabled
        self._motion_timer.stop()
        self.drift=QPointF()
        self.shine=self._aim=None
        self.update()

    def event(self,event):
        if event.type()==QEvent.HoverMove and self.motion:
            self._aim=event.position()
            if not self._motion_timer.isActive():
                self._motion_timer.start()
        return super().event(event)

    def leaveEvent(self,event):
        self._aim=None
        if self.motion and self.shine is not None:
            self._motion_timer.start()
        super().leaveEvent(event)

    def _ease(self):
        if not self.isVisible() or self.isMinimized():
            self._motion_timer.stop()
            return
        old=self.shine
        goal=self._aim
        center=QPointF(self.width()*.5,self.height()*.5)
        if goal is None:
            self.shine=None
            goal=center
        else:
            self.shine=goal if self.shine is None else self.shine+(goal-self.shine)*.55
        dest=QPointF((center.x()-goal.x())*18/self.width(),(center.y()-goal.y())*13/self.height())
        live=getattr(self,'mode','idle')!='idle'
        if live:
            dest=self.drift
        self.drift+=(dest-self.drift)*.36
        if ((self.drift-dest).manhattanLength()<.18 and
                (self.shine is None or (self.shine-goal).manhattanLength()<2)):
            self.drift=dest
            self.shine=self._aim
            self._motion_timer.stop()
        self.update()


class Glass(QFrame):
    def __init__(self,radius=25):
        super().__init__()
        self.radius=radius

    def paintEvent(self,event):
        p=QPainter(self)
        surface(self,p,QRectF(self.rect()).adjusted(4,2,-4,-6),self.radius)
        p.end()


def panel():
    w=Glass()
    layout=QVBoxLayout(w)
    layout.setContentsMargins(23,16,23,19)
    layout.setSpacing(6)
    return w,layout


class Segments(Glass):
    def __init__(self,buttons):
        super().__init__(25)
        self.setFixedHeight(55)
        line=QHBoxLayout(self)
        line.setContentsMargins(9,7,9,11)
        line.setSpacing(2)
        self.buttons=buttons
        for b in buttons:
            line.addWidget(b)
        self.anim=QVariantAnimation(self)
        self.anim.setDuration(180)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self.update_frame)
        self.pos=None
        self.index=0

    def update_frame(self,rect):
        self.pos=rect
        self.update()

    def activate(self,i):
        before=self.pos or QRectF(self.buttons[self.index].geometry())
        self.index=i
        self.anim.stop()
        self.pos=None
        if self.isVisible() and self.window().motion:
            self.anim.setStartValue(before)
            self.anim.setEndValue(QRectF(self.buttons[i].geometry()))
            self.anim.start()
        self.update()

    def paintEvent(self,event):
        super().paintEvent(event)
        rect=self.pos if self.anim.state()==QVariantAnimation.Running and self.pos else QRectF(self.buttons[self.index].geometry())
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for r,alpha in [(4,5),(2,8),(1,10)]:
            p.setBrush(shade('#292435',alpha))
            p.drawRoundedRect(rect.adjusted(-r,1,r,r+2),22,22)
        p.setBrush(QColor('#ffffff'))
        p.drawRoundedRect(rect,19,19)
        p.end()

PALETTE=[
    ('#ffcf78','#ff7827','#dc410b'),('#ffbfa7','#f5768b','#a93566'),
    ('#e8c6ff','#a989f0','#6752c3'),('#9ce5ff','#58b2ef','#316cd3'),
    ('#b5f6dd','#48c8ae','#137d8a'),('#ffe3ac','#f6ac48','#ce6414'),
    ('#98e0f3','#748aed','#454099'),('#ffcfee','#dc85c8','#984889'),
    ('#ffd8b3','#fc713a','#992b30')
]


def sphere(p,x,y,r,i):
    a,b,c=PALETTE[i]
    p.save()
    p.translate(x,y)
    p.scale(r/24,r/24)
    p.setPen(Qt.NoPen)
    g=QRadialGradient(1,9,22)
    g.setColorAt(.5,shade(c,74))
    g.setColorAt(1,shade(c,0))
    p.setBrush(g)
    p.drawEllipse(QPointF(1,9),22,22)
    clip=QPainterPath()
    clip.addEllipse(QPointF(0,0),24,24)
    p.setClipPath(clip)
    g=ramp(QRadialGradient(-9,-16,43),[(0,'#ffffff'),(.22,a),(.61,b),(.85,c),(1,a)])
    p.fillPath(clip,g)
    p.rotate((-24,15,35,-37,33,-32,16,-9,27)[i])
    path=QPainterPath(QPointF(-28,2))
    path.cubicTo(-9,-22,5,19,28,-6)
    path.lineTo(28,32)
    path.lineTo(-28,32)
    path.closeSubpath()
    p.fillPath(path,ramp(QLinearGradient(0,-5,2,24),[(0,shade('#ffffff',146)),(.46,shade(a,26)),(1,shade(c,115))]))
    for n in range(7):
        curve=QPainterPath(QPointF(-27,3+n))
        curve.cubicTo(-12,-16+n*2.9,6,20-n*.5,27,-7+n)
        p.setPen(QPen(shade('#ffffff',95-n*9),.65))
        p.drawPath(curve)
    p.rotate(-25)
    p.setPen(Qt.NoPen)
    p.setBrush(ramp(QLinearGradient(0,-23,0,-6),[(0,shade('#fff',221)),(1,shade('#fff',0))]))
    p.drawEllipse(QRectF(-14,-22,27,13))
    p.setBrush(ramp(QRadialGradient(0,0,24),[(0,shade('#fff',0)),(.8,shade('#fff',0)),(.98,shade('#fff',91))]))
    p.drawEllipse(QPointF(),24,24)
    p.restore()


@lru_cache(maxsize=9)
def orb_image(index):
    pix=QPixmap(128,128)
    pix.fill(Qt.transparent)
    p=QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    sphere(p,64,64,48,index)
    p.end()
    return pix


@lru_cache(maxsize=12)
def font(px,weight=QFont.Normal):
    face=QFont('Segoe UI')
    face.setPixelSize(px)
    face.setWeight(weight)
    return face


class Card(QPushButton):
    def __init__(self,i,name):
        super().__init__(name)
        self.i=i
        self.description=''
        self.setObjectName('card')
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
        self.setMinimumSize(155,60)
        self.setMaximumHeight(92)

    def sizeHint(self):
        return QSize(200,76)

    def paintEvent(self,event):
        p=QPainter(self)
        on=self.isChecked()
        hot=self.underMouse() and self.isEnabled()
        dy=1 if self.isDown() else (-1 if hot and self.window().motion else 0)
        rect=QRectF(self.rect()).adjusted(4,3+dy,-4,-6+dy)
        surface(self,p,rect,19,shade('#ffdcc3',99) if on else None,hot or on)
        if on or hot or self.hasFocus():
            color='#e9560b' if on else '#b9b8bf'
            if self.hasFocus() and not on:
                color='#953e13'
            p.setPen(QPen(QColor(color),1.55 if on else 1.1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect,19,19)
        mid=rect.center().y()
        compact=self.width()<200
        r=min(18 if compact else 21,rect.height()*.33)
        x=r+17
        a=r*(1.055 if hot and self.window().motion else 1.)*4/3
        orb=orb_image(self.i)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(QRectF(x-a,mid-a,2*a,2*a),orb,QRectF(orb.rect()))
        start=x+r+(9 if compact else 13)
        right=rect.right()-20
        p.setPen(QColor('#282931'))
        p.setFont(font(15 if compact else 16,QFont.DemiBold))
        p.drawText(QRectF(start,mid-22,right-start,24),Qt.AlignVCenter,self.text())
        p.setPen(QColor('#5a5458' if on else '#60606a'))
        p.setFont(font(12 if compact else 13))
        p.drawText(QRectF(start,mid+1,rect.right()-start-5,19),Qt.AlignVCenter,self.description)
        pos=QPointF(rect.right()-17,rect.top()+16)
        if on:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#ee570d'))
            p.drawEllipse(pos,8.5,8.5)
            p.setPen(QPen(QColor('#fff'),1.7,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
            p.drawPolyline([pos+QPointF(-3.6,0),pos+QPointF(-1,2.5),pos+QPointF(3.6,-2.9)])
        else:
            p.setPen(QColor('#76737b'))
            p.setFont(font(11,QFont.DemiBold))
            p.drawText(QRectF(pos.x()-7,pos.y()-9,14,18),Qt.AlignCenter,str(self.i+1))
        p.end()


class Switch(QPushButton):
    def __init__(self,text):
        super().__init__(text)
        self.setObjectName('switch')
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        self.slide=QVariantAnimation(self)
        self.slide.setDuration(130)
        self.slide.valueChanged.connect(lambda _:self.update())
        self.toggled.connect(self.move_thumb)

    def move_thumb(self,checked):
        self.slide.stop()
        if self.isVisible() and getattr(self.window(),'motion',False):
            self.slide.setStartValue(float(not checked))
            self.slide.setEndValue(float(checked))
            self.slide.start()

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text())+52,29)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.hasFocus():
            p.setPen(QPen(QColor('#c85312'),1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),10,10)
        if not self.isEnabled():
            p.setOpacity(.57)
        y=self.height()*.5
        p.setPen(Qt.NoPen)
        on=self.isChecked()
        p.setBrush(QColor(('#ed5200' if self.underMouse() else '#fd651c') if on else '#ababb4'))
        p.drawRoundedRect(QRectF(4,y-10,35,20),10,10)
        t=self.slide.currentValue() if self.slide.state()==QVariantAnimation.Running else float(on)
        p.setBrush(shade('#593126',50))
        p.drawEllipse(QPointF(14+t*15,y+1),8.3,8.3)
        p.setBrush(QColor('#fff'))
        p.drawEllipse(QPointF(14+t*15,y),7.7,7.7)
        p.setPen(QColor('#303136'))
        p.drawText(QRectF(46,0,self.width()-46,self.height()),Qt.AlignVCenter,self.text())
        p.end()


class Trace(QWidget):
    """Live level history. Only scalar meter values reach the view."""
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.setMinimumWidth(70)
        self.history=[]
        self.running=False
        self.setAccessibleName('Voice level history')

    def push(self,level):
        if level is None:
            self.history.clear()
            self.running=False
        else:
            self.running=True
            self.history.append(min(1.,max(0.,level)*4)**.57)
            self.history=self.history[-100:]
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w,h=self.width(),self.height()
        if w<96:
            p.end()
            return
        n=min(91,int(w/5.3))
        cursor=self.window().shine
        focus=(cursor.x()-self.mapTo(self.window(),QPoint()).x())/w if cursor else .53
        for i in range(n):
            f=i/(n-1)
            fade=math.sin(math.pi*f)**.7
            if self.running:
                level=self.history[i-n] if n-i<=len(self.history) else 0.
            else:
                high=.19+.5*math.exp(-((f-.44)/.24)**2)
                level=high*(.18+.82*abs(math.cos(f*14+.5)*math.cos(f*35)))
                level+=.13*math.exp(-((f-focus)/.12)**2)
            amp=1.2+min(33,h*.39)*level*fade
            p.setPen(QPen(shade('#f65e12',int(28+193*fade)),2.9,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(QPointF(f*(w-6)+3,h*.5-amp),QPointF(f*(w-6)+3,h*.5+amp))
        p.end()

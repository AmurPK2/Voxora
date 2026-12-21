"""Private listening room. Only prepared public clips and headphone playback."""
import random,json
import numpy as np
import sounddevice as sd
from scipy.io import wavfile
from scipy.signal import resample_poly
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QComboBox,QVBoxLayout,QGridLayout,QSlider,QButtonGroup
from PySide6.QtGui import QKeySequence,QShortcut
from visuals import label,row,button,panel
from engine import ROOT,RATE,audio_options,virtual_output

LAB=ROOT/'lab'


class ListeningRoom(QDialog):
    def paintEvent(self,event):
        from glass import paint_sky,QPainter
        painter=QPainter(self)
        paint_sky(painter,self)
        painter.end()

    def __init__(self,parent,device):
        super().__init__(parent)
        self.setWindowTitle('Voxora  ·  Listening room')
        self.setObjectName('app')
        self.resize(742,492)
        if not device or virtual_output(device):
            raise ValueError('Select your headphones to listen privately.')
        self.device=device
        data=json.loads((LAB/'library.json').read_text(encoding='utf-8'))
        self.phrases=data['phrases']
        self.player=None
        self.looping=False
        self.blind=False
        self.index=2
        self.clips=[]
        self.position=0
        self.keys=[]
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        box=QVBoxLayout(self)
        box.setContentsMargins(22,18,22,17)
        box.setSpacing(10)
        box.addLayout(row(label('Listening room','title'),None,label('Public samples  ·  Mic off','local')))
        self.phrase=QComboBox()
        self.phrase.setAccessibleName('Source phrase')
        for n,r in enumerate(self.phrases):
            self.phrase.addItem(f"{n+1:02}   ·   {r['label']}   ·   {r['hz']} Hz")
        self.compare=QComboBox()
        self.compare.setAccessibleName('Comparison voice')
        for key,name in data['voices']:
            self.compare.addItem(name,key)
        self.compare.setMinimumWidth(124)
        self.phrase.setMinimumWidth(390)
        box.addLayout(row(self.phrase,None,label('Compare with','dim'),self.compare))
        quote,inner=panel()
        inner.setContentsMargins(18,12,18,12)
        self.prompt=label('')
        self.prompt.setTextFormat(Qt.PlainText)
        self.prompt.setWordWrap(True)
        self.prompt.setMinimumHeight(52)
        self.prompt.setStyleSheet('font-size:18px;font-weight:500;color:#303136')
        inner.addWidget(self.prompt)
        self.slider=QSlider(Qt.Horizontal)
        self.slider.setRange(0,1000)
        self.slider.setAccessibleName('Playback position')
        self.slider.valueChanged.connect(self.seek)
        self.time=label('','dim')
        self.time.setMinimumWidth(95)
        inner.addLayout(row(self.slider,self.time))
        box.addWidget(quote)
        self.group=QButtonGroup(self)
        self.options=[]
        grid=QGridLayout()
        grid.setSpacing(8)
        for i in range(6):
            b=button('')
            b.setCheckable(True)
            b.setMinimumHeight(50)
            b.setStyleSheet('QPushButton{border-radius:17px;text-align:left;padding:9px 12px;font-size:14px}'
                            'QPushButton:checked{background:#fff1e7;border:1px solid #ff6b25;color:#a53c07;font-weight:600}')
            self.group.addButton(b,i)
            self.options.append(b)
            grid.addWidget(b,i//3,i%3)
            self.keys.append(QShortcut(QKeySequence(str(i+1)),self))
            self.keys[-1].activated.connect(lambda n=i:self.select(n))
        self.group.idClicked.connect(self.select)
        for c in range(3):grid.setColumnStretch(c,1)
        box.addLayout(grid)
        self.status=label('','dim')
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(34)
        box.addWidget(self.status)
        self.play=button('Play','primary')
        self.play.setMinimumSize(118,48)
        self.play.clicked.connect(self.toggle)
        self.restart=button('Restart')
        self.restart.clicked.connect(self.rewind)
        self.loop=button('Loop')
        self.loop.setCheckable(True)
        self.loop.setStyleSheet('QPushButton:checked{background:#fff0e6;color:#a74009;border:1px solid #fc6b29}')
        self.loop.toggled.connect(self.repeat)
        self.hide_names=button('Shuffle && hide names','route')
        self.hide_names.clicked.connect(self.shuffle)
        self.close_btn=button('Close')
        self.close_btn.clicked.connect(self.reject)
        box.addLayout(row(self.play,self.restart,self.loop,None,self.hide_names,self.close_btn))
        for b in [self.play,self.restart,self.loop,self.hide_names,self.close_btn,*self.options]:
            b.setAutoDefault(False)
        self.phrase.currentIndexChanged.connect(self.reload)
        self.compare.currentIndexChanged.connect(self.alternate)
        self.reload()

    def reload(self,*_):
        self.stop()
        self.position=0
        self.clips=[]
        r=self.phrases[self.phrase.currentIndex()]
        self.prompt.setText(r['text'])
        self.names=['Source','Yomi · Classic','Yomi · Natural','Yomi · Expressive','Yomi · Distinct',self.compare.currentText()+' · Natural']
        try:
            files=r['files']
            for key in ('original','classic','natural','expressive','distinct',self.compare.currentData()):
                path=(LAB/files[key]).resolve(strict=True)
                if path.parent!=(LAB/'demos').resolve() or path.suffix!='.wav':
                    raise ValueError('Unexpected file path')
                sr,x=wavfile.read(path)
                if sr!=16000 or x.ndim!=1 or x.dtype!=np.int16 or not 0<len(x)<RATE*5:
                    raise ValueError('Unexpected sample format')
                y=resample_poly(x.astype('float32')/32768.,3,1)
                self.clips.append(np.clip(y,-.97,.97))
            if len({len(c) for c in self.clips})!=1:
                raise ValueError('Samples do not align')
        except Exception as exc:
            self.clips=[]
            self.status.setText('Could not load the demo. '+str(exc))
        for b in [self.play,self.restart,self.slider,self.hide_names,*self.options]:
            b.setEnabled(bool(self.clips))
        self.arrange()
        if self.clips:
            self.hint()
            self.tick()

    def arrange(self):
        self.order=list(range(len(self.names)))
        if self.blind:
            random.shuffle(self.order)
        for i,k in enumerate(self.order):
            name=f'Take {i+1}' if self.blind else self.names[k]
            self.options[i].setText(f'{i+1}    '+name)
        self.options[self.order.index(self.index)].setChecked(True)

    def alternate(self,*_):
        self.index=5
        self.reload()

    def hint(self):
        self.status.setText('Press Play, then use keys 1–6 to switch at the same point in the sentence.')

    def shuffle(self):
        self.stop()
        self.position=0
        self.blind=not self.blind
        self.compare.setEnabled(not self.blind)
        self.hide_names.setText('Reveal names' if self.blind else 'Shuffle && hide names')
        self.arrange()
        if self.blind:self.select(0)
        self.hint()
        self.tick()

    def select(self,slot):
        if not self.clips:return
        self.index=self.order[slot]
        self.options[slot].setChecked(True)
        if self.position>=len(self.clips[0]):self.position=0
        self.tick()

    def seek(self,value):
        if self.clips:
            self.position=int(value*len(self.clips[0])/1000)
            self.update_time()

    def rewind(self):
        self.seek(0)
        self.tick()

    def repeat(self,on):
        self.looping=on

    def write(self,out,frames,*_):
        out.fill(0)
        clip=self.clips[self.index]
        p=self.position
        left=len(clip)-p
        if left<=0 and not self.looping:raise sd.CallbackStop
        n=min(frames,max(0,left))
        out[:n]=clip[p:p+n,None]
        end=p+n
        if n<frames and self.looping:
            end=frames-n
            out[n:]=clip[:end,None]
        if self.position==p:self.position=end

    def toggle(self):
        if self.player:
            self.stop()
            return
        if not self.clips:return
        if self.position>=len(self.clips[0]):self.position=0
        try:
            self.player=sd.OutputStream(**audio_options(self.device,'output'),callback=self.write)
            self.player.start()
            self.play.setText('Pause')
            self.timer.start(45)
            self.hint()
        except Exception as exc:
            self.stop()
            self.status.setText('Headphone playback failed. '+str(exc))

    def update_time(self):
        self.time.setText(f'{self.position/RATE:.1f} / {len(self.clips[0])/RATE:.1f} s')

    def tick(self):
        if not self.clips:return
        if self.player and not self.player.active:self.stop()
        self.slider.blockSignals(True)
        self.slider.setValue(round(self.position*1000/len(self.clips[0])))
        self.slider.blockSignals(False)
        self.update_time()

    def stop(self):
        self.timer.stop()
        if self.player:
            self.player.abort(ignore_errors=True)
            self.player.close(ignore_errors=True)
            self.player=None
        self.play.setText('Play')

    def done(self,code):
        self.stop()
        self.clips=[]
        super().done(code)

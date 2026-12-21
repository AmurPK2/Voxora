"""One local reading for every voice. This dialog never opens an output stream."""
import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QVBoxLayout, QGridLayout, QProgressBar, QComboBox, QPushButton, QStackedWidget, QWidget
from engine import Session,BLOCK
from fitting import fit_all,commit,NAMES
from visuals import label,row,button,panel,Meter
from studio import display
from glass import QPainter,paint_sky

LIMIT=45
PASSAGE=[
    'Hei, det er meg. Jeg snakker helt vanlig, akkurat som når vi sitter på Discord.',
    'Sju små skyer seiler over sjøen. Kan du høre forskjell på ski, kjøtt og sykkel?',
    'På bordet står en blå kopp, et rødt eple og et glass med is.',
    'Wait, did you really see that? I thought we had five minutes left!',
    'Nå snakker jeg litt roligere. Og nå er jeg skikkelig glad for å se deg!',
]


class MyVoice(QDialog):
    def paintEvent(self,event):
        p=QPainter(self)
        paint_sky(p,self)
        p.end()

    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self.names=NAMES if owner.has_ai else NAMES[:9]
        self.session=self.job=self.audio=None
        self.stats=None
        self.setObjectName('app')
        self.setWindowTitle('Voxora  ·  My voice')
        self.setMinimumWidth(650)
        self.resize(760,590)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(24,18,24,22)
        layout.setSpacing(9)
        self.badge=label('On this PC  ·  Mic off','local')
        layout.addLayout(row(label('My voice','title'),None,self.badge))
        self.device=label(owner.mic.currentText() or 'No physical microphone selected','meta')
        self.device.setTextFormat(Qt.PlainText)
        self.device.setWordWrap(True)
        layout.addWidget(self.device)
        self.pages=QStackedWidget()
        layout.addWidget(self.pages,1)
        reading,body=panel()
        body.setSpacing(7)
        body.addWidget(label(f'One reading for all {len(self.names)} presets','head'))
        note=label('Speak normally and pause between lines. Press Finish when you’re done.','meta')
        note.setWordWrap(True)
        body.addWidget(note)
        body.addStretch(1)
        for i,phrase in enumerate(PASSAGE,1):
            number=label(f'{i:02}','value')
            number.setFixedWidth(22)
            words=label(phrase)
            words.setWordWrap(True)
            words.setStyleSheet('font-size:16px;color:#262730')
            body.addLayout(row(number,words,gap=8))
            body.addStretch(1)
        self.pages.addWidget(reading)
        review,inner=panel()
        self.saved=label('','head')
        inner.addWidget(self.saved)
        self.summary=label('','meta')
        self.summary.setWordWrap(True)
        inner.addWidget(self.summary)
        self.selector=QComboBox()
        self.selector.setAccessibleName('Review personalized preset')
        for i,name in enumerate(self.names):
            category='Effects' if i<9 else ('AI voices' if i<17 else 'Anime')
            self.selector.addItem(f'{category}   /   {display(name)}',name)
        self.selector.currentIndexChanged.connect(self.detail)
        inner.addLayout(row(self.selector,None,label('Saved tuning','local')))
        self.grid=QGridLayout()
        self.grid.setHorizontalSpacing(22)
        self.grid.setVerticalSpacing(6)
        self.cells=[]
        for i,name in enumerate(['Pitch','Tone','Volume','Strength','Low mids','Presence','Sibilance']):
            rownum,col=divmod(i,4)
            self.grid.addWidget(label(name,'dim'),rownum*2,col)
            value=label('','state')
            self.cells.append(value)
            self.grid.addWidget(value,rownum*2+1,col)
        inner.addLayout(self.grid)
        self.reason=label('','meta')
        self.reason.setWordWrap(True)
        self.reason.setTextFormat(Qt.PlainText)
        inner.addWidget(self.reason)
        self.pages.addWidget(review)
        self.status=label('','state')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        self.meter=Meter()
        self.meter.setFixedWidth(148)
        line=row(self.status,self.meter)
        line.setStretch(0,1)
        layout.addLayout(line)
        self.progress=QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0,1000)
        self.progress.setFixedHeight(6)
        self.progress.setStyleSheet('QProgressBar{background:#e1dfe4;border:none;border-radius:3px}QProgressBar::chunk{background:#f96011;border-radius:3px}')
        layout.addWidget(self.progress)
        self.hint=label('','dim')
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.record=button('Record','primary')
        self.record.setMinimumSize(174,48)
        self.record.clicked.connect(self.action)
        self.cancel=button('Close')
        self.cancel.clicked.connect(self.reject)
        self.undo=button('Undo tuning','link')
        self.undo.clicked.connect(self.restore)
        self.undo.setToolTip('Restore all voice settings from before your most recent reading')
        self.review=button('View saved','route')
        self.review.clicked.connect(self.results)
        layout.addLayout(row(self.undo,self.review,None,self.cancel,self.record))
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
            b.setDefault(False)
        self.idle()
        if owner.personal:
            self.results()
        self.cancel.setFocus()

    def idle(self):
        self.timer.stop()
        self.pages.setCurrentIndex(0)
        self.record.setEnabled(bool(self.owner.mic.currentData()))
        self.record.setText('Record · 45s max')
        self.badge.setText('On this PC  ·  Mic off')
        self.cancel.setText('Close')
        self.status.setText('Ready to read' if self.owner.mic.currentData() else 'Choose a microphone first')
        self.progress.setValue(0)
        self.meter.put(None)
        self.undo.setVisible(bool(self.owner.pick.get('voice_before')))
        self.review.setVisible(bool(self.owner.personal))
        self.hint.setText('Mute other calls first. Voxora keeps your reading in memory, tests each preset and saves only the tuning. Your Windows input stays unchanged.')

    def results(self):
        if not self.owner.personal: return
        self.idle()
        self.pages.setCurrentIndex(1)
        self.record.setEnabled(bool(self.owner.mic.currentData()))
        self.record.setText('New reading')
        effects_only = self.owner.pick.get('effects_only_fit') or not self.owner.has_ai
        self.saved.setText('9 effects personalized' if effects_only else '25 presets personalized')
        note=f'Base pitch {self.owner.hz:.0f} Hz' if self.owner.hz else 'Personal tuning'
        if self.stats:
            p=self.stats
            note+=f"   ·   Typical range {p['low_hz']:.0f}–{p['high_hz']:.0f} Hz   ·   Dynamics {p['dynamics_db']:.1f} dB"
        self.summary.setText(note)
        self.selector.setCurrentIndex(self.names.index(self.owner.presets[self.owner.index].name))
        self.detail()
        self.review.hide()
        self.progress.setValue(1000)
        self.status.setText('Saved on this PC  ·  Mic off')
        if effects_only:
            self.hint.setText('All nine effects have been tested. Repeat the reading with AI packs installed to check the estimated AI settings.')
        else:
            self.hint.setText('All 9 effects and 16 AI voices use your tuning. Reset returns a preset to these values. Undo tuning restores your previous setup.')

    def detail(self,*_):
        recipe=self.owner.personal.get(self.selector.currentData())
        if not recipe: return
        pitch,tone,gain,mix=recipe['level']
        target=recipe['target']
        values=[f'{target} Hz' if target else f'{pitch/2:+g} st',f'{tone/2:+g} st',
                f'{gain:+d} dB',f'{mix}%',*(f'{db:+.1f} dB' for db in recipe['eq'])]
        for cell,value in zip(self.cells,values):
            cell.setText(value)
        self.reason.setText(recipe['reason'])

    def restore(self):
        if self.session or self.job:return
        try:
            commit(self.owner)
            self.stats=None
            self.results() if self.owner.personal else self.idle()
            self.status.setText('Previous tuning restored')
        except Exception as e:
            self.status.setText(str(e))

    def action(self):
        try:
            if self.pages.currentIndex()==1:
                self.idle()
                return
            if self.session:
                self.finish()
                return
            if self.job or self.owner.mode!='idle' or self.owner.session is not None:return
            mic=self.owner.mic.currentData()
            if not mic:return
            self.undo.hide()
            self.review.hide()
            self.badge.setText('Recording  ·  Local only')
            self.hint.setText('Read the five lines, then press Finish. Cancel discards this take without changing your settings.')
            self.record.setText('Finish')
            self.cancel.setText('Cancel')
            self.status.setText('Listening…')
            self.session=Session(self.owner.settings)
            self.audio=np.zeros((LIMIT*100,BLOCK),'f')
            self.session.recording=self.audio
            self.session._open(mic,'input',self.session._calibrate)
            self.timer.start(50)
        except Exception as exc:
            self.problem(exc)

    def finish(self):
        s=self.session
        if not s:return
        if error:=s.health(): raise ValueError(error)
        s.close()
        self.session=None
        self.badge.setText('On this PC  ·  Mic off')
        self.meter.put(None)
        self.record.setEnabled(False)
        self.record.setText('Analyzing…')
        self.progress.setValue(0)
        self.status.setText('Checking voice and input level…')
        self.hint.setText('Testing your reading privately through each preset. Nothing plays aloud. Settings are saved together after all checks pass.')
        self.job=fit_all(self.audio[:s.blocks],self.owner.delivery.currentData(),self.owner.has_ai)
        self.timer.start(4)

    def tick(self):
        try:
            s=self.session
            if s:
                if error:=s.health(): raise ValueError(error)
                self.meter.put(s.level)
                self.progress.setValue(int(10*s.blocks/LIMIT))
                elapsed=s.blocks/100
                status='Input very low' if s.peak<.001 and elapsed>2 else 'Recording'
                self.status.setText(f'{status}  ·  {elapsed:.0f} / {LIMIT} s')
                if s.complete:self.finish()
            elif self.job:
                try:
                    name,step=next(self.job)
                except StopIteration as done:
                    profile,plan=done.value
                    self.discard()
                    commit(self.owner,profile,plan)
                    self.stats=profile
                    self.results()
                    return
                self.progress.setValue(round(1000*step/len(self.names)))
                self.status.setText(f'Checking {display(name)}  ·  {int(step)+1} of {len(self.names)}')
                self.record.setText('Tuning…')
        except Exception as exc:
            self.problem(exc)

    def discard(self):
        self.timer.stop()
        s,self.session=self.session,None
        job,self.job=self.job,None
        try:
            if s:s.close()
            if job:job.close()
        finally:
            if self.audio is not None:
                self.audio.fill(0)
                self.audio=None

    def problem(self,exc):
        self.discard()
        self.idle()
        self.status.setText(str(exc))
        self.hint.setText('No tuning was changed. Try again at your normal speaking level.')

    def done(self,code):
        self.discard()
        super().done(code)

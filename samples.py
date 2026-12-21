"""Opt-in comparison. Raw audio lives only in the input buffer during conversion."""
from datetime import datetime
from dataclasses import replace
import time
from math import log2
import numpy as np
import sounddevice as sd
from scipy.io import wavfile
from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog,QVBoxLayout,QGridLayout,QMessageBox,QProgressBar
from engine import ANIME_VOICES, ANIME_LABELS, ANIME_CLARITY, ANIME_MODELS
from engine import (AutoPitch,Session,Converter,Settings,ROOT,RATE,BLOCK,speech_pitch,audio_options,ALL_VOICES as VOICES)
from visuals import label,row,button,panel,Meter,icon

TEXT = ('Hey, it’s me. I picked up fresh bread and blueberries on the way home. '
        'It’s so quiet outside today. Should we meet by the lake at seven?')
TEXT_NO = ('Hei, det er meg. Jeg kjøpte ferskt brød og blåbær på vei hjem. '
        'Det er så stille ute i dag. Skal vi møtes ved sjøen klokka sju?')
CHOICES = [
    ('Skye · Reference', '01-Skye',10,203,.5,90),
    ('Ida · Clear', '02-Ida',323,213,.5,80),
    ('Mira · Light', '03-Mira',238,202,1.,80),
    ('Ella · Airy', '04-Ella',1500,210,1.5,80),
    ('Nora · Full','05-Nora',1231,195,.5,80),
]
SECONDS = 15


def anime_choices(current=0):
    picks = [0,1,2,current if current>=4 else 3]
    result = [CHOICES[0]]
    for n,i in enumerate(picks,2):
        v = ANIME_VOICES[i]
        result.append((v.name+' · '+ANIME_LABELS[i],f'{n:02}-{v.name}',v.index,
                       v.target,v.timbre,ANIME_CLARITY[i]))
    return result


def style_choices(owner):
    # Keep the same mic take, voice, timbre, clarity and target across styles.
    voice=owner.presets[owner.index] if owner.ai else ANIME_VOICES[4]
    s=owner.settings
    idx=voice.index
    target=(s.target or voice.target) if owner.ai else voice.target
    tone=s.timbre if owner.ai else voice.timbre
    strength=s.amount if owner.ai else 65
    styles=['natural','expressive','distinct','revoice']
    if idx in (2000,2001):
        styles.remove('distinct')
    results=[(voice.name+' · '+mode.title(),f'{i:02}-{voice.name}-{mode}',idx,
              target,tone,strength,mode) for i,mode in enumerate(styles,1)]
    for ref in [CHOICES[0],('Yomi · Reference','',2100,217,0,65),CHOICES[1]]:
        if ref[2]==idx:continue
        results.append((ref[0],f'{len(results)+1:02}-'+ref[0].split(' ')[0],*ref[2:],'natural'))
        if len(results)==5:break
    return results


def clean_take(x):
    energy = np.sqrt(np.mean(x*x,axis=1))
    high = np.percentile(energy,95)
    active = np.flatnonzero(energy>max(.00032,.04*high))
    if len(active)<130 or high<.00042:
        raise ValueError('Too little speech detected. Check your microphone and try again.')
    data = x[max(0,active[0]-18):min(len(x),active[-1]+30)].copy()
    if np.mean(np.abs(data)>.999)>.015:
        data.fill(0)
        raise ValueError('Audio is clipping. Move the microphone a little farther away and try again.')
    hz = speech_pitch(data.reshape(-1))
    if not hz:
        data.fill(0)
        raise ValueError('Could not detect a steady pitch. Speak at a natural pace and try again.')
    return data,hz


def setting(i,hz,choices=CHOICES):
    _,_,idx,target,tone,clarity,*style = choices[i]
    pitch = min(19. if idx in ANIME_MODELS else 16.,max(-10.,round(96*log2(target/hz))/8))
    return Settings(idx,pitch,tone,6,'',clarity,target,hz,style[0] if style else 'natural')


def personalized(owner,choices):
    if not owner.personal:
        return choices
    # Voice lab A/B playback should use the same personal tone and target as live.
    result=[]
    for desc,fn,idx,target,tone,mix,*style in choices:
        v=next(v for v in VOICES+ANIME_VOICES if v.index==idx)
        base=owner.personal[v.name]
        levels=owner.values.get(v.name,owner.pick.get('levels',{}).get(v.name,base['level']))
        target=owner.targets.get(v.name,base['target'])
        result.append((desc,fn,idx,target,levels[1]/2,levels[3],*style))
    return result


def process(data,hz,folder,choices=CHOICES,personal=None):
    # Feed the live processor identical audio, including a short end pad.
    # No raw input or pitch track is written to disk.
    pad = np.zeros(BLOCK,'float32')
    for i,(name,filename,*_) in enumerate(choices):
        yield i,0,None
        s = setting(i,hz,choices)
        if personal:
            v=next(v for v in VOICES+ANIME_VOICES if v.index==s.voice)
            s=replace(s,eq=tuple(personal[v.name]['eq']),gain=personal[v.name]['level'][2])
        processor = Converter(s)
        ctl = AutoPitch(hz)
        result = np.empty((len(data)+18,BLOCK),'float32')
        for j in range(len(result)):
            block = data[j] if j<len(data) else pad
            result[j] = processor.render(block,ctl.apply(block,s))
            if j%45==44:
                yield i,j/len(result),None
        del processor
        if np.std(result)<.0005 or not np.isfinite(result).all():
            raise ValueError('No processed audio. Check your microphone.')
        # Reject identical samples. Only the processed stream is exported.
        audio = result.reshape(-1)
        if np.array_equal(result[:len(data)],data):
            raise ValueError('The voice was unchanged. This sample was not saved.')
        energy = np.sqrt(np.mean(result*result,axis=1))
        gain = min(6.,.84/max(.0001,float(np.max(abs(audio)))),.070/max(.0001,float(np.percentile(energy,90))))
        path = folder/(filename+'.wav')
        folder.mkdir(parents=True,exist_ok=True)
        wavfile.write(path,RATE,np.rint(audio*(gain*32767)).astype('<i2'))
        yield i,1.,path


class Samples(QDialog):
    def paintEvent(self,event):
        from glass import paint_sky, QPainter
        painter=QPainter(self)
        paint_sky(painter,self)
        painter.end()

    def __init__(self,owner):
        super().__init__(owner)
        self.owner = owner
        self.voices=personalized(owner,anime_choices(owner.index) if owner.anime else CHOICES)
        self.styles=personalized(owner,style_choices(owner))
        compare = owner.settings.voice == 2100 and owner.ai
        self.choices = self.styles if compare else self.voices
        self.setWindowTitle('Voxora  ·  Voice lab')
        self.setObjectName('app')
        self.setMinimumWidth(620)
        self.resize(664,584)
        self.session = self.job = self.data = self.playback = None
        self.files = {}
        self.hz = None
        self.active_play = -1
        box = QVBoxLayout(self)
        box.setContentsMargins(20,14,20,14)
        box.setSpacing(7)
        box.addLayout(row(label('Voice lab','title'),None,label('On this PC','local')))
        self.language = button('Norsk','link')
        self.language.setToolTip('Switch the reading passage between English and Norwegian')
        self.language.setCheckable(True)
        self.language.setAutoDefault(False)
        self.language.toggled.connect(self.switch_passage)
        self.compare = button('Compare styles','link')
        self.compare.setCheckable(True)
        self.compare.setChecked(compare)
        self.compare.setAutoDefault(False)
        self.compare.toggled.connect(self.switch_set)
        self.compare.setText('Compare voices' if compare else 'Compare styles')
        self.comparison = label('One take  ·  '+('Delivery styles' if compare else 'Voice presets'),'dim')
        self.public = button('Demo library','link')
        self.public.setAutoDefault(False)
        self.public.setToolTip('Compare public examples in Voxora. No recording.')
        self.public.setVisible((ROOT/'lab/library.json').is_file())
        self.public.clicked.connect(self.open_library)
        box.addLayout(row(self.comparison,None,self.public,self.compare,self.language))
        script, inner = panel()
        inner.setContentsMargins(16,12,16,12)
        self.words = label(TEXT)
        self.words.setWordWrap(True)
        self.words.setStyleSheet('font-size:18px; font-weight:500; color:#303136;')
        inner.addWidget(self.words)
        box.addWidget(script)
        self.record = button('  Record 15 seconds','primary')
        self.record.setIcon(icon('mic','#ffffff'))
        self.record.setMinimumHeight(48)
        self.record.setAutoDefault(False)
        self.record.clicked.connect(self.begin)
        self.meter = Meter()
        self.cancel = button('Cancel')
        self.cancel.clicked.connect(self.reject)
        box.addLayout(row(self.record,self.meter,self.cancel))
        self.progress = QProgressBar()
        self.progress.setRange(0,1000)
        self.progress.setFixedHeight(6)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet('QProgressBar{border:none;background:#e7e6eb;border-radius:3px} QProgressBar::chunk{background:#ff651d;border-radius:3px}')
        box.addWidget(self.progress)
        self.status = label('Ready  ·  '+(owner.mic.currentText() or 'Demo library only'),'value')
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        privacy = label('Your mic turns on when you press Record. Only the converted samples are saved.','dim')
        privacy.setWordWrap(True)
        box.addWidget(privacy)
        results,inside = panel()
        inside.setContentsMargins(16,10,16,10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        self.playbtn,self.applybtn = [],[]
        self.names,self.pitches=[],[]
        for i,(name,filename,_,target,*_) in enumerate(self.choices):
            self.names.append(label(name))
            self.pitches.append(label(str(target)+' Hz','dim'))
            grid.addWidget(self.names[-1],i,0)
            grid.addWidget(self.pitches[-1],i,1)
            p = button('  Listen','','listen')
            p.clicked.connect(lambda checked=False,n=i:self.play(n))
            u = button('Use live','route')
            u.clicked.connect(lambda checked=False,n=i:self.apply(n))
            self.playbtn.append(p)
            self.applybtn.append(u)
            grid.addWidget(p,i,2)
            grid.addWidget(u,i,3)
        inside.addLayout(grid)
        box.addWidget(results)
        self.folder_btn = button('Open sample folder','link')
        self.folder_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))))
        box.addLayout(row(self.folder_btn,None,label('Use live selects a preset. Your mic stays off.','dim')))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.ready()

    def open_library(self):
        if self.session or self.job:return
        self.stop_play()
        try:
            from listening import ListeningRoom
            room = ListeningRoom(self,self.owner.headphones.currentData())
            room.exec()
            room.deleteLater()
        except Exception as exc:
            self.status.setText('Could not open the sample library. '+str(exc))

    def switch_set(self,styles):
        self.stop_play()
        self.choices = self.styles if styles else self.voices
        self.comparison.setText('One take  ·  '+('Delivery styles' if styles else 'Voice presets'))
        self.compare.setText('Compare voices' if styles else 'Compare styles')
        for i,(name,_,_,target,*_) in enumerate(self.choices):
            self.names[i].setText(name)
            self.pitches[i].setText(str(target)+' Hz')
        # Raw audio is already erased. Never reconvert a processed file.
        self.files.clear()
        self.progress.setValue(0)
        self.status.setText('Ready  ·  Press Record for a new take.')
        self.ready()

    def switch_passage(self,norwegian):
        self.words.setText(TEXT_NO if norwegian else TEXT)
        self.language.setText('English' if norwegian else 'Norsk')

    def ready(self):
        self.timer.stop()
        self.public.setEnabled(True)
        self.compare.setEnabled(True)
        self.record.setEnabled(bool(self.owner.mic.currentData()))
        self.record.setText('  Record again' if self.files else '  Record 15 seconds')
        self.cancel.setText('Close')
        self.folder_btn.setEnabled(bool(self.files))
        for i,p in enumerate(self.playbtn):
            p.setEnabled(i in self.files)
            self.applybtn[i].setEnabled(i in self.files)
        self.meter.put(None)

    def begin(self):
        try:
            self.stop_play()
            self.files.clear()
            self.ready()
            self.folder = ROOT/'Lydprøver'/datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
            self.session = Session(self.owner.settings)
            self.session.recording = np.zeros((SECONDS*100,BLOCK),dtype='float32')
            self.session._open(self.owner.mic.currentData(),'input',self.session._calibrate)
            self.public.setEnabled(False)
            self.compare.setEnabled(False)
            self.record.setEnabled(False)
            self.record.setText('  Recording…')
            self.cancel.setText('Cancel')
            self.timer.start(38)
        except Exception as e:
            self.problem(e)

    def tick(self):
        try:
            if self.session:
                s=self.session
                if err := s.health():
                    raise RuntimeError(err)
                self.meter.put(s.level)
                self.progress.setValue(int(s.blocks*10/SECONDS))
                self.status.setText(f'Read the passage aloud  ·  {max(0,SECONDS-s.blocks/100):.1f} s left')
                if s.complete:
                    buf = s.recording
                    s.close()
                    self.session = None
                    try:
                        self.data,self.hz=clean_take(buf)
                    finally:
                        buf.fill(0)
                    self.record.setText('  Creating samples…')
                    self.meter.put(None)
                    self.status.setText('Mic off  ·  Processing on this PC…')
                    base=(self.owner.hz or self.hz) if self.owner.personal else self.hz
                    self.job=process(self.data,base,self.folder,self.choices,self.owner.personal)
                    self.timer.start(2)
            elif self.job:
                try:
                    i,part,path = next(self.job)
                except StopIteration:
                    self.discard()
                    self.ready()
                    self.status.setText('Five samples ready. Listen and choose your favorite.')
                    return
                if path:
                    self.files[i]=path
                self.progress.setValue(int(1000*(i+part)/len(self.choices)))
                self.status.setText(f'Mic off  ·  {i+1} of 5  ·  {self.choices[i][0]}')
            elif self.playback:
                self.progress.setValue(int(1000*self.cursor/len(self.play_audio)))
                if not self.playback.active:
                    self.stop_play()
                    self.status.setText('Try another sample or select this voice for live use.')
        except Exception as e:
            self.problem(e)

    def play(self,i):
        try:
            old = self.active_play
            self.stop_play()
            if old==i:
                return
            sr,x = wavfile.read(self.files[i])
            if sr!=RATE:
                raise RuntimeError('Unexpected sample rate.')
            self.cursor=0
            self.play_audio=x.astype('float32')/32768.
            self.playback=sd.OutputStream(**audio_options(self.owner.headphones.currentData(),'output'),callback=self.play_block)
            self.active_play=i
            self.playbtn[i].setText('  Stop')
            self.status.setText('Playing in headphones  ·  '+self.choices[i][0])
            self.playback.start()
            self.timer.start(40)
        except Exception as e:
            self.problem(e)

    def play_block(self,out,frames,info,status):
        out.fill(0)
        chunk=self.play_audio[self.cursor:self.cursor+frames]
        if not len(chunk):
            raise sd.CallbackStop
        out[:len(chunk)] = chunk[:,None]
        self.cursor+=len(chunk)

    def stop_play(self):
        if self.playback:
            self.playback.abort(ignore_errors=True)
            self.playback.close(ignore_errors=True)
            self.playback=None
            self.play_audio=None
            self.playbtn[self.active_play].setText('  Listen')
            self.active_play=-1
            self.timer.stop()

    def discard(self):
        self.stop_play()
        if self.session:
            data = self.session.recording
            self.session.close()
            if data is not None:
                data.fill(0)
            self.session=None
        if self.job:
            self.job.close()
            self.job=None
        if self.data is not None:
            self.data.fill(0)
            self.data=None

    def problem(self,exception):
        self.discard()
        self.ready()
        self.status.setText(str(exception))

    def apply(self,i):
        self.discard()
        s=setting(i,self.hz,self.choices)
        win=self.owner
        if not win.personal:
            win.hz=self.hz
        win.auto.setChecked(True)
        win.bank(2 if s.voice in ANIME_MODELS else 1)
        index=next(k for k,v in enumerate(win.presets) if v.index==s.voice)
        v=win.presets[index]
        if not win.personal:
            win.values[v.name]=[round(2*s.pitch),round(2*s.timbre),s.gain,s.amount]
        win.targets[v.name]=s.target
        win.select(index)
        win.delivery.setCurrentIndex(win.delivery.findData(s.delivery))
        win.show_hz()
        win.save()
        win.status.setText(v.name+' selected')
        win.notes.setText('Press Start when you’re ready to use this voice.')
        self.accept()

    def done(self,code):
        self.timer.stop()
        self.discard()
        super().done(code)

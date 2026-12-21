"""Native desktop controls for Voxora."""
import os
from effects import PRESETS
from routing import Routing, capture_defaults, check_sender
import time
import math
from dataclasses import replace
import json
import sys
import ctypes
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QComboBox, QGridLayout, QButtonGroup, QMessageBox, QSlider, QSizePolicy)
from PySide6.QtGui import QIcon, QPixmap, QKeySequence, QShortcut
from PySide6.QtCore import Qt, QTimer, QSize
from visuals import THEME, icon, logo, VERSION
from studio import Studio, display
from pads import PadControls
from engine import ANIME_VOICES, ANIME_LABELS, ANIME_CLARITY
from engine import ROOT, Session, Settings, ALL_VOICES as VOICES, TEST_SECONDS, speech_pitch, endpoints

PREFS = ROOT / 'valg.json'


def prefs():
    try:
        data = json.loads(PREFS.read_text(encoding='utf-8'))
        return data if isinstance(data,dict) else {}
    except (OSError, ValueError):
        return {}


def ai_installed():
    """Check the optional pack without instantiating the plugin or opening audio."""
    from engine import VST, bank_for, model_path, validate_model
    if not VST.is_file():
        return False
    try:
        for bank in {bank_for(v.index) for v in VOICES + ANIME_VOICES}:
            model = model_path(bank)
            if not model.is_file():
                return False
            validate_model(model, bank)
    except (RuntimeError, OSError):
        return False
    return True


def choose(devices, terms):
    return next((d for term in terms if term for d in devices if term in d['name']), None)


class Window(Studio,PadControls):
    def __init__(self):
        super().__init__()
        self.setObjectName('app')
        self.setWindowTitle('Voxora')
        self.setWindowIcon(QIcon(str(ROOT/'assets/Voxora.ico')))
        available = self.screen().availableGeometry()
        self.resize(min(1030,available.width()-30),min(804,available.height()-48))
        self.setMinimumWidth(810)
        self.session = None
        self.mode = 'idle'
        self.inputs, self.outputs = endpoints()
        self.cables = [d for d in self.outputs if any(term in d['name'] for term in (
            'HitPaw Virtual Audio','SteelSeries Sonar - Microphone', 'CABLE Input ('))]
        self.phones = [d for d in self.outputs if d not in self.cables and any(t in d['name'].lower()
                        for t in ('headphones','headset','earphone','hodetelefon','hodetelefoner'))]
        self.inputs = [d for d in self.inputs if not any(t in d['name'] for t in
                       ('HitPaw Virtual','SteelSeries Sonar','CABLE Output','Stereo Mix'))]
        self.pick = prefs()
        self.has_ai = ai_installed()
        if not self.pick.get('new_voices') and self.pick.get('ai_name'):
            self.pick.update(new_voices=True,ai=True,ai_name='Ida',auto=True)
        # First 2.1 launch on this install. Preserve existing effect-only sessions.
        if PREFS == ROOT/'valg.json' and 'delivery' not in self.pick and self.pick.get('ai',True):
            self.pick.update(ai=True,anime=True,anime_name='Yomi',delivery='natural')
        from fitting import profile_plan
        self.personal = profile_plan(self.pick.get('personal'))
        self.hz = self.pick.get('hz')
        self.targets = self.pick.get('targets',{})
        self.old_defaults = {'Dame':[12,5,3,80],'Lys dame':[16,7,3,80]}
        self.new_profiles = set(self.pick.get('updated',[]))
        if not isinstance(self.hz,(int,float)) or not 66 <= self.hz <= 325:
            self.hz = None
        self.routing = Routing() if PREFS == ROOT/'valg.json' else Routing(PREFS.with_suffix('.route-test.json'))
        self.last_check = 0
        self.route_watch = None
        self.ai = bool(self.pick.get('ai', False))
        self.monitor_ok = True
        self.rows = []
        self.values = {}
        self.init_pads()
        self.build()
        self.headphones.currentIndexChanged.connect(self.stop_pads)
        if not self.has_ai:
            for control in (self.banks.button(1), self.banks.button(2), self.samples):
                control.setToolTip('Install the optional voice packs and restart Voxora. See README.md.')
            self.personal_btn.setToolTip('Read once to personalize all nine effects')
        if not (ROOT/'tests/norsk2.wav').is_file():
            self.demo.setToolTip('Preview a local audio file in headphones. Your mic stays off.')
        self.bank((2 if self.pick.get('anime') else int(self.ai)) if self.has_ai else 0)
        self.update_help()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.setInterval(40)
        self.escape = QShortcut(QKeySequence('Esc'),self)
        self.escape.activated.connect(self.stop)

    def default(self,v):
        pitch = v.pitch(self.hz or 116) if self.ai else v.shift
        if not self.ai and self.hz and v.name in ('Dame','Lys dame'):
            target = 196 if v.name=='Dame' else 215
            import math
            pitch = min(16,max(-10, round(24*math.log2(target/self.hz))/2))
        clarity = ANIME_CLARITY[ANIME_VOICES.index(v)] if self.anime else 80
        return [int(2*pitch), int(2*v.timbre), 6 if self.ai else 3, clarity]

    def bank(self,which):
        if which in (1,2) and not self.has_ai:
            return
        if which==3:
            if self.mode in ('idle','send','live'):
                self.show_board(True)
                if self.mode=='idle':self.save()
            return
        if self.mode!='idle' and which!=self.voice_bank:return
        if self.board_visible and self.mode=='idle':
            self.stop_pads()
        self.show_board(False)
        self.voice_bank=which
        self.ai = bool(which)
        self.anime = which==2
        self.name_key = ('fx_name','ai_name','anime_name')[which]
        self.terms.setVisible(self.anime)
        self.delivery.setVisible(self.ai)
        self.tabs.activate(which)
        self.banks.button(which).setChecked(True)
        self.presets = (PRESETS,VOICES,ANIME_VOICES)[which]
        self.rows[1][0].blockSignals(True)
        self.rows[1][0].setRange(-4 if self.ai else -16,4 if self.ai else 16)
        self.rows[1][0].blockSignals(False)
        self.rows[3][0].setToolTip('Emphasize consonants and even out the mic level. Set to zero to bypass.' if self.ai else 'Amount of coloration, echo or distortion.')
        cols=4 if self.ai else 3
        for card in self.cards:self.grid_cards.removeWidget(card)
        for i,card in enumerate(self.cards):
            if i<len(self.presets):
                self.grid_cards.addWidget(card,i//cols,i%cols)
            card.setVisible(i<len(self.presets))
            if i>=len(self.presets):
                continue
            v = self.presets[i]
            card.setText(display(v.name))
            card.description = ANIME_LABELS[i] if self.anime else ('Natural','Warm','Bright','Soft','Clear','Light','Airy','Full')[i] if self.ai else v.description
            card.setAccessibleName(f'{i+1}. {card.text()}, {card.description}')
            card.update()
            if v.name not in self.values:
                vals = self.pick.get('levels',{}).get(v.name)
                if v.name in self.old_defaults and v.name not in self.new_profiles:
                    if vals == self.old_defaults[v.name]:
                        vals = self.default(v)
                    self.new_profiles.add(v.name)
                limits = [(-24,38 if self.anime else 32),(-4,4) if self.ai else (-16,16),(-18,14),(0,100)]
                if not (isinstance(vals,list) and len(vals)==4 and all(type(x) is int and a<=x<=b for x,(a,b) in zip(vals,limits))):
                    vals = self.default(v)
                self.values[v.name] = vals
        self.select(next((i for i,v in enumerate(self.presets) if v.name==self.pick.get(self.name_key)),0))
        self.show_hz()

    def combo(self):
        combo = QComboBox()
        combo.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        combo.setCursor(Qt.PointingHandCursor)
        return combo

    @staticmethod
    def fill(combo, devices, terms):
        combo.clear()
        for d in devices:
            name = d['name'].split(' (SteelSeries Sonar Virtual')[0]
            combo.addItem(name,d)
        candidate = choose(devices, terms)
        if candidate:
            combo.setCurrentIndex(devices.index(candidate))

    def adjust_monitor(self,*_):
        db = self.hp_control.value()
        self.hp_value.setText(f'{db:+d} dB')
        if self.session:
            self.session.set_monitor_db(db)

    def show_terms(self):
        box = QMessageBox(self)
        box.setWindowTitle('Voxora  ·  Voice credits and terms')
        box.setText((ROOT/'Stemmer.txt').read_text(encoding='utf-8-sig'))
        box.setTextInteractionFlags(Qt.TextSelectableByMouse|Qt.TextSelectableByKeyboard)
        box.exec()

    def update_help(self,*_):
        whole = self.whole.isChecked()
        hear = self.listen.isChecked()
        self.hp_control.setEnabled(bool(self.headphones.currentData()))
        self.output.setEnabled(whole and self.mode=='idle')
        self.fast_send.setEnabled(whole and self.mode=='idle')
        if self.session:
            self.session.hear = hear
        if whole:
            self.help.setText('Your changed voice is live. Use the default mic in games and calls.' if self.mode=='send'
                              else 'Start switches your Windows microphone. Stop restores it.')
        elif hear:
            self.help.setText('Headphones only. Your Windows microphone stays unchanged.')
        else:
            self.help.setText('Enable System-wide or Hear myself to start.')
        if self.mode=='idle':
            self.action.setText('  Start')
            self.action.setEnabled(bool(self.mic.currentData() and (whole or hear)
                 and (not whole or self.output.currentData()) and (not hear or self.headphones.currentData())))

    def show_hz(self):
        self.base_note.setText(f'·  Base {self.hz:.0f} Hz' if self.hz else '')
        self.personal_btn.setEnabled(self.mode=='idle' and bool(self.inputs or self.personal))
        self.personal_btn.setText('My voice ✓' if self.personal else 'My voice')
        self.test.setEnabled(self.mode=='idle' and bool(self.phones and self.inputs))
        self.demo.setEnabled(self.mode=='idle' and bool(self.phones))
        self.samples.setEnabled(self.has_ai and self.mode=='idle' and bool(self.phones))

    def restore(self):
        v = self.presets[self.index]
        saved=self.personal.get(v.name)
        self.values[v.name]=saved['level'][:] if saved else self.default(v)
        if saved and saved['target']:
            self.targets[v.name]=saved['target']
        else:
            self.targets.pop(v.name,None)
        self.select(self.index)

    def select(self,i):
        self.index = i
        name = self.presets[i].name
        self.pick[self.name_key] = name
        if self.mode=='idle' and self.status.text().endswith(' selected'):
            self.status.setText(display(name)+' selected')
        available = self.presets[i].index not in (2000,2001)
        self.delivery.model().item(2).setEnabled(available)
        if not available and self.delivery.currentData()=='distinct':
            self.delivery.blockSignals(True)
            self.delivery.setCurrentIndex(0)
            self.delivery.blockSignals(False)
        self.profiles.button(i).setChecked(True)
        self.auto.setEnabled(self.ai or name in self.old_defaults)
        auto = self.auto.isEnabled() and self.auto.isChecked()
        self.heading.setText(display(name)+'<span style="color:#ff651d">.</span>')
        detail = self.cards[i].description
        self.subtitle.setText(detail+'  ·  '+('Local AI' if self.ai else 'No AI'))
        self.mix_label.setText('Clarity' if self.ai else 'Effect strength')
        self.rows[3][0].setAccessibleName(self.mix_label.text())
        self.auto.setVisible(self.auto.isEnabled())
        for n,((slider,_),value) in enumerate(zip(self.rows,self.values[name])):
            slider.blockSignals(True)
            if n==0:
                if auto:
                    slider.setRange(145,255)
                    target = int(self.presets[i].target) if self.ai else (196 if i==0 else 215)
                    value = int(self.targets.get(name,target))
                    slider.setToolTip('Target pitch in Hz. Your natural pitch variation is preserved.')
                else:
                    slider.setRange(-24,38 if self.anime else 32)
                    slider.setToolTip('Change pitch in semitones.')
            slider.setValue(value)
            slider.blockSignals(False)
        self.adjust()

    def adjust(self,*_):
        v = self.presets[self.index]
        pitch,timbre,gain,mix = (s.value() for s,_ in self.rows)
        target = 0
        if self.auto.isEnabled() and self.auto.isChecked():
            target = self.targets[v.name] = pitch
            pitch = self.values[v.name][0]
        self.values[v.name] = [pitch,timbre,gain,mix]
        for (_,readout),value,unit in zip(self.rows,(pitch/2,timbre/2,gain),(' st',' st',' dB')):
            amount = (f'{value:+g}' if value else '0')
            readout.setText(amount+unit)
        if target:
            self.rows[0][1].setText(f'{target} Hz')
        self.rows[3][1].setText(f'{mix}%')
        self.settings = Settings(v.index,pitch/2,timbre/2,gain,'' if self.ai else v.effect,mix,target,self.hz or 0,
                                 self.delivery.currentData() if self.ai else 'classic',
                                 tuple(self.personal.get(v.name,{}).get('eq',())))
        if self.session:
            try:
                self.session.configure(self.settings)
            except Exception as exc:
                self.fail(str(exc))

    def save(self):
        if self.personal:
            self.pick['personal']=self.personal
        else:
            self.pick.pop('personal',None)
        self.pick.update(fast_send=self.fast_send.isChecked(),delivery=self.delivery.currentData(),targets=self.targets,updated=sorted(self.new_profiles),auto=self.auto.isChecked(),
                         hz=self.hz,ai=self.ai,anime=self.anime,monitor_db=self.hp_control.value(),whole=self.whole.isChecked(),
                         hear=self.listen.isChecked(),input=(self.mic.currentData() or {}).get('name'),
                         v2_cable=(self.output.currentData() or {}).get('name'),
                         phones=(self.headphones.currentData() or {}).get('name'))
        self.pick.setdefault('levels',{}).update(self.values)
        try:
            tmp = PREFS.with_suffix('.tmp')
            tmp.write_text(json.dumps(self.pick,ensure_ascii=False,indent=2),encoding='utf-8')
            tmp.replace(PREFS)
            return True
        except OSError:
            self.notes.setText('Unable to save settings.')
            return False


    def set_mode(self,mode):
        self.mode = mode
        idle = mode == 'idle'
        if hasattr(self,'timer'):
            if idle:
                self.timer.stop()
            else:
                self.timer.start()
        for w in [self.mic,self.output,self.headphones,self.whole,self.fast_send]:
            w.setEnabled(idle)
        for i in range(4):
            enabled = idle or (mode in ('send','live') and i in (3,self.voice_bank))
            self.banks.button(i).setEnabled(enabled and (self.has_ai or i in (0,3)))
        if self.board is not None:
            self.board.setEnabled(mode in ('idle','send','live'))
            self.board.refresh()
        self.listen.setEnabled(idle or (mode=='send' and bool(self.phones)))
        self.show_hz()
        self.action.setObjectName('primary' if idle else 'stop')
        self.action.setIcon(icon('play' if idle else 'stop','#ffffff'))
        self.action.setIconSize(QSize(19,19))
        self.action.style().unpolish(self.action)
        self.action.style().polish(self.action)
        if idle:
            self.status.setText('Ready')
            self.notes.setText('Microphone off')
            self.update_help()
            self.trace.push(None)
            for m in self.meters:
                m.put(None)
        else:
            self.action.setText('  Stop')
            self.action.setEnabled(True)
            self.status.setText('Starting…')
            self.notes.setText('Preparing the audio engine')
        self.repaint()

    def start(self,mode,source=None,target=None,preview=None,monitor=None):
        self.stop_pads()
        self.set_mode(mode)
        try:
            if mode in ('live','send'):
                self.prepare_board()
            if mode=='send':
                check_sender(target['name'])
            setup = self.settings
            if mode=='demo':
                setup = replace(setup,calibration=speech_pitch(preview) or 0)
            self.session = Session(setup)
            self.session.fast_send = self.fast_send.isChecked()
            if mode in ('live','send'):
                self.session.pad_mix=self.pad_mix
            self.session.hear = self.listen.isChecked()
            if mode in ('live','send') and not setup.effect:
                def prepare(n,total):
                    self.notes.setText(f'Loading voice bank {n} of {total}  ·  Mic off')
                    self.notes.repaint()
                self.session.progress = prepare
            self.session.start(source,target,preview,monitor)
            self.adjust_monitor()
            if mode=='send':
                if error := self.session.health():
                    raise RuntimeError(error)
                self.routing.activate(target['name'])
                if PREFS == ROOT/'valg.json' and self.routing.target:
                    # Diagnostics must never interrupt a working mic.
                    try:
                        from route_watch import RouteWatch
                        self.route_watch = RouteWatch(self.routing.target)
                        self.route_watch.start()
                    except Exception:
                        self.route_watch = None
                self.update_help()
                self.last_check = time.monotonic()
                self.monitor_ok = True
            self.save()
        except Exception as exc:
            self.fail(str(exc))

    def personal_dialog(self):
        if self.mode!='idle' or self.session is not None:
            return
        self.stop_pads()
        from my_voice import MyVoice
        dialog=MyVoice(self)
        try:
            dialog.exec()
        finally:
            dialog.discard()
            dialog.deleteLater()

    def sample_dialog(self):
        if self.has_ai and self.mode=='idle' and self.phones:
            self.stop_pads()
            from samples import Samples
            dialog = Samples(self)
            dialog.exec()
            dialog.deleteLater()

    def example(self):
        if self.mode!='idle' or not self.headphones.currentData():
            return
        from PySide6.QtWidgets import QFileDialog
        from soundboard import _read
        path = ROOT/'tests/norsk2.wav'
        if not path.is_file():
            path,_ = QFileDialog.getOpenFileName(self, 'Preview speech', '', 'Audio (*.wav *.mp3 *.flac)')
            if not path:
                return
        try:
            sample = _read(path)
            if len(sample)<480:
                raise ValueError('Choose a longer clip.')
        except Exception as exc:
            QMessageBox.warning(self, 'Voxora', 'Could not preview the clip. '+str(exc))
            return
        self.start('demo',target=self.headphones.currentData(),preview=sample[:len(sample)//480*480]*.5)

    def calibrate(self):
        if self.mode=='idle' and self.mic.currentData() and self.phones:
            self.calibrated = False
            self.start('test',source=self.mic.currentData())

    def toggle(self):
        if self.mode != 'idle':
            self.stop()
            return
        mic = self.mic.currentData()
        hp = self.headphones.currentData()
        if self.whole.isChecked():
            self.start('send',source=mic,target=self.output.currentData(),monitor=hp)
        elif self.listen.isChecked():
            self.start('live',source=mic,target=hp)

    def stop(self):
        if self.route_watch is not None:
            self.route_watch.stop()
            self.route_watch = None
        self.stop_pads()
        s,self.session = self.session,None
        try:
            if s:
                s.close()
        finally:
            self.set_mode('idle')
            try:
                self.routing.restore()
            except Exception as e:
                self.status.setText('Check your Windows microphone')
                self.notes.setText(str(e))

    def fail(self,text):
        self.stop()
        QMessageBox.warning(self,'Voxora','Check your audio devices and try again.\n\n'+text)

    def report_route(self):
        watch = self.route_watch
        ok = watch.default_ok if watch else None
        if ok is not None:
            self.monitor_ok = ok
        elif self.routing.target and time.monotonic()-self.last_check > 2:
            self.last_check = time.monotonic()
            try:
                self.monitor_ok = capture_defaults()==[self.routing.target]*3
            except Exception:
                pass
        status = watch.discord if watch else 'unknown'
        if status == 'other':
            hint = 'Discord is using another mic. Select Default in Voice & Video.'
        elif status == 'both':
            hint = 'Discord has two mics open. Check Voice & Video.'
        elif status == 'target':
            hint = 'Discord · Virtual mic in use'
            peak = watch.peak
            if peak is not None:
                level = f'{20*math.log10(peak):.0f} dBFS' if peak >= 1e-5 else 'Silent'
                hint += f'  ·  Peak {level}'
        else:
            hint = 'Your changed voice is live. Use the default mic in games and calls.'
        if hint != self.help.text():
            self.help.setText(hint)

    def tick(self):
        session = self.session
        if not session:
            return
        try:
            if error := session.health():
                return self.fail(error)
            self.meters[0].put(session.level)
            self.meters[1].put(session.out_level)
            name = display(self.presets[self.index].name)
            if not self.isMinimized() and self.motion:
                self.trace.push(session.level if self.mode=='test' else session.out_level)
            if self.mode=='test':
                self.status.setText(f'Speak naturally  ·  {max(0,TEST_SECONDS-session.blocks/100):.1f} s')
                self.notes.setText('Say “Hi, I’m testing my new voice today.”')
                if session.complete:
                    data = session.recording.reshape(-1)
                    self.stop()
                    if session.peak < .0001:
                        self.status.setText('No microphone signal')
                        self.notes.setText('Check your mute button or select another microphone.')
                        return
                    hz = speech_pitch(data)
                    if hz:
                        # The short calibration refreshes only the base pitch.
                        self.hz = hz
                        self.calibrated = True
                        from math import log2
                        for v in (*VOICES,*ANIME_VOICES,*PRESETS[:2]):
                            dest = self.targets.get(v.name) or (v.target if v in VOICES or v in ANIME_VOICES else (196 if v.name=='Dame' else 215))
                            stored = self.values.get(v.name,self.pick.get('levels',{}).get(v.name))
                            if stored:
                                stored[0] = min(38 if v in ANIME_VOICES else 32,max(-20,round(24*log2(dest/hz))))
                        self.select(self.index)
                        self.show_hz()
                    self.start('preview',target=self.headphones.currentData(),preview=data)
            elif self.mode in ('preview','demo'):
                self.status.setText(f'Preview  ·  {name}')
                self.notes.setText('Playing in headphones. Microphone off.')
                if session.complete:
                    demo = self.mode=='demo'
                    self.stop()
                    if not demo:
                        self.status.setText('Calibration complete' if self.calibrated else 'Not enough speech to calibrate')
            else:
                if self.mode=='send':
                    self.report_route()
                if self.settings.target:
                    freq = session.pitch_control.hz
                    self.base_note.setText(f'·  Base {freq:.0f} Hz' if freq else '·  Measuring…')
                elif not self.hz:
                    self.base_note.setText('')
                where = 'Windows' if self.mode=='send' else 'Monitor'
                if self.mode=='send' and session.main_out.fallback:
                    where = 'Windows · Stable buffer'
                self.status.setText(f'{where}  ·  {name}')
                ms = f'{session.ms:.1f}'
                drops = session.xruns + session.main_out.drops + session.monitor.drops
                if self.mode=='send' and not self.monitor_ok:
                    self.notes.setText('Windows microphone changed. Stop and restart.')
                elif session.quiet>260:
                    self.notes.setText('No speech detected. Check the mic and mute switch.')
                else:
                    tx = session.main_out.drops + session.main_out.flags
                    hp = session.monitor.drops + session.monitor.flags
                    if self.mode=='send':
                        info = f'In {session.input_flags}  ·  Send {tx}  ·  Monitor {hp}'
                        missed = session.main_out.missing_blocks
                        if missed:
                            info += f'  ·  Send gaps ~{missed*10} ms'
                    else:
                        info = f'In {session.input_flags}  ·  Monitor {tx+hp}'
                    if drops:
                        self.notes.setText(f'Dropouts  ·  {info}')
                    else:
                        buffered=round(max(0.,len(session.main_out.frames)-session.main_out.offset/480)*10)
                        self.notes.setText(f'{ms} ms processing  ·  ~{buffered} ms queued')
        except Exception as exc:
            self.fail(str(exc))

    def closeEvent(self,event):
        self.timer.stop()
        self.stop()
        self.save()
        event.accept()


def main():
    os.chdir(ROOT)
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, 'Local\\FjordVoiceDesktop')
    if handle and kernel32.GetLastError()==183:
        user32.FindWindowW.restype = ctypes.c_void_p
        other = user32.FindWindowW(None, 'Voxora')
        if other:
            user32.ShowWindow(ctypes.c_void_p(other),9)
            user32.SetForegroundWindow(ctypes.c_void_p(other))
        elif user32.FindWindowW(None, 'FjordVoice'):
            user32.MessageBoxW(None,
                'FjordVoice is still running. When you finish your session, close '
                'FjordVoice and open Voxora again. Your current audio is unchanged.',
                'Voxora · Update ready', 0x40)
        return
    if os.environ.get('VOXORA_HOST') != '1':
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Voxora.Desktop.1')
    app = QApplication(sys.argv)
    app.setApplicationName('Voxora')
    app.setWindowIcon(QIcon(str(ROOT/'assets/Voxora.ico')))
    app.setApplicationVersion(VERSION)
    app.setStyle('Fusion')
    app.setStyleSheet(THEME)
    try:
        window = Window()
        window.show()
        if '--samples' in sys.argv:
            QTimer.singleShot(150,window.sample_dialog)
        if window.routing.file.exists():
            window.stop()
        app.aboutToQuit.connect(window.stop)
        app.exec()
    except Exception as exc:
        QMessageBox.critical(None,'Voxora','Voxora could not start.\n\n'+str(exc))
        raise

if __name__=='__main__':
    main()

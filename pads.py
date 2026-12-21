"""One-shot playback. The audio callback reads only prepared 48 kHz mono samples."""
from threading import Lock
import numpy as np
import sounddevice as sd
from engine import BLOCK, RATE, audio_options,virtual_output
from PySide6.QtCore import QTimer


class PadMix:
    def __init__(self):
        self.lock=Lock()
        self.index=None
        self.gain=.5
        self.cursor=0
        self.track=None

    def trigger(self,i,samples,gain):
        a=np.array(samples,dtype='f',order='C',copy=True)
        if a.ndim!=1 or len(a)<2 or len(a)>RATE*20 or not np.isfinite(a).all():
            raise ValueError('Select a valid clip up to 20 seconds long.')
        np.clip(a,-.94,.94,out=a)
        fade=np.linspace(0.,1.,min(len(a)//2,240),dtype='f')
        a[:len(fade)]*=fade
        a[-len(fade):]*=fade[::-1]
        with self.lock:
            self.cursor=0
            self.track=a
            self.gain=float(np.clip(gain,0.,1.))
            self.index=i

    def stop(self):
        with self.lock:
            self.index=self.track=None
            self.cursor=0

    def read(self,frames=BLOCK):
        with self.lock:
            if self.track is None:return None
            part=self.track[self.cursor:self.cursor+frames]
            self.cursor+=frames
            if self.cursor>=len(self.track):
                self.track=self.index=None
            level=self.gain
        out=part*level
        if len(out)<frames: out=np.pad(out,(0,frames-len(out)))
        return out

    def preview(self,output,frames,timing,status):
        output.fill(0)
        audio=self.read(frames)
        if audio is None:raise sd.CallbackStop
        output[:]=audio[:,None]


class PadControls:
    def init_pads(self):
        self.board=None
        self.board_visible=False
        self.voice_bank=0
        self.pad_mix=PadMix()
        self.pad_output=None
        self.pad_timer=QTimer(self)
        self.pad_timer.setInterval(55)
        self.pad_timer.timeout.connect(self.pad_tick)

    def key_press(self,i):
        if self.board_visible:
            if i<8 and self.mode in ('idle','live','send'):
                self.board.trigger(i)
        elif self.cards[i].isVisible():
            self.cards[i].click()

    def prepare_board(self):
        if self.board is None:
            from soundboard import Board
            self.board=Board(self)
            self.board.hide()
            self.body.insertWidget(3,self.board,2)

    def show_board(self,enabled):
        if enabled:
            self.prepare_board()
        if enabled:self.profile_area.hide()
        if self.board is not None:
            self.board.setVisible(enabled)
            self.board.refresh()
            self.board.setEnabled(self.mode in ('idle','live','send'))
        if not enabled:self.profile_area.show()
        self.board_visible=enabled
        if enabled:
            self.tabs.activate(3)
            self.banks.button(3).setChecked(True)

    def play_pad(self,index,audio):
        if self.mode not in ('idle','send','live'):return
        try:
            if self.mode=='idle':
                self.stop_pads()
                hp=self.headphones.currentData()
                if not hp or virtual_output(hp):
                    raise ValueError('Choose headphones to preview a sound.')
            elif self.session is None:return
            self.pad_mix.trigger(index,audio,self.board.gain())
            if self.mode=='idle':
                self.pad_output=sd.OutputStream(**audio_options(hp,'output'),callback=self.pad_mix.preview)
                self.pad_output.start()
                self.status.setText('Soundboard  ·  Headphones')
                self.notes.setText('Microphone off')
            self.board.set_playing(index)
            self.pad_timer.start()
        except Exception as exc:
            self.stop_pads()
            self.notes.setText(str(exc))

    def set_pad_gain(self):
        if self.board is not None:
            self.pad_mix.gain=float(np.clip(self.board.gain(),0.,1.))

    def pad_tick(self):
        # Allow PortAudio to drain the final buffer before closing the stream.
        if self.pad_output is not None:
            if not self.pad_output.active:self.stop_pads()
        elif self.pad_mix.index is None:
            self.stop_pads()

    def stop_pads(self,*_):
        self.pad_timer.stop()
        stream,self.pad_output=self.pad_output,None
        self.pad_mix.stop()
        if stream is not None:
            try:
                stream.abort(ignore_errors=True)
            finally:
                stream.close(ignore_errors=True)
            if self.mode=='idle':
                self.status.setText('Ready')
                self.notes.setText('Microphone off')
        if self.board is not None:self.board.set_playing(None)

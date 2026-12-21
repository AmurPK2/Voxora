"""Low-latency AI mic conditioning. The only audio sent to output is VST output."""
from math import sqrt
from collections import deque
import numpy as np
from scipy.signal import butter, sosfilt
from effects import bell


def rms(x):
    return sqrt(max(0.,float(x@x))/len(x))


class SpeechChannel:
    def __init__(self):
        self.hpf = butter(2,68,fs=48000,btype='highpass',output='sos').astype('float32')
        self.hpm = np.zeros((len(self.hpf),2),'float32')
        # Energy above 3 kHz was low in this model. Restore definition gently,
        # while keeping an eye on unusually strong sibilants.
        self.eq = np.array([bell(360,-1.85,.80),bell(2250,1.5,.82),
                            bell(4250,3.6,1.0),bell(6800,1.6,1.1)],'float32')
        self.em = np.zeros((len(self.eq),2),'float32')
        # Reduce the hard, narrow upper-mid peak. Keep the sibilant band
        # independent so reintroducing air does not sharpen every vowel.
        self.soft = np.array([bell(320,-.7,.8),bell(1100,-.9,1.15),
                              bell(2200,.7,.85),bell(3850,-1.8,1.3),
                              bell(7500,2.1,.9)],'float32')
        self.sm = np.zeros((len(self.soft),2),'float32')
        self.levels = deque([0.]*3,maxlen=4)
        self.shape = 1.
        self.slow_in = .028
        self.slow_out = .036
        # Shape the input to the phoneme extractor before conversion.
        self.presence=np.array([bell(180,-4.,.75),bell(2350,4.,.72)],'float32')
        self.pm=np.zeros((len(self.presence),2),'float32')
        # A conservative initial floor avoids opening on steady quiet hiss.
        self.noise = .0004
        self.gain = 2.
        self.duck = 1.
        self.hold = 0
        self.ramp = np.linspace(0,1,480,dtype='float32')

    def prepare(self,x,delivery='classic'):
        x,self.hpm = sosfilt(self.hpf,x,zi=self.hpm)
        level = rms(x)
        if level < self.noise:
            self.noise += .06*(level-self.noise)
        elif level < max(.00065,1.8*self.noise):
            self.noise += .012*(level-self.noise)
        self.noise = float(np.clip(self.noise,.000055,.0018))
        # Preserve lower-energy syllables after strong vowels. Avoid teaching
        # the noise estimator to follow weak speech during the release.
        good = level > max(.00018,1.85*self.noise)
        if good or (self.hold and level > max(.00012,1.38*self.noise)):
            self.hold=23
        else:
            self.hold=max(0,self.hold-1)
        # Bound mic lift, hold over pauses, avoid amplifying breaths on release.
        gain = self.gain
        if good:
            desired = min(10.,max(.5,.044/max(level,.001)))
            gain += (desired-gain)*(.25 if desired<gain else .045)
        if delivery!='classic':
            x,self.pm=sosfilt(self.presence,x,zi=self.pm)
        drive = x*(self.gain+(gain-self.gain)*self.ramp)
        self.levels.append(level)
        self.gain = gain
        return np.clip(drive,-.98,.98),self.hold

    def finish(self,y,strength,delivery='classic'):
        if delivery != 'classic':
            # Compare scalar levels at the VST's measured 30 ms delay.
            # The mic waveform never enters the output mix.
            original = self.levels[0]
            level = rms(y)
            if original>.002 and level>.002:
                self.slow_in += .022*(original-self.slow_in)
                self.slow_out += .022*(level-self.slow_out)
            ratio = (original+.002)*self.slow_out/((level+.002)*self.slow_in)
            weight = .49 if delivery=='expressive' else .32
            target = min(1.55,max(.67,ratio**weight)) if level>.0009 else 1.
            dest = self.shape + .51*(target-self.shape)
            color,self.sm = sosfilt(self.soft,y,zi=self.sm)
            filtered = y+(color-y)*strength
            result = filtered*(1.+strength*((self.shape-1.)+(dest-self.shape)*self.ramp))
            self.shape = dest
            return result
        eq,self.em=sosfilt(self.eq,y,zi=self.em)
        highs = rms(np.diff(y))
        amount = min(1.,.017/max(highs,.0001))
        damp = self.duck+(amount-self.duck)*(.6 if amount<self.duck else .07)
        shaped = y+(eq-y)*(self.duck+(damp-self.duck)*self.ramp)*strength
        self.duck=damp
        return shaped

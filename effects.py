"""Local real-time effects. No voice model or VST required."""
from dataclasses import dataclass
from collections import deque
import numpy as np
from scipy.signal import butter, sosfilt


@dataclass(frozen=True)
class Preset:
    name: str
    description: str
    shift: float
    timbre: float
    effect: str
    index: int = -1


PRESETS = (
    Preset('Dame', 'Natural', 9.5, 3.5, 'warm'),
    Preset('Lys dame', 'Light', 11, 4, 'bright'),
    Preset('Dyp', 'Dark', -4, -2, 'bass'),
    Preset('Monster', 'Double bass', -9, -5, 'monster'),
    Preset('Robot', 'Metallic', -1, 0, 'robot'),
    Preset('Radio', 'Walkie-talkie', 0, 0, 'radio'),
    Preset('Ekko', 'Reverb', 1, 0, 'echo'),
    Preset('Ekorn', 'Helium', 11, 8, 'helium'),
    Preset('Donald Trump', 'Parody', -2, -1, 'trump'))


def bell(freq,db,q):
    ang = 2*np.pi*freq/48000
    gain = 10**(db/40.)
    a,c = np.sin(ang)/(2*q), -2*np.cos(ang)
    return np.array([1+a*gain,c,1-a*gain,1+a/gain,c,1-a/gain])/(1+a/gain)


class ToneBalance:
    """Small, measured input corrections, independent of the pitch estimator."""
    def __init__(self):
        self.key = ()
        self.sos = self.memory = None

    def apply(self, x, settings):
        # Older settings and uncalibrated voices follow the original path.
        eq = getattr(settings, 'eq', ())
        if eq != self.key:
            self.key = eq
            self.sos = self.memory = None
            if eq and any(eq):
                if len(eq)!=3 or not all(-3 <= v <= 3 for v in eq):
                    raise ValueError('Invalid personal EQ settings.')
                self.sos = np.stack([bell(f,db,q) for f,db,q in
                    zip((330,2900,7400),eq,(.8,.85,1.15))]).astype(np.float32)
                self.memory = np.zeros((3,2),np.float32)
        if self.sos is None:
            return x
        y,self.memory = sosfilt(self.sos,x,zi=self.memory)
        return y


class Effects:
    def __init__(self, settings):
        from dsp import Shifter
        self.shift = Shifter()
        self.balance = ToneBalance()
        self.level = self.phase = 0.
        self.offset = np.arange(480,dtype=np.float32)/48000
        self.last = ''
        self.band = butter(3,[380,3400],btype='bandpass',fs=48000,output='sos').astype(np.float32)
        self.tone = butter(2,2300,fs=48000,output='sos').astype(np.float32)
        self.shelf = butter(2,350,fs=48000,output='sos').astype(np.float32)
        self.pre = butter(2,65,btype='highpass',fs=48000,output='sos').astype(np.float32)
        self.hpf = np.zeros((len(self.pre),2),np.float32)
        self.band_mem = np.zeros((len(self.band),2),np.float32)
        self.tone_mem = np.zeros((len(self.tone),2),np.float32)
        self.bass_mem = np.zeros((len(self.shelf),2),np.float32)
        # Mild low-mid cut / presence boost without transposing extra hiss.
        self.shaping = np.stack([bell(340,-3.3,.74),bell(2840,2.2,.8),
                                 bell(7800,-2.4,1.2)]).astype(np.float32)
        self.eq_mem = np.zeros((len(self.shaping),2),np.float32)
        self.echo = deque(maxlen=23)
        self.peak = .09
        # A stylized rally voice. No model, speech sample or synthesized words.
        self.rally = np.stack([bell(245,2.2,.90),bell(510,-2.4,1.1),
                               bell(1050,4.7,1.8),bell(2150,2.3,1.05),
                               bell(5900,-3.2,.78)]).astype(np.float32)
        self.rally_mem = np.zeros((len(self.rally),2),np.float32)
        self.stress = 0.

    def render(self, x, settings):
        effect = settings.effect
        self.level = float(np.max(np.abs(x)))
        # Do not let a single loud plosive suppress the next few seconds.
        self.peak = max(self.level,self.peak*.92)
        x,self.hpf = sosfilt(self.pre,self.balance.apply(x,settings),zi=self.hpf)
        x *= min(4.,max(1.,.10/max(self.peak,.001)))
        pitch = settings.pitch
        if effect=='trump':
            # Lift stressed syllables slightly and let softer endings fall.
            target = min(1.,float(np.sqrt(np.mean(x*x)))*14)
            self.stress += (.22 if target>self.stress else .085)*(target-self.stress)
            pitch += (self.stress-.44)*1.65*settings.amount/100
        y = self.shift.process(np.ascontiguousarray(x),pitch,settings.timbre)
        if effect != self.last:
            self.echo.clear()
            self.tone_mem.fill(0)
            self.band_mem.fill(0)
            self.bass_mem.fill(0)
            self.eq_mem.fill(0)
            self.rally_mem.fill(0)
            if effect!='trump': self.stress=0.
            self.last = effect
        mix = settings.amount/100
        if effect in ('warm','bright'):
            shaped,self.eq_mem = sosfilt(self.shaping,y,zi=self.eq_mem)
            y = y + (shaped-y)*mix*(1.15 if effect=='bright' else .95)
        if effect == 'trump':
            rally,self.rally_mem=sosfilt(self.rally,y,zi=self.rally_mem)
            # Soft asymmetry for a raspy edge while preserving consonants.
            drive=4.2*rally
            offset=np.float32(.11)
            shaped=.245*(np.tanh(drive+offset)-np.tanh(offset))
            y=y+(shaped-y)*mix
        if effect == 'helium':
            low,self.tone_mem = sosfilt(self.tone,y,zi=self.tone_mem)
            y = y+(y-low)*.7*mix
        if effect in ('bass','monster'):
            bass,self.bass_mem = sosfilt(self.shelf,y,zi=self.bass_mem)
            y = y + .63*mix*bass
        if effect in ('robot','monster'):
            freq = 75 if effect=='robot' else 30
            carrier = np.sin(2*np.pi*(self.phase + self.offset*freq))
            self.phase = (self.phase + freq*.01)%1.
            warped = np.tanh(5*y)*.32*carrier
            ratio = mix*(.88 if effect=='robot' else .48)
            y = y*(1-ratio)+warped*ratio
        if effect=='radio':
            radio,self.band_mem = sosfilt(self.band,y,zi=self.band_mem)
            y = y*(1-mix)+np.tanh(12*radio)*.20*mix
        if effect in ('echo','monster'):
            delay = 23 if effect=='echo' else 6
            repeat = .65 if effect=='echo' else .4
            if len(self.echo)>=delay:
                y = y + repeat*mix*self.echo.popleft()
            self.echo.append(y.copy())
        if y.shape != (480,) or not np.isfinite(y).all():
            raise ValueError('The filter returned invalid audio.')
        return .95*np.tanh(y * (10**(settings.gain/20))/.95)

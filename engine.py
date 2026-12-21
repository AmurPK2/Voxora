"""FjordVoice. One local Beatrice processor and explicit WASAPI routes."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from math import log2
from struct import pack
from threading import Lock
import time

import numpy as np
import sounddevice as sd

ROOT = Path(__file__).resolve().parent
VST = ROOT / 'plugins/beatrice_2.0.0-rc.3/beatrice_2.0.0-rc.3.vst3/Contents/x86_64-win/beatrice_2.0.0-rc.3.vst3'
MODEL = ROOT / 'model/beatrice/beatrice_paraphernalia_data_00020000.toml'
RATE = 48000
BLOCK = 480
TEST_SECONDS = 5


@dataclass(frozen=True)
class Voice:
    name: str
    index: int
    target: float
    timbre: float

    def pitch(self, hz: float):
        return max(-12, min(19 if self.index in ANIME_MODELS else 16, round(24 * log2(self.target / hz)) / 2))


VOICES = (Voice('Lina', 3, 196, 0), Voice('Maëlle', 4, 179, 0),
          Voice('Skye', 10, 202, .5), Voice('Zoé', 14, 193, 0))

# IDs above 255 are local profile identifiers, not VST speaker indices.
# Each English model has exactly one trained target.
ENGLISH = {323:'p323',238:'p238',1500:'vctk150',1231:'p231'}
MORE_VOICES = (Voice('Ida',323,213,.5), Voice('Mira',238,202,1.0),
               Voice('Ella',1500,210,1.5), Voice('Nora',1231,195,.5))
ALL_VOICES = VOICES + MORE_VOICES

ANIME_MODELS = {2000:('kurage',0),2001:('shigure',0),
                **{2100+i:('gokrack',i) for i in (0,1,4,7,10,11)}}
ANIME_VOICES = (
    Voice('Hitsugi',2110,204,0), Voice('Kurage',2000,226,0),
    Voice('Ohoshi',2107,232,0), Voice('Tsukuyomi',2101,238,0),
    Voice('Yomi',2100,217,0), Voice('Mahiro',2104,209,0),
    Voice('Shigure',2001,198,0), Voice('Yui',2111,192,0),
)
ANIME_LABELS = ('VTuber','E-girl','Bright anime','Sweet anime','Soft','Light','Warm','Deeper')
ANIME_CLARITY = (60,55,65,55,65,60,65,55)


def bank_for(index):
    return ANIME_MODELS[index][0] if index in ANIME_MODELS else ENGLISH.get(index)


def speaker(index):
    if index in ANIME_MODELS:
        return ANIME_MODELS[index][1]
    return 0 if index in ENGLISH else index


def model_path(bank):
    if not bank:
        return MODEL
    folder = ROOT/'model'/bank
    paths = list(folder.glob('*.toml'))
    if len(paths)!=1:
        raise RuntimeError('Missing voice file for ' + bank)
    return paths[0]


def validate_model(model,bank):
    if bank in ('shigure','kurage'):
        sizes = {'phone_extractor.bin':10847360, 'formant_shift_embeddings.bin':4608,
                 'pitch_estimator.bin':3434112, 'speaker_embeddings.bin':512,
                 'waveform_generator.bin':9528320}
    else:
        embeddings = {None:3452928,'gokrack':2763264}.get(bank,234496)
        sizes = {'phone_extractor.bin':7244608, 'embedding_setter.bin':264192,
                 'pitch_estimator.bin':3499136, 'speaker_embeddings.bin':embeddings,
                 'waveform_generator.bin':7921664}
    for file,size in sizes.items():
        path = model.parent/file
        if not path.is_file() or path.stat().st_size != size:
            raise RuntimeError('The voice model is incomplete. Check ' + str(path))



@dataclass(frozen=True)
class Settings:
    voice: int
    pitch: float
    timbre: float
    gain: float
    effect: str = ""
    amount: int = 80
    target: int = 0
    calibration: float = 0.
    delivery: str = 'natural'
    eq: tuple[float, ...] = ()


def endpoints():
    api = next(i for i, info in enumerate(sd.query_hostapis()) if info['name'] == 'Windows WASAPI')
    devices = [d for d in sd.query_devices() if d['hostapi'] == api]
    return ([d for d in devices if d['max_input_channels']],
            [d for d in devices if d['max_output_channels']])


def virtual_output(device):
    return any(tag in device.get('name','') for tag in
               ('Sonar - Microphone', 'HitPaw Virtual Audio', 'CABLE Input ('))


def audio_options(d, kind):
    # Keep both sides of each virtual cable at their native rate. Windows
    # manages the separate headphone renderer, which takes 48 kHz frames.
    cable = kind=='output' and virtual_output(d)
    sr = int(d['default_samplerate']) if kind=='input' or cable else RATE
    return dict(device=d['index'], samplerate=sr, blocksize=sr//100, dtype='float32',
                channels=min(2, d['max_' + kind + '_channels']), latency=.030 if cable else .020,
                extra_settings=sd.WasapiSettings(auto_convert=True))


def mono(data):
    if data.shape[1] == 1:
        return data[:, 0].copy()
    # Some USB mics present mono as left-only or opposed stereo channels.
    l,r = data[:,0], data[:,1]
    ll,rr = float(l@l),float(r@r)
    if rr < .10*ll or float(l@r) < -.25*(ll+rr):
        return l.copy()
    if ll < .10*rr:
        return r.copy()
    return (l+r)*.5


def _fundamental(row, cutoff=.55, min_lag=18):
    local = np.flatnonzero((row[1:-1] > row[:-2]) & (row[1:-1] >= row[2:])) + 1
    local = local[(local>=min_lag)&(local<=92)]
    if not len(local):
        return None
    top = row[local].max()
    if top < cutoff:
        return None
    k = int(local[row[local]>=.90*top][0])
    # A strong second harmonic can make a half-period look convincing.
    # Only go down an octave if the full period is substantially better.
    longer = local[np.abs(local-2*k)<=2]
    if len(longer) and row[longer[0]] > row[k]+.035:
        k = int(longer[0])
    a,b,c = row[k-1:k+2]
    lag = k + .5*(a-c)/(a-2*b+c)
    return 6000 / lag


class AutoPitch:
    """Measure the speaker once per stream and preserve their intonation."""
    def __init__(self, calibrated=0):
        self.hz = float(calibrated or 0)
        self.fixed = bool(calibrated)
        self.history = np.zeros(300,np.float64)
        self.voiced = []
        self.count = 0
        self.shift = None
        self.last_target = 0
        self.recent_time = self.last_voice = 0
        self.notes = deque(maxlen=48)
        self.tracking = None
        self.attack = 0
        self.basis = []
        self.correction = 0.

    def observe(self,x):
        self.history[:-60] = self.history[60:]
        self.history[-60:] = x.reshape(60,8).mean(axis=1)
        self.count += 1
        if self.count<5 or self.count%3:
            return
        w = self.history - self.history.mean()
        if w@w < .00022:
            return
        p = np.empty(301)
        p[0] = 0
        np.cumsum(w*w,out=p[1:])
        cross = np.correlate(w,w,'full')[299:397]
        corr = (2*cross)/(p[-1]-p[:98]+p[-1:-99:-1]+1e-12)
        f = _fundamental(corr,.65)
        if f is None or not 66<=f<=320:
            return
        self.voiced.append(f)
        n = len(self.voiced)
        if n in (14,25,40,60,80):
            med = float(np.median(self.voiced))
            consistent = [v for v in self.voiced if med*.72<v<med*1.4]
            if len(consistent)>=.60*n:
                self.hz = float(np.median(consistent))
        if n>=80:
            self.fixed = bool(self.hz)
            self.history.fill(0)
            self.voiced.clear()

    def adapt(self,x):
        """Detect sustained changes in register. Never snap individual notes to a pitch."""
        self.history[:-60] = self.history[60:]
        self.history[-60:] = x.reshape(60,8).mean(axis=1)
        self.recent_time += 1
        if self.recent_time<4 or self.recent_time%2:
            return
        w = self.history-self.history.mean()
        if w@w < .00024:
            return
        p = np.empty(301)
        p[0] = 0.
        np.cumsum(w*w,out=p[1:])
        cross = np.correlate(w,w,'full')[299:397]
        corr = (2*cross)/(p[-1]-p[:98]+p[-1:-99:-1]+1e-12)
        f = _fundamental(corr,.69,13)
        if f is None or not 66<=f<=450:
            return
        new = self.recent_time-self.last_voice>45
        if new:
            self.notes.clear()
            self.attack=0
        self.last_voice=self.recent_time
        self.notes.append(f)
        n=len(self.notes)
        if n<2 or (n<5 and max(self.notes)/min(self.notes)>1.28):
            return
        if n>12 and self.recent_time%6:
            return
        seq=sorted(self.notes)
        med=(seq[(n-1)//2]+seq[n//2])*.5
        if not self.hz:
            # Get the first plausible vowel quickly. Refine this estimate
            # over several syllables instead of chasing every inflection.
            self.hz=med
            self.shift=None
        if not self.fixed and len(self.basis)<75:
            self.basis.append(f)
            if len(self.basis) in (5,10,17,26,40,60,75):
                self.hz=float(np.median(self.basis))
        if n<4:
            return
        error=12*log2(med/self.hz)
        # Give the speaker room to inflect without correcting their
        # performance. Outside that region gently bring the center back.
        self.correction=.9*(max(0.,error-2.4)+min(0.,error+1.8))
        if not self.attack:
            self.attack=self.recent_time

    def apply(self,x,s):
        if not s.target:
            self.shift = None
            self.last_target = 0
            return s
        adaptive = ((not s.effect and s.delivery != 'classic') or
                    (s.effect in ('warm','bright') and bool(s.eq)))
        if self.tracking is not None and self.tracking != adaptive:
            self.__init__(s.calibration)
        self.tracking=adaptive
        if adaptive:
            self.adapt(x)
        elif not self.fixed:
            self.observe(x)
        desired=12*log2(s.target/(self.hz or (130. if adaptive else 115.)))
        if adaptive:
            desired-=self.correction
        desired=min(19. if s.voice in ANIME_MODELS else 16.,max(-10.,desired))
        if self.shift is None or self.last_target!=s.target:
            self.shift=desired
        else:
            step=.09
            if adaptive:
                delta=abs(desired-self.shift)
                attacking=self.attack and self.recent_time-self.attack<14
                step=min(.65,.18*delta+.06) if attacking else (.09 if delta>4 else .042)
            self.shift+=max(-step,min(step,desired-self.shift))
        self.last_target=s.target
        return replace(s,pitch=round(self.shift*8)/8)


def speech_pitch(samples):
    """Robust median of periodic 50 ms frames. Discard silence and unvoiced frames."""
    # Downsample for a 6 kHz autocorrelation. Short box filter before decimation.
    peak = float(np.max(np.abs(samples), initial=0))
    if peak < .00025:
        return None
    samples = samples * min(16.,.5/peak)
    x = samples[:len(samples)//8*8].reshape(-1, 8).mean(axis=1, dtype=np.float64)
    if len(x) < 300:
        return None
    w = np.lib.stride_tricks.sliding_window_view(x, 300)[::60].copy()
    w -= w.mean(axis=1, keepdims=True)
    energy = np.mean(w*w, axis=1)
    w = w[energy > max(2e-6, np.percentile(energy, 90) * .025)]
    if len(w) < 25:
        return None
    fft = np.fft.rfft(w, 1024)
    corr = np.fft.irfft(np.abs(fft)**2, 1024)[:, :98]
    power = np.pad(np.cumsum(w*w, axis=1), ((0, 0), (1, 0)))
    corr *= 2 / (power[:, -1:] - power[:, :98] + power[:, -1:-99:-1] + 1e-12)
    peaks = []
    for row in corr:
        if f := _fundamental(row):
            peaks.append(f)
    if len(peaks) < 23:
        return None
    hz = float(np.median(peaks))
    return round(hz, 1) if 66 <= hz <= 325 else None


class Converter:
    """VST3 host. A new instance per session keeps previous audio out of new routes."""
    def __init__(self, settings):
        self.bank = bank_for(settings.voice)
        model = model_path(self.bank)
        validate_model(model,self.bank)
        from quality import SpeechChannel
        from effects import ToneBalance
        self.balance = ToneBalance()
        self.channel = SpeechChannel()
        import pedalboard
        plugin = self.fx = pedalboard.load_plugin(str(VST), parameter_values=None)
        base = plugin.preset_data
        if base[:4] != b'VST3' or base[8:40] != b'B0EABF53EAA94CC08F52C9959D91057B':
            raise RuntimeError('This version of the Beatrice plugin is incompatible.')
        # Steinberg .vstpreset component chunk. Beatrice stores its UTF-8 TOML
        # path in parameter 1. Use host automation for all subsequent changes.
        path = str(model.resolve(strict=True)).encode()
        fields = pack('<hii', 1, 2, len(path)) + path
        fields += pack('<hii', 2, 0, speaker(settings.voice))
        fields += pack('<hid', 3, 1, settings.timbre) + pack('<hid', 4, 1, settings.pitch)
        component = pack('<i', len(fields)) + fields
        object.__setattr__(plugin, 'preset_data', (base[:40] + pack('<q', 48+len(component)) + component
                              + pack('<4si4sqq', b'List', 1, b'Comp', 48, len(component))))
        if path not in plugin.preset_data:
            raise RuntimeError('Could not load the voice model.')
        self.params = {p.name:p for p in plugin._parameters
                       if p.name in ('Voice', 'Formant Shift', 'Pitch Shift', 'VQ Neighbor Count', 'Intonation Intensity')}
        self.applied = None
        self.level = self.hold = self.gate = 0
        self.peak = .025
        self.ramp = np.linspace(0, 1, BLOCK, dtype=np.float32)
        self.update(settings)
        self.silence = np.full(BLOCK, 1e-10, dtype=np.float32)
        for _ in range(8):
            self.run(self.silence)

    def update(self, s):
        if bank_for(s.voice) != self.bank:
            raise RuntimeError('The selected voice requires a different model.')
        prev = self.applied
        if not prev or prev.voice != s.voice:
            self.params['Voice'].raw_value = speaker(s.voice) / 256
        if (not prev or prev.timbre != s.timbre or prev.voice != s.voice or
                prev.delivery != s.delivery or prev.calibration != s.calibration):
            tone = s.timbre
            if s.delivery == 'revoice':
                # Move resonances separately from pitch. Stay on one vowel
                # setting across a phrase so inflections do not warp formants.
                base = s.calibration or 125.
                tone += min(1.5, max(-1., round(2.5*log2(185./base))*.5))
            self.params['Formant Shift'].raw_value = min(1.,max(0.,.5 + tone/4))
        inflection = {'expressive':.10, 'revoice':.06}.get(s.delivery,0.)
        if not prev or prev.voice != s.voice or prev.delivery != s.delivery:
            # The English single-speaker banks lose consonants at nonzero
            # neighbor counts. Keep legacy values only for Classic.
            neighbors = {323:3,238:2,1500:1}.get(s.voice,0) if s.delivery == 'classic' else 0
            if s.delivery=='distinct' and self.bank not in ('kurage','shigure'):
                neighbors = 8
            self.params['VQ Neighbor Count'].raw_value = neighbors / 8
            self.params['Intonation Intensity'].raw_value = .50 + inflection/4
        if prev != s:
            shift = s.pitch
            if inflection:
                # Center intonation around the user's register.
                center = s.target * 2**(-s.pitch/12) if s.target else (s.calibration or 115.)
                shift -= (12*inflection)*log2(center/80.06)
            self.params['Pitch Shift'].raw_value = min(1., max(0.,.5 + shift/48))
        self.boost = float(10 ** (s.gain/20))
        self.applied = s

    def run(self, x):
        y = self.fx.process(x, RATE, buffer_size=BLOCK, reset=False).reshape(-1)
        if y.size != BLOCK or not np.isfinite(y).all():
            raise RuntimeError('The voice model returned invalid audio.')
        return y

    def render(self, x, settings):
        if settings != self.applied:
            self.update(settings)
        # Short hang time keeps weak endings intact. Feed near-silence through the
        # plugin continuously, even when the microphone has a hardware mute.
        self.level = float(np.max(np.abs(x)))
        x = self.balance.apply(x,settings)
        if settings.amount:
            drive,self.hold = self.channel.prepare(x,settings.delivery)
            dest = 1. if self.hold else max(0.,self.gate-.1)
            y = self.run(drive if self.hold else self.silence)
            y = self.channel.finish(y,settings.amount*.01,settings.delivery)
            y = y*(self.gate+(dest-self.gate)*self.ramp)*self.boost
            self.gate = dest
            return .97*np.tanh(y/.97)
        # Bounded gain before the model for quiet USB microphones. Fast
        # attenuation on loud input, slow recovery to avoid pumping.
        self.peak = max(self.level, self.peak*.985)
        preamp = min(8.,max(1.,.14/max(self.peak,.001)))
        if self.level > .00065:
            self.hold = 20
        else:
            self.hold = max(0, self.hold-1)
        dest = 1.0 if self.hold else max(0., self.gate-.12)
        y = self.run(x * preamp if self.level > 1e-7 else self.silence)
        y = y * (self.gate + (dest-self.gate)*self.ramp) * self.boost
        self.gate = dest
        return .97*np.tanh(y/.97)


class OutputQueue:
    """One bounded queue per clock. Convert rate only at the device boundary."""
    def __init__(self):
        self.frames = deque(maxlen=14)
        self.playing = False
        self.offset = 0.
        self.prefill = 4
        self.sender = False
        self.fallback = False
        self.average = float(self.prefill)
        self.missing_blocks = 0
        self.started = False
        self.extended = np.arange(BLOCK*3+1)
        self.underflows = self.overflows = self.flags = 0
        self.tail = 0.
        self.ramp = np.linspace(0,1,BLOCK,dtype='float32')
        self.gain = 1.
        self.dest = 1.
        self.prepare(BLOCK)

    @property
    def drops(self):
        return self.underflows + self.overflows

    def set_send(self, fast=False):
        # Stable protects against 50 ms stalls. Fast starts with the same
        # reserve as headphones, then changes target only on a real refill.
        self.sender = True
        self.prefill = 4 if fast else 7
        self.average = float(self.prefill)

    def prepare(self,n):
        self.native = np.arange(BLOCK+1)
        self.grid = np.arange(1,n+1)*BLOCK/n

    def push(self, block):
        if len(self.frames) == self.frames.maxlen:
            self.overflows += 1
        self.frames.append(block)

    def _pull(self,n):
        # The mic, cable and headphones can have slightly different
        # clocks. Only correct sustained queue drift, never short jitter.
        depth=len(self.frames)-self.offset/BLOCK
        if self.sender:
            # Begin compensating as soon as sustained clock skew eats into
            # the virtual mic reserve. Leave room above it for catch-up.
            self.average += .008*(depth-self.average)
            error=max(0.,self.average-(self.prefill+.81))+min(0.,self.average-(self.prefill-.01))
            step=max(-.0012,min(.0012,error*.002))
        else:
            self.average += .004*(depth-self.average)
            error=max(0.,self.average-4.56)+min(0.,self.average-3.44)
            step=max(-.0012,min(.0012,error*.0014))
        if not step and self.offset==0.:
            y=self.frames.popleft()
            if n!=BLOCK:
                if len(self.grid)!=n:
                    self.prepare(n)
                z=np.interp(self.grid,self.native,np.concatenate(([self.tail],y)))
                self.tail=float(y[-1])
                return z
            self.tail=float(y[-1])
            return y
        if len(self.grid)!=n:
            self.prepare(n)
        end=self.offset+BLOCK*(1.+step)
        # Don't stretch a tiny remainder into 10 ms of flat audio. Deliver
        # what remains at normal speed, fade out and count a single underrun.
        if len(self.frames)==1 and self.offset>1.:
            src=np.concatenate(([self.tail],self.frames.popleft()))
            positions=self.offset+self.grid
            y=np.interp(positions,self.native,src,right=0.)
            valid=int(np.searchsorted(positions,BLOCK,side='right'))
            k=min(n//4,valid)
            if k:y[valid-k:valid]*=np.linspace(1.,0.,k) if k>1 else 0.
            self._empty()
            return y
        end=min(end,float(BLOCK*len(self.frames)))
        count=1+int(end>BLOCK)+int(end>2*BLOCK)
        samples=np.concatenate(([self.tail],*(self.frames[k] for k in range(count))))
        positions=self.offset+self.grid*((end-self.offset)/BLOCK)
        out=np.interp(positions,self.extended[:len(samples)],samples)
        while end>=BLOCK:
            self.tail=float(self.frames.popleft()[-1])
            end-=BLOCK
        self.offset=end
        return out

    def _empty(self):
        self.playing=False
        self.offset=self.tail=0.
        if self.sender and self.prefill < 7:
            self.fallback = True
            self.set_send(fast=False)
        self.average=float(self.prefill)
        self.underflows+=1
        self.missing_blocks+=1

    def write(self, output, enabled=True):
        output.fill(0)
        if not self.playing:
            if len(self.frames)<self.prefill:
                if self.started:self.missing_blocks+=1
                return
            self.playing=self.started=True
        if not self.frames:
            self._empty()
            return
        y=self._pull(len(output))
        if not enabled:
            self.tail=0.
            return
        # Monitor gain never touches the shared buffer or the virtual mic.
        if self.dest!=1. or self.gain!=1.:
            if len(self.ramp)!=len(y):
                self.ramp=np.linspace(0,1,len(y),dtype='float32')
            y = y*(self.gain+(self.dest-self.gain)*self.ramp)
            self.gain = self.dest
            if np.max(np.abs(y))>.88:
                mag = np.abs(y)
                y = np.sign(y)*(np.minimum(.88,mag)+.1*np.tanh(np.maximum(0.,mag-.88)*10))
        output[:] = y[:,None]


class Session:
    """An input tap for calibration, a private preview, or a live, bounded route."""
    def __init__(self, settings):
        self.settings = settings
        self.pitch_control = AutoPitch(settings.calibration)
        self.streams = []
        self.fast_send = True
        self.main_out = OutputQueue()
        self.monitor = OutputQueue()
        self.mirror = False
        self.hear = True
        self.quiet = 0
        self.peak = 0.
        self.last_data = time.monotonic()
        self.error = None
        self.complete = False
        self.xruns = self.input_flags = 0
        self.main_is_monitor = False
        self.blocks = 0
        self.level = self.out_level = self.ms = 0.
        self.recording = None
        self.converter = None
        self.chain = None
        self.pool = {}
        self.preload = self.progress = None
        self.render_lock = Lock()
        self.pad_mix = None

    def set_monitor_db(self,db):
        gain = 10**(min(12,max(-18,db))/20)
        self.monitor.dest = gain
        self.main_out.dest = gain if self.main_is_monitor else 1.

    def _warm_banks(self,settings):
        # The VST loader can suspend Python audio callbacks. Load one
        # instance per bank on the UI thread before the devices are opened.
        selected=bank_for(settings.voice)
        choices=self.preload or (ANIME_VOICES if settings.voice in ANIME_MODELS else ALL_VOICES)
        banks={selected:settings}
        for v in choices:
            key=bank_for(v.index)
            if key not in banks:
                banks[key]=replace(settings,voice=v.index,timbre=v.timbre)
        for n,(bank,setup) in enumerate(banks.items(),1):
            if self.progress:
                self.progress(n,len(banks))
            try:
                self.pool[bank]=Converter(setup)
            except Exception:
                # A missing optional bank must not disable the selected voice.
                if bank==selected:
                    raise
        return self.pool[selected]

    def configure(self,settings):
        plugin=self.converter
        if plugin is not None and not settings.effect and bank_for(settings.voice)!=plugin.bank:
            key=bank_for(settings.voice)
            if key in self.pool:
                plugin=self.pool[key]
                # The previous publication waited for the last callback
                # using this inactive instance. Reset only on the GUI thread.
                from quality import SpeechChannel
                plugin.fx.reset()
                from effects import ToneBalance
                plugin.balance=ToneBalance()
                plugin.channel=SpeechChannel()
                plugin.gate=plugin.hold=plugin.level=0
                plugin.peak=.025
                plugin.applied=None
                plugin.update(settings)
            else:
                # A private preview only loads its first voice.
                plugin=Converter(settings)
                self.pool[key]=plugin
        with self.render_lock:
            self.converter=plugin
            self.settings=settings
            self.chain=(plugin,settings)

    def _input(self, data):
        x = mono(data)
        if len(x) == BLOCK:
            return x
        # Continuous resampling, including the boundary with the last callback.
        joined = np.concatenate(([self.tail], x))
        self.tail = x[-1]
        return np.interp(self.grid, self.native, joined).astype(np.float32)

    def _open(self, d, kind, callback):
        if kind == 'input':
            n = int(d['default_samplerate'])//100
            self.tail = 0.
            self.grid = np.arange(1, BLOCK+1)*n/BLOCK
            self.native = np.arange(n+1)
        cls = sd.InputStream if kind == 'input' else sd.OutputStream
        stream = cls(**audio_options(d, kind), callback=callback)
        self.streams.append(stream)
        stream.start()

    def start(self, source=None, target=None, preview=None, monitor=None):
        try:
            if target is None:
                self.recording = np.zeros((TEST_SECONDS*100, BLOCK), dtype=np.float32)
                self._open(source, 'input', self._calibrate)
            else:
                if self.settings.effect:
                    from effects import Effects
                    self.converter = Effects(self.settings)
                else:
                    self.converter = (Converter(self.settings) if preview is not None else
                                      self._warm_banks(self.settings))
                    self.pool[self.converter.bank] = self.converter
                self.chain = (self.converter,self.settings)
                self.main_is_monitor = not virtual_output(target)
                if not self.main_is_monitor:
                    self.main_out.set_send(self.fast_send)
                    self.main_out.prepare(int(target['default_samplerate'])//100)
                if preview is not None:
                    self.preview = preview.reshape(-1, BLOCK)
                    self._open(target, 'output', self._listen)
                else:
                    self._open(target, 'output', self._write)
                    if monitor:
                        if monitor['index'] == target['index']:
                            raise RuntimeError('Select your headphones as a separate monitor output.')
                        self.mirror = True
                        self._open(monitor,'output',self._monitor)
                    self._open(source, 'input', self._read)
            self.last_data = time.monotonic()
        except Exception:
            self.close()
            raise

    def close(self):
        for stream in reversed(self.streams):
            try:
                stream.abort(ignore_errors=True)
            finally:
                stream.close(ignore_errors=True)
        self.streams.clear()
        self.main_out.frames.clear()
        self.monitor.frames.clear()
        self.recording = self.preview = self.converter = None
        self.pool.clear()
        self.chain = self.progress = None

    def health(self):
        if self.error:
            return self.error
        if self.streams and not self.complete and time.monotonic()-self.last_data > 4.0:
            return 'No audio received. Check microphone access in Windows and reconnect your headset.'
        if not self.complete and not all(stream.active for stream in self.streams):
            return 'Audio disconnected. Check your device and try again.'
        return None

    def _calibrate(self, data, frames, timing, status):
        try:
            if self.complete:
                return
            x = self._input(data)
            self.level = float(np.max(np.abs(x)))
            self.peak = max(self.peak,self.level)
            self.last_data = time.monotonic()
            self.recording[self.blocks] = x
            self.blocks += 1
            if self.blocks == len(self.recording):
                self.complete = True
        except Exception as exc:
            self.error = str(exc)
            raise sd.CallbackAbort

    def _process(self, x):
        t = time.perf_counter()
        with self.render_lock:
            processor,settings = self.chain
            y = processor.render(x, self.pitch_control.apply(x,settings))
        self.level = processor.level
        self.last_data = time.monotonic()
        self.quiet = self.quiet+1 if self.level < .00065 else 0
        self.out_level = float(np.max(np.abs(y)))
        self.blocks += 1
        self.ms = .95*self.ms + 50*(time.perf_counter()-t)
        return y

    def _listen(self, output, frames, timing, status):
        output.fill(0)
        try:
            if self.blocks < len(self.preview):
                output[:] = np.clip(self._process(self.preview[self.blocks])*self.main_out.dest,-.97,.97)[:, None]
            elif self.blocks < len(self.preview) + (90 if self.settings.effect=="echo" else 15):
                output[:] = np.clip(self._process(np.zeros(BLOCK,np.float32))*self.main_out.dest,-.97,.97)[:, None]
            else:
                self.complete = True
        except Exception as exc:
            self.error = str(exc)
            raise sd.CallbackAbort

    def _read(self, data, frames, timing, status):
        try:
            y = self._process(self._input(data))
            pad=self.pad_mix.read() if self.pad_mix is not None else None
            if pad is None:
                self.main_out.push(y)
                if self.mirror:self.monitor.push(y)
            else:
                # Add the pad only after voice processing. Do not amplify it with
                # a positive headphone boost intended for the microphone.
                main=self._mixed(y,pad,self.main_out.dest if self.main_is_monitor else 1.)
                self.main_out.push(main)
                self.out_level=float(np.max(np.abs(main)))
                if self.mirror:
                    self.monitor.push(self._mixed(y,pad,self.monitor.dest))
            if status:
                self.input_flags += 1
                self.xruns += 1
        except Exception as exc:
            self.error = str(exc)
            raise sd.CallbackAbort

    @staticmethod
    def _mixed(y,pad,gain):
        z=y+pad/max(1.,gain)
        mag=np.abs(z)
        if np.max(mag)>.84:
            z=np.sign(z)*(np.minimum(mag,.84)+.13*np.tanh(np.maximum(mag-.84,0)/.13))
        return z.astype(np.float32,copy=False)

    def _write(self, output, frames, timing, status):
        try:
            if status and self.blocks > 10:
                self.main_out.flags += 1
                self.xruns += 1
            self.main_out.write(output)
        except Exception as exc:
            self.error = str(exc)
            raise sd.CallbackAbort

    def _monitor(self, output, frames, timing, status):
        try:
            if status and self.blocks > 10:
                self.monitor.flags += 1
                self.xruns += 1
            self.monitor.write(output,self.hear)
        except Exception as exc:
            self.error = str(exc)
            raise sd.CallbackAbort

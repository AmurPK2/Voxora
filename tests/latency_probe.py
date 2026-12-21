"""Measure the in-memory path, with no calls, audio devices, preferences or clips.

Run tests/latency_probe.py on a machine with the app's plugins and models.
Use --effects-only to test a DSP-only installation. The synthetic speech-like
pulses allow estimation from the amplitude envelope when pitch is different.
The test includes aligned 10 ms input and output callbacks, excluding capture
time, device drivers and external applications. Muting the model or shifter in a
fresh session isolates any bypass around it, not perceived speaker similarity.
"""
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

import numpy as np
import sounddevice as sd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import (ALL_VOICES, ANIME_CLARITY, ANIME_VOICES, BLOCK, RATE,
                    Session, Settings, speech_pitch)
from effects import PRESETS


def pulses():
    """Voiced syllables with changing lengths and pauses, no stored samples."""
    rng = np.random.default_rng(21)
    t = np.arange(RATE*4)/RATE
    phase = 2*np.pi*np.cumsum(110+5*np.sin(2*np.pi*2.1*t))/RATE
    voice = np.zeros_like(t)
    for k in range(1, 46):
        f = k*110
        amp = .25/k + sum(a*np.exp(-.5*((f-c)/w)**2)
                          for c,w,a in [(620,110,.18),(1150,95,.13),(2450,180,.045)])
        voice += amp*np.sin(k*phase)
    env = np.zeros_like(t)
    start = .24
    while start < 3.5:
        width = rng.uniform(.11,.24)
        env += rng.uniform(.65,1.)*np.minimum(1., np.maximum(0.,
            np.minimum((t-start)/.014,(start+width-t)/.024)))
        start += width+rng.uniform(.045,.16)
    return (.15 * env * voice/np.max(np.abs(voice))).astype(np.float32)


def lag(x,y):
    # Compare the RMS of aligned 5 ms windows across 0-250 ms offsets.
    n = RATE//200
    def envelope(z):
        a = np.sqrt(np.mean(z.reshape(-1,n)**2,axis=1))
        return a-a.mean()
    x,y = envelope(x),envelope(y)
    corr = np.correlate(y,x,'full')[len(x)-1:len(x)+50]
    corr /= np.sqrt((x@x)*(y@y))
    i = int(corr.argmax())
    return i*5,round(float(corr[i]),3)


class Offline(Session):
    def _open(self,*args,**kwargs):
        pass


def no_audio(*args,**kwargs):
    raise AssertionError('This test cannot use audio devices')


def run(settings,voice,source,mute):
    session = Offline(settings)
    session.preload = (voice,)
    try:
        session.start({'index':1},{'index':2,'name':'SteelSeries Sonar - Microphone',
                      'default_samplerate':RATE},monitor={'index':3})
        assert not session.streams
        session.set_monitor_db(0)
        session.hear = True
        if mute:
            def silence(x,*args,**kwargs):
                return np.zeros_like(x)
            if settings.effect:
                session.converter.shift.process = silence
            else:
                session.converter.run = silence
        data = source.reshape(-1,BLOCK)
        tx = np.zeros((len(data),BLOCK,2),'f')
        hp = np.zeros_like(tx)
        cpu = []
        for i,block in enumerate(data):
            start = perf_counter()
            session._read(block[:,None],BLOCK,None,None)
            session._write(tx[i],BLOCK,None,None)
            session._monitor(hp[i],BLOCK,None,None)
            cpu.append((perf_counter()-start)*1000)
        assert not session.health() and not session.xruns
        assert not session.main_out.drops and not session.monitor.drops
        assert np.array_equal(tx[:,:,0],tx[:,:,1])
        assert np.array_equal(hp[:,:,0],hp[:,:,1])
        return tx[:,:,0].ravel(), hp[:,:,0].ravel(), np.percentile(cpu,95)
    finally:
        session.close()


def probe():
    source = pulses()
    initial = speech_pitch(source)
    assert initial and abs(initial-110)<10
    print('Synthetic input F0',initial,'Hz',flush=True)
    voices = [PRESETS[0]]
    if '--effects-only' not in sys.argv:
        voices.extend(v for v in ALL_VOICES+ANIME_VOICES if v.name in ('Skye','Yomi'))
    for v in voices:
        effect = getattr(v,'effect','')
        mix = ANIME_CLARITY[ANIME_VOICES.index(v)] if v in ANIME_VOICES else 80
        target = getattr(v,'target',196)
        settings = Settings(v.index, v.shift if effect else v.pitch(110), v.timbre,
                            3 if effect else 6, effect, mix, target, 110,
                            'classic' if effect else 'natural')
        tx,hp,cpu = run(settings,v,source,False)
        assert np.isfinite(tx).all() and np.isfinite(hp).all()
        delay,quality = lag(source,tx)
        local,corr = lag(source,hp)
        assert quality>.55 and corr>.55,(v.name,quality,corr)
        muted_tx,muted_hp,_ = run(settings,v,source[:RATE],True)
        leak = max(float(np.max(np.abs(a))) for a in (muted_tx,muted_hp))
        f0 = speech_pitch(tx)
        print(v.name,'send_ms',delay,'monitor_ms',local,'envelope_corr',quality,
              'F0_Hz',f0,'p95_callback_ms',round(float(cpu),3),
              'muted_processor_peak',leak,flush=True)
        assert leak==0., 'Source bypassed processor'
        assert f0 and abs(f0-target)<25, (v.name,initial,f0,target)
    print('PASS offline synthetic signal and bypass checks',flush=True)


if __name__=='__main__':
    with patch.multiple(sd,InputStream=no_audio,OutputStream=no_audio,Stream=no_audio,
                        rec=no_audio,play=no_audio,playrec=no_audio):
        probe()

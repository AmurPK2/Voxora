"""Check the entire preset map and optional public signal path. Never opens a device."""
from __future__ import annotations
from pathlib import Path
from collections import defaultdict
from copy import deepcopy
from math import log2
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
import sounddevice as sd
from scipy.io import wavfile
from scipy.signal import resample_poly

from effects import Effects, PRESETS
from engine import ALL_VOICES, ANIME_VOICES, AutoPitch, Settings, BLOCK, RATE
from personal_tuning import PRESET_BY_NAME, recommend, validate_plan
from voice_analysis import analyze_voice


def no_device(*args, **kwargs):
    raise AssertionError('Audio device access is forbidden')


def fixture(hz=142., **overrides):
    low, high = max(65., hz * .82), hz * 1.24
    data = dict(hz=hz, low_hz=low, high_hz=high, range_st=12 * log2(high/low),
                rms_db=-28., peak_db=-6., dynamics_db=18., snr_db=26., clip_pct=0.,
                chest_db=-3., presence_db=-17., sibilance_db=-21., resonance_hz=995.,
                consonant_pct=10., pause_pct=30.)
    data.update(overrides)
    return data


def verify(p):
    prev = p.copy()
    plan = recommend(p)
    assert p == prev
    assert len(plan) == len(PRESET_BY_NAME) == 25
    assert tuple(plan) == tuple(v.name for v in PRESETS + ALL_VOICES + ANIME_VOICES)
    assert sum(e['target'] != 0 for e in plan.values()) == 18
    encoded = json.dumps(plan, allow_nan=False, ensure_ascii=False)
    assert validate_plan(json.loads(encoded)) == plan == recommend(p)
    assert len({id(e['level']) for e in plan.values()}) == 25
    assert len({id(e['eq']) for e in plan.values()}) == 25
    for name, item in plan.items():
        assert set(item) == {'level', 'eq', 'target', 'reason'}
        a,b,c,d = item['level']
        v = PRESET_BY_NAME[name]
        assert all(type(n) is int for n in [a,b,c,d,item['target']])
        assert -24 <= a <= (38 if v in ANIME_VOICES else 32)
        assert abs(b) <= (16 if v in PRESETS else 4)
        assert -6 <= c <= 9 and 35 <= d <= 94
        assert all(abs(i) <= 3 for i in item['eq'])
        assert 0 < len(item['reason']) < 100
        if v in PRESETS[2:]:
            assert item['target'] == 0
        else:
            assert 145 <= item['target'] <= 255
            shift = 12 * log2(item['target']/p['hz'])
            assert -10 <= shift <= (19 if v in ANIME_VOICES else 16)
            assert abs(a/2 - shift) < .251
    assert plan['Lys dame']['target'] > plan['Dame']['target']
    assert plan['Monster']['level'][0] < plan['Dyp']['level'][0] < 0
    assert plan['Ekorn']['level'][0] >= 8
    assert plan['Ekorn']['level'][1] > 0
    return plan


def reject(fn, arg):
    try:
        fn(arg)
    except ValueError:
        return
    raise AssertionError('Invalid data accepted')


def check():
    for method in ('InputStream','OutputStream','RawInputStream','RawOutputStream','Stream','play','rec'):
        setattr(sd,method,no_device)
    reference = verify(fixture())
    deep = verify(fixture(82., chest_db=4., presence_db=-25., sibilance_db=-30., resonance_hz=760.))
    bright = verify(fixture(245., chest_db=-8., presence_db=-9., sibilance_db=-7., resonance_hz=1400.))
    loud = verify(fixture(rms_db=-14., peak_db=0., dynamics_db=23.))
    quiet = verify(fixture(rms_db=-43., peak_db=-17.))
    noisy = verify(fixture(rms_db=-43., peak_db=-17., snr_db=10.))
    for k in PRESET_BY_NAME:
        assert deep[k]['level'] != bright[k]['level'], k
        assert deep[k]['eq'][0] < bright[k]['eq'][0], k
        assert deep[k]['eq'][1] > bright[k]['eq'][1], k
        assert deep[k]['eq'][2] > bright[k]['eq'][2], k
        assert quiet[k]['level'][2] > noisy[k]['level'][2] >= loud[k]['level'][2], k
        assert max(noisy[k]['eq']) <= 0
    assert verify(fixture(pause_pct=10.))['Ekko']['level'][-1] < verify(fixture(pause_pct=53.))['Ekko']['level'][-1]
    assert verify(fixture(high_hz=238., range_st=14.))['Yomi']['target'] < reference['Yomi']['target']
    assert deep['Donald Trump']['level'][0] >= 0
    assert bright['Donald Trump']['level'][0] < -4
    assert verify(fixture(74.))['Robot']['level'][0] > 0
    assert validate_plan(reference) is not reference
    copy = validate_plan(reference)
    copy['Yomi']['eq'][0] = 999.
    copy['Yomi']['level'][2] = 999
    assert reference == verify(fixture())
    for hz in range(66, 326):
        verify(fixture(float(hz)))
    for p in [None, {}, fixture(hz=50), fixture(hz=333), fixture(low_hz=155),
              fixture(dynamics_db=1.), fixture(snr_db=9.), fixture(clip_pct=1.),
              fixture(resonance_hz=float('inf')), fixture(presence_db=float('nan')),
              fixture(consonant_pct=False), fixture(sibilance_db='-22')]:
        reject(recommend,p)
    reject(validate_plan,None)
    reject(validate_plan,{})
    reject(validate_plan,dict(reference,extra={}))
    for name, field, bad in [('Robot','target',180),('Dame','target',0),('Yomi','eq',[0,0]),
                             ('Lina','level',[34,0,3,80]),('Mira','level',[0,5,3,80]),
                             ('Yomi','eq',[1,2,float('nan')]),('Dyp','eq',[1,2,3.1]),
                             ('Yomi','level',[22,0,True,50]),('Ekko','reason','\n'),
                             ('Monster','recording',[])]:
        invalid=deepcopy(reference)
        invalid[name][field]=bad
        reject(validate_plan,invalid)
    # Personal Feminine/Bright should follow a sustained register change.
    # The original fixed-offset path is retained without a tuning profile.
    t = np.arange(100 * BLOCK) / RATE
    frames = (.1 * np.sin(t * 2 * np.pi * 174.)).astype('f').reshape(-1, BLOCK)
    for v in PRESETS[:2]:
        item = deep[v.name]
        a,b,g,m = item['level']
        shifts = []
        for eq in ((), tuple(item['eq'])):
            s = Settings(v.index,a/2,b/2,g,v.effect,m,item['target'],82.,'classic',eq=eq)
            pitch = AutoPitch(s.calibration)
            shifts.append([pitch.apply(x,s).pitch for x in frames])
        assert len(set(shifts[0])) == 1
        assert shifts[1][-1] < shifts[0][-1] - 3.
    print('PASS 25 presets per profile, 260 base pitches, signal response, bounds and invalid data')


def public():
    folder = ROOT/'lab/corpus'
    speakers = defaultdict(list)
    for item in json.loads((folder/'manifest.json').read_text('utf-8-sig')):
        speakers[item['speaker']].append(item)
    outputs = defaultdict(set)
    count = 0
    for speaker, records in speakers.items():
        clips = []
        for record in records:
            rate, raw = wavfile.read(folder/record['file'])
            clips.append(resample_poly(raw.astype('f')/32768, RATE, rate))
        speech = np.concatenate(clips)
        # Repeat within a speaker to meet the same duration gate as the real script.
        data = np.tile(speech, max(1, round(40*RATE/len(speech))))
        measured = analyze_voice(data)
        plan = verify(measured)
        for name, item in plan.items():
            outputs[name].add(tuple(item['level'] + item['eq'] + [item['target']]))
        # Run all nine real non-AI effects on a short passage from every speaker.
        start = np.argmax(np.abs(data[:8 * RATE]))
        start = max(0, start - RATE//2)
        frames = data[start:start + RATE].reshape(-1, BLOCK)
        for v in PRESETS:
            item = plan[v.name]
            a,b,g,m = item['level']
            s = Settings(v.index,a/2,b/2,g,v.effect,m,item['target'],measured['hz'],
                         'classic',eq=tuple(item['eq']))
            pitch = AutoPitch(s.calibration)
            fx = Effects(s)
            y = np.concatenate([fx.render(x,pitch.apply(x,s)) for x in frames])
            assert np.isfinite(y).all() and 1e-6 < np.std(y) and abs(y).max() < 1., (speaker,v.name)
            count += 1
    assert len(outputs) == 25 and all(len(states) > len(speakers)/2 for states in outputs.values())
    assert 'pedalboard' not in sys.modules
    print('PASS',len(speakers),'speaker groups,',len(speakers)*25,'settings,',count,'DSP renders')
    print('Distinct tunings per preset',min(map(len,outputs.values())),'to',max(map(len,outputs.values())))


if __name__ == '__main__':
    check()
    if '--public' in sys.argv:
        public()

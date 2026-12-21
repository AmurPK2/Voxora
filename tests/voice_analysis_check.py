"""Synthetic and (optionally) public speech checks. No device or user audio access."""
import json
import sys
from pathlib import Path
from collections import defaultdict
from scipy.io import wavfile
from scipy.signal import resample_poly

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
from voice_analysis import analyze_voice, RATE


def spoken(hz, seconds=16, noise=.0004, strength=.35):
    t = np.arange(seconds * RATE, dtype=np.float64) / RATE
    rng = np.random.default_rng(10)
    f = hz * (1 + .1 * np.sin(t * 2 * np.pi * .85))
    phase = np.cumsum(f) * (2 * np.pi / RATE)
    # Vowels, syllable-scale modulation, brief pauses.
    tone = strength*np.sin(phase) + np.sin(2*phase) + .18*np.sin(phase*5)
    envelope = .08 * (.58 + .42*np.sin(t*2*np.pi*3.2)) * (t % 3 < 2.4)
    return (tone * envelope + noise * rng.standard_normal(len(t))).astype('f')


def reject(x):
    try:
        analyze_voice(x)
    except ValueError as exc:
        assert str(exc).strip()
        return
    raise AssertionError('Unusable signal was accepted')


def load(path):
    rate, pcm = wavfile.read(path)
    return resample_poly(pcm.astype('f') / 32768, RATE, rate)


def check():
    for hz in [74, 86, 115, 160, 220, 260]:
        # A weak fundamental and loud second harmonic tend to cause octave errors.
        x = spoken(hz, strength=.20)
        before = x.copy()
        result = analyze_voice(x.reshape(-1, 480))
        assert np.array_equal(x, before)
        assert json.loads(json.dumps(result, allow_nan=False)) == result
        assert all(type(item) is float for item in result.values())
        assert abs(result['hz'] / hz - 1) < .03, (hz, result)
        assert result['low_hz'] < result['hz'] < result['high_hz']
        assert 2 < result['range_st'] < 4 and 14 < result['pause_pct'] < 25
        assert 10 < result['voiced_s'] <= result['duration_s']
    x = spoken(100)
    base, softer = analyze_voice(x), analyze_voice(.25*x)
    assert abs(base['rms_db'] - softer['rms_db'] - 12.04) < .1
    for key in ('chest_db', 'presence_db', 'sibilance_db', 'resonance_hz', 'hz'):
        assert abs(base[key] - softer[key]) < .1
    assert analyze_voice(spoken(100, noise=.004))['snr_db'] < base['snr_db'] - 15
    x = spoken(110)
    t = np.arange(len(x)) / RATE
    neutral = analyze_voice(x)

    def emphasize(hz):
        return analyze_voice(x + .014 * np.sin(2*np.pi*hz*t) * (t % 3 < 2.4))

    assert emphasize(700)['chest_db'] < neutral['chest_db'] - 2
    bright = emphasize(2200)
    assert bright['presence_db'] > neutral['presence_db'] + 10
    assert bright['resonance_hz'] > neutral['resonance_hz'] + 200
    assert emphasize(6200)['sibilance_db'] > neutral['sibilance_db'] + 10
    for signal in (x[:RATE*4], x * .00001, x * 0, np.clip(x * 20, -1, 1),
                   np.ones_like(x) * .1, x + np.nan, np.column_stack((x, x)),
                   np.sin(2*np.pi*120*np.arange(len(x))/RATE)*.1, spoken(100, noise=.05)):
        reject(signal)

    # Interleave voiced segments with unvoiced bursts, no recorded fixture.
    speech = spoken(104)
    t = np.arange(len(speech))/RATE
    burst = ((t % .72) < .08) & ((t % 3) < 2.4)
    speech[burst] = np.random.default_rng(80).normal(0., .02, burst.sum())
    profile = analyze_voice(speech)
    assert 70 < profile['hz'] < 130
    assert 0 < profile['consonant_pct'] < 100
    assert 280 <= profile['resonance_hz'] < 3000
    print('Voice analysis PASS: levels, pitch, dynamics, spectral balance and input checks')


def public():
    folder = ROOT/'lab/corpus'
    speakers = defaultdict(list)
    for record in json.loads((folder/'manifest.json').read_text(encoding='utf-8-sig')):
        speakers[record['speaker']].append(record)
    results = []
    for key, clips in speakers.items():
        audio = np.concatenate([load(folder/r['file']) for r in clips])
        # Repeat *within speaker* to approximate the reading length. Repeats
        # do not provide additional independent evidence of accuracy.
        take = np.tile(audio, max(1, round(40*RATE/len(audio))))
        profile = analyze_voice(take)
        known = [r['f0'] for r in clips if r.get('f0')]
        if known:
            # Only detect obvious octave slips. Source estimates can also err.
            assert .66 < profile['hz']/np.median(known) < 1.5, key
        if key in ('1034', '1041', '1083'):
            # Raspy or breathy voices can lose highly periodic frames.
            gaps = np.concatenate([np.pad(load(folder/r['file']), (0, RATE)) for r in clips])
            take = gaps * (.5 / np.abs(gaps).max()) + np.random.default_rng(113).normal(0, .00012, len(gaps))
            brief = analyze_voice(take)
            assert 4 <= brief['voiced_s'] <= 6 and .90 < brief['hz']/profile['hz'] < 1.1
        results.append(profile)
    print(len(results), 'public speaker groups. Low, median and high values')
    for name in results[0]:
        print(name, np.round(np.percentile([r[name] for r in results], (10, 50, 90)), 2))


if __name__ == '__main__':
    check()
    if '--public' in sys.argv:
        public()

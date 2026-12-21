"""Synthetic checks only. No audio devices."""
import time
import numpy as np
from dsp import Shifter


def run(x, pitch, timbre):
    engine = Shifter()
    out = []
    durations = []
    for block in x.reshape(-1, 480):
        t = time.perf_counter()
        y = engine.process(block, pitch, timbre)
        durations.append(1000*(time.perf_counter()-t))
        assert y.shape == (480,) and y.dtype == np.float32
        out.append(y)
    y = np.concatenate(out)
    assert np.isfinite(y).all()
    print(f'Pitch {pitch:+} timbre {timbre:+}. Latency {engine.latency/48:.2f} ms. '
          f'CPU p50/p99 {np.percentile(durations, [50,99])} ms/10ms.')
    assert np.percentile(durations,99) < 10
    return y


if __name__ == '__main__':
    t = np.arange(96000) / 48000
    x = (.12*np.sin(2*np.pi*140*t)).astype('float32')
    for p,v in [(0,0),(6,2.5),(-5,-1),(11,4)]:
        y = run(x,p,v)
        f = np.argmax(np.abs(np.fft.rfft(y[-48000:])))
        print('Fundamental frequency',f,'Hz. RMS',y.std())
        assert abs(f - 140*2**(p/12)) < 2.5
        assert .005 < y.std() < .3
    # Verify that a change of formants alters the spectral envelope
    # independently while the fundamental remains fixed.
    voice = sum(np.sin(2*np.pi*110*k*t)*(.008+.05*np.exp(-((k-9)/2.5)**2))
                for k in range(1,22)).astype('float32')
    def peak(y):
        return np.argmax(abs(np.fft.rfft(y[-48000:])))
    high, low = (run(voice,0,b) for b in (4,-4))
    print('Dominant harmonics',peak(high),peak(low))
    assert peak(high) > peak(low)
    assert np.max(np.abs(run(np.zeros_like(x),7,3))) < 1e-6
    print("PASS")

"""Offline test of low-latency output, jitter recovery and independent clocks.

The sender and monitor run on 10 ms callbacks. Here stalled input catches up in
a burst without losing any source frames. No devices, models or clips are used.
"""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import BLOCK, RATE, OutputQueue


# Integer cycles in one second allow seamless repetition.
WAVE = (.2*np.sin(2*np.pi*411*np.arange(RATE)/RATE)).astype('f').reshape(-1,BLOCK)


def test_transition():
    """Startup silence should not count as a stall or engage protection."""
    monitor = OutputQueue()
    tx = OutputQueue()
    tx.set_send(fast=True)
    assert tx.prefill == monitor.prefill == 4
    output = np.empty((BLOCK,2),'f')
    for i in range(10):
        for q in (monitor, tx):
            q.write(output)
            assert not np.any(output) and not q.drops and not q.missing_blocks
            assert q.prefill == 4
    for i in range(4):
        for q in (monitor, tx):
            q.push(WAVE[i])
            q.write(output)
            if i < 3:
                assert not np.any(output)
            else:
                assert np.array_equal(output[:,0],WAVE[0])
    # Drain the sender without starving the independent monitor.
    for i in range(4):
        tx.write(output)
        if i < 3:
            assert tx.prefill == 4 and not tx.drops
        else:
            assert tx.underflows == tx.missing_blocks == 1 and tx.prefill == 7
            assert not tx.playing and not np.any(output)
        monitor.push(WAVE[4+i])
        monitor.write(output)
        assert monitor.prefill == 4 and not monitor.drops and np.any(output)
    for i in range(7):
        tx.push(WAVE[i])
        tx.write(output)
        assert tx.prefill == 7 and tx.underflows == 1
        assert tx.playing == (i == 6)
    assert tx.missing_blocks == 7 and np.array_equal(output[:,0],WAVE[0])


def simulate(fast, stall, n, ppm):
    q = OutputQueue()
    if fast:
        q.set_send(fast=True)
    else:
        q.set_send()
    q.prepare(n)
    start = 4 if fast else 7
    assert q.prefill == start
    case = ('fast' if fast else 'stable',stall*10,n*100,ppm)
    output = np.empty((n,2),'f')
    trace = np.empty((18000,n),'f')
    playing = np.zeros(len(trace),dtype=bool)
    supplied = bursts = 0
    first_hit = None
    for i in range(len(trace)):
        # The input clock stays fixed as the output clock drifts.
        target = int(i/(1+ppm*1e-6))+1
        if 600 <= i%1000 < 600+stall:
            bursts += int(i%1000 == 600)
        else:
            while supplied < target:
                q.push(WAVE[supplied % len(WAVE)])
                supplied += 1
        q.write(output)
        trace[i] = output[:,0]
        playing[i] = q.playing
        if q.underflows:
            if first_hit is None:
                first_hit = i
            assert q.prefill == 7, (case,i,q.prefill)
        else:
            assert q.prefill == start, (case,i,q.prefill)
    assert bursts == 18 and playing[-1]
    assert np.isfinite(trace).all()
    # A signal that is flat or silent during playback is also a gap, even if
    # the queue counters did not see it. Ignore initial fill and known refill.
    swing = np.ptp(trace,axis=1)
    assert np.min(swing[playing]) > .18, (case,np.min(swing[playing]))
    initial = int(playing.argmax())
    assert initial in (start-1,start), (case,initial)
    missing = int(np.sum(~playing[initial:]))
    assert missing == q.missing_blocks, (case,missing,q.missing_blocks)
    fallback = fast and stall == 5
    assert not q.overflows and q.underflows == int(fallback), (case,q.drops)
    if fallback:
        assert 600 <= first_hit < 605 and 1 <= missing <= 8, (case,first_hit,missing)
        assert playing[610:].all(), (case,first_hit,missing)
    else:
        assert missing == 0, (case,missing)
    print(*case,'underflows',q.underflows,'refill_ms',missing*10,'prefill',q.prefill,flush=True)


def test_jitter():
    for n in (480,441):
        for ppm in (-450,0,450):
            simulate(True,2,n,ppm)
            simulate(True,5,n,ppm)
            simulate(False,5,n,ppm)


if __name__ == '__main__':
    test_transition()
    test_jitter()
    print('PASS low latency, fallback, stable and independent monitor',flush=True)

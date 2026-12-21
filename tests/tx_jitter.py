"""Synthetic clock stalls. Never opens a sound device or reads personal audio."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import engine as e

def queue():
    q=e.OutputQueue()
    if hasattr(q,'set_send'): q.set_send()
    return q

def check(n,ppm):
    q=queue()
    wave=(.2*np.sin(2*np.pi*np.arange(48000)*411/48000)).astype('f').reshape(100,480)
    out=np.empty((n,2),'f')
    gap=near_flat=late=0
    supplied=0
    for i in range(18000):
        # A callback thread falls 50 ms behind at a time. Missing input typically
        # arrives in a catch-up burst. Include independent hardware clock error.
        target=int(i/(1+ppm*1e-6))+1
        if not 600<=i%1000<605:
            while supplied<target:
                q.push(wave[supplied%100])
                supplied+=1
        elif i%1000==600: late+=1
        q.write(out)
        if i>8:
            level=np.std(out[:,0])
            if level<.00001:gap+=1
            elif level<.065:near_flat+=1
    print(n,ppm,late,'pauses','gap',gap,'flat',near_flat,'drops',q.drops,flush=True)
    return q.drops+gap+near_flat

if __name__=='__main__':
    clean=sum(check(n,0) for n in (480,441))
    q=queue()
    q.playing=True
    q.offset=479.2
    q.push(np.linspace(.05,.15,480,dtype='f'))
    y=np.empty((480,2),'f')
    q.write(y)
    print('Partial block',np.count_nonzero(y[:,0]),'samples emitted, drops',q.drops,flush=True)
    if '--before' not in sys.argv:
        assert clean==0
        assert q.drops==1 and not q.playing and np.isfinite(y).all() and abs(y[-1,0])<.0001
        assert e.OutputQueue().prefill==4 and queue().prefill==7
        for n in (480,441):
            for ppm in (-450,-250,250,450):
                assert check(n,ppm)==0
        print('Sender pause test PASS')

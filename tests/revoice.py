"""Offline delivery control regression. Requires optional voices, no local settings."""
from dataclasses import replace
from unittest.mock import patch

import numpy as np
from latency_probe import pulses, no_audio, sd
from engine import ALL_VOICES, ANIME_VOICES, Converter, AutoPitch, Settings, BLOCK


def check():
    x=pulses().reshape(-1,BLOCK)
    outputs=0
    for v in ALL_VOICES + ANIME_VOICES:
        natural=Settings(v.index, v.pitch(110), v.timbre, 5, '', 70, v.target, 110, 'natural')
        model=Converter(natural)
        def parameters():
            return [model.params[name].raw_value for name in (
                'Voice','Formant Shift','Pitch Shift','Intonation Intensity','VQ Neighbor Count')]
        baseline=parameters()
        for base in (83, 110, 245):
            new=replace(natural,delivery='revoice',calibration=base,pitch=v.pitch(base))
            model.update(new)
            now=parameters()
            assert all(0<=value<=1 for value in now)
            assert now[0]==baseline[0] and now[3]>baseline[3] and now[4]==0
            if base==83:
                assert now[1]>baseline[1]
            if base==245:
                assert now[1]<baseline[1]
        s=replace(natural,delivery='revoice')
        ctl=AutoPitch(s.calibration)
        y=np.concatenate([model.render(b,ctl.apply(b,s)) for b in x])
        assert np.isfinite(y).all() and .005<np.max(np.abs(y))<1
        model.update(natural)
        assert np.allclose(parameters(),baseline)
        outputs+=1
    print('PASS Revoice render, pitch, tone limits and style restoration across',outputs,'voices')


if __name__=='__main__':
    with patch.multiple(sd,InputStream=no_audio,OutputStream=no_audio,Stream=no_audio,
                        rec=no_audio,play=no_audio,playrec=no_audio):
        check()

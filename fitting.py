"""Personalized settings and offline verification. No audio-device or audio-file I/O."""
from copy import deepcopy
from math import log10
import numpy as np
from engine import Settings, AutoPitch, Converter, BLOCK, ANIME_MODELS, ALL_VOICES, ANIME_VOICES
from effects import Effects, PRESETS

NAMES = [v.name for v in (*PRESETS,*ALL_VOICES,*ANIME_VOICES)]


def profile_plan(value):
    if not value:
        return {}
    try:
        from personal_tuning import validate_plan
        return validate_plan(value)
    except (TypeError,ValueError,KeyError,IndexError):
        return {}


def excerpt(blocks):
    """Select a sustained speech section near the upper quartile of level.
    Reject isolated peaks, avoid a splice and preserve natural word boundaries.
    """
    n=min(len(blocks),240)
    rms=np.sqrt(np.mean(blocks**2,axis=1))
    loud=float(np.percentile(rms,92))
    weight=np.clip(rms/max(loud,.0001),0,1)
    score=np.convolve(weight,np.ones(n),mode='valid')
    start=int(np.argmax(score))
    sample=np.zeros((n+35,BLOCK),'f')
    sample[:n]=blocks[start:start+n]
    return sample


def settings_for(voice,recipe,hz,delivery):
    pitch,tone,gain,mix=recipe['level']
    effect=getattr(voice,'effect','')
    if effect: delivery='classic'
    if voice.index in (2000,2001) and delivery=='distinct': delivery='natural'
    return Settings(voice.index,pitch/2,tone/2,gain,effect,mix,
                    recipe['target'],hz,delivery,tuple(recipe['eq']))


def refine(voice,recipe,profile,sample,delivery):
    """Verify an actual conversion and make a bounded gain correction before committing."""
    s=settings_for(voice,recipe,profile['hz'],delivery)
    control=AutoPitch(s.calibration)
    processor=Effects(s) if s.effect else Converter(s)
    out=np.zeros_like(sample)
    try:
        for j,x in enumerate(sample):
            out[j]=processor.render(x,control.apply(x,s))
            if j%35==34:
                yield (j+1)/len(sample)
        levels=np.sqrt(np.mean(out*out,axis=1))
        rms=float(np.percentile(levels,90))
        peak=float(np.max(np.abs(out)))
        if not np.isfinite(out).all() or rms<.0003 or peak<.002:
            raise ValueError('Too little converted speech. Check the mic level and try again.')
        # Leave headroom for louder syllables. Never boost a near-limited sample.
        correction=min(20*log10(.12/rms),20*log10(.86/peak))
        delta=max(-6,min(3,round(correction)))
        recipe['level'][2]=int(np.clip(s.gain+delta,-12,10))
    finally:
        out.fill(0)
        del processor


def fit_all(blocks,delivery,include_ai=True):
    """Run on Qt's main thread, yielding regularly. Caller owns capture cleanup."""
    from voice_analysis import analyze_voice
    from personal_tuning import recommend,validate_plan,PRESET_BY_NAME
    sample=None
    try:
        profile=analyze_voice(blocks.reshape(-1))
        plan=validate_plan(recommend(profile))
        sample=excerpt(blocks)
        blocks.fill(0)
        # The full plan has one schema. Only refine levels with processors
        # installed locally. Model estimates are marked as unverified in the UI.
        for i,name in enumerate(NAMES if include_ai else NAMES[:len(PRESETS)]):
            yield name,i
            for fraction in refine(PRESET_BY_NAME[name],plan[name],profile,sample,delivery):
                yield name,i+fraction
        return profile,validate_plan(plan)
    finally:
        blocks.fill(0)
        if sample is not None:
            sample.fill(0)


def snapshot(win):
    return deepcopy(dict(levels={**win.pick.get('levels',{}),**win.values},
                         targets=win.targets,hz=win.hz,auto=win.auto.isChecked(),
                         updated=sorted(win.new_profiles),personal=win.personal,
                         effects_only=bool(win.pick.get('effects_only_fit', False))))


def install(win,state):
    state=deepcopy(state)
    win.hz=state['hz']
    win.pick['effects_only_fit']=bool(state.get('effects_only',False))
    win.personal=profile_plan(state['personal'])
    win.new_profiles=set(state['updated'])
    win.auto.setChecked(state['auto'])
    win.targets=state['targets']
    win.pick['levels']=state['levels']
    win.values={}
    board_open=win.board_visible
    win.bank(win.voice_bank)
    if board_open:win.show_board(True)
    win.show_hz()


def commit(win,profile=None,plan=None):
    """Swap one complete tuning at a time. Undo never rewinds routing or devices."""
    if win.mode!='idle' or win.session is not None:
        raise ValueError('Stop live audio before changing your voice profile.')
    from personal_tuning import validate_plan
    original=deepcopy(win.pick)
    prev=snapshot(win)
    if profile is None:
        state=deepcopy(win.pick.get('voice_before'))
        if not isinstance(state,dict) or not (prev.keys()-{'effects_only'})<=state.keys():
            raise ValueError('No previous tuning is available.')
    else:
        plan=validate_plan(plan)
        hz=float(profile['hz'])
        if not 66<=hz<=325:
            raise ValueError('No stable pitch detected. Speak naturally and try again.')
        state=dict(hz=hz,personal=plan,effects_only=not win.has_ai,levels={k:v['level'] for k,v in plan.items()},
                   targets={k:v['target'] for k,v in plan.items() if v['target']},
                   updated=sorted(win.new_profiles|set(win.old_defaults)),auto=True)
    try:
        if profile is None:
            win.pick.pop('voice_before',None)
        else:
            win.pick['voice_before']=prev
        install(win,state)
        if not win.save():
            raise OSError('Settings could not be saved. Check free space and write access.')
    except Exception:
        win.pick=original
        install(win,prev)
        raise
    win.status.setText(f'{len(NAMES)} presets saved' if profile is not None else 'Previous settings restored')
    win.notes.setText('Microphone off')

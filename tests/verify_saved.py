"""Read-only verification of a saved personal calibration through the actual Qt controls.

Only numeric tuning data, preset selection and the optional style are read into
the test window. Preferences and the simulated relaunch remain in memory.
No devices are opened. No audio, screenshots or calibration details are emitted.
"""
import os
import sys
from pathlib import Path
import json
from unittest.mock import patch, Mock


def blocked(*args, **kwargs):
    raise AssertionError("Unexpected audio or routing access")


class MemoryPrefs:
    """Stand-in for the prefs and temporary files used by Window.save."""
    def __init__(self, data=''):
        self.data = data

    def read_text(self, **kw):
        return self.data

    def with_suffix(self, suffix):
        return MemoryPrefs()

    def write_text(self, data, **kw):
        self.data = data

    def replace(self, target):
        assert type(target) is MemoryPrefs
        target.data = self.data


def verify():
    os.environ['QT_QPA_PLATFORM']='offscreen'
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    import app
    import engine
    import sounddevice as sd
    from personal_tuning import validate_plan
    from effects import PRESETS
    from studio import display
    q=app.QApplication([])
    assert q.platformName()=='offscreen'
    q.setStyle('Fusion')
    q.setStyleSheet(app.THEME)
    src=root/'valg.json'
    keys=('personal','levels','targets','hz','updated','auto','delivery','new_voices',
          'ai','anime','ai_name','anime_name','fx_name')
    data={k:v for k,v in json.loads(src.read_text(encoding='utf-8')).items() if k in keys}
    plan=validate_plan(data.get('personal'))
    assert len(plan)==25 and 66<=data['hz']<=325
    bankset=(PRESETS,engine.ALL_VOICES,engine.ANIME_VOICES)
    memory=MemoryPrefs(json.dumps(data,allow_nan=False))
    fake=Mock()
    fake.activate.side_effect=blocked
    observed=set()
    mismatches=set()
    overrides=set()
    def check(win, v):
        name=v.name
        s=win.settings
        base=plan[name]
        target=data['targets'].get(name,0)
        auto=bool(data['auto'] and base['target'])
        shift,tone,gain,mix=data['levels'][name]
        if base['level']!=data['levels'][name] or base['target']!=target:
            overrides.add(name)
        actual=(s.voice,s.effect,s.pitch,s.timbre,s.gain,s.amount,s.calibration,s.target,s.eq)
        expected=(v.index,getattr(v,'effect',''),shift/2,tone/2,gain,mix,data['hz'],
                  target if auto else 0,tuple(base['eq']))
        sliders=tuple(slider.value() for slider,label in win.rows)
        if (actual!=expected or sliders!=(target if auto else shift,tone,gain,mix) or
            win.values[name]!=data['levels'][name] or win.heading.text().split('<')[0]!=display(name)):
            mismatches.add(name)
        assert s.delivery==('classic' if s.effect else win.delivery.currentData())
        assert win.mode=='idle' and (win.session is None or not win.session.streams)
        observed.add(name)
    def iteration():
        win=app.Window()
        win.setAttribute(app.Qt.WA_DontShowOnScreen)
        assert win.personal==plan and win.session is None
        assert win.personal_btn.text().endswith('✓')
        check(win, win.presets[win.index])
        assert win.auto.isChecked()==data['auto']
        for tab,voices in enumerate(bankset):
            win.banks.button(tab).click()
            assert win.voice_bank==tab and win.presets==voices
            # Feed the actual Session.configure method without opening a stream.
            session=engine.Session(win.settings)
            win.session=session
            for i,v in enumerate(voices):
                win.profiles.button(i).click()
                assert win.profiles.checkedId()==i and win.index==i
                check(win,v)
                assert session.settings==win.settings and session.chain[1]==win.settings
            win.session=None
            session.close()
        assert observed==set(plan)
        assert win.save()
        saved=json.loads(memory.data)
        assert all(saved[k]==data[k] for k in ('levels','targets','personal','hz','auto'))
        win.close()
        win.deleteLater()
        q.processEvents()
    no_devices=dict(InputStream=blocked,OutputStream=blocked,Stream=blocked,play=blocked,
                    rec=blocked,playrec=blocked,query_devices=blocked,query_hostapis=blocked)
    with patch.multiple(sd,**no_devices), patch.multiple(app,PREFS=memory,
            endpoints=lambda: ([],[]),Routing=lambda *a:fake,Session=blocked,
            capture_defaults=blocked,check_sender=blocked):
        iteration()
        observed.clear()
        iteration()
    print('Verified 25 across 3 tabs, 2 window loads, UI/engine mismatches:',
          len(mismatches),'manual deviations from fitted defaults:',len(overrides))
    assert not mismatches


if __name__=='__main__':
    try:
        verify()
    except Exception as exc:
        import traceback
        print('Saved settings check failed',type(exc).__name__,'line',traceback.extract_tb(exc.__traceback__)[-1].lineno)
        sys.exit(1)

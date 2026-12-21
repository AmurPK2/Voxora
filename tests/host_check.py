"""In-process, offscreen startup check that explicitly forbids microphone use."""
from pathlib import Path
import sys,os,json,traceback
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
out=root/'tests'/'host-result.json'
result=dict(executable=sys.executable,prefix=sys.prefix,paths=sys.path,passed=False)
try:
    import psutil
    result['host']=psutil.Process().exe()
    os.environ['QT_QPA_PLATFORM']='offscreen'
    import app
    app.endpoints = lambda: ([],[])
    from engine import Converter,Settings,BLOCK
    import numpy as np
    app.PREFS=root/'tests/host-check-settings.json'
    app.PREFS.write_text('{"anime": true,"ai":true,"anime_name":"Yomi","auto":true}')
    q=app.QApplication([])
    q.setStyle('Fusion')
    q.setStyleSheet(app.THEME)
    w=app.Window()
    w.setAttribute(app.Qt.WA_DontShowOnScreen)
    w.show()
    q.processEvents()
    assert w.mode=='idle' and w.session is None
    assert w.routing.file.name!='mikrofon-restore.json'
    result['icon_sizes']=[size.width() for size in w.windowIcon().availableSizes()]
    result['title']=w.windowTitle()
    result['voice']=w.settings.voice
    assert result['title']=='Voxora' and 32 in result['icon_sizes']
    if w.has_ai:
        assert w.settings.voice==2100
        c=Converter(w.settings)
    else:
        from effects import Effects
        assert w.settings.effect
        c=Effects(w.settings)
    y=c.render(np.zeros(BLOCK,'f'),w.settings)
    assert np.isfinite(y).all()
    result['pass_vst']=w.has_ai
    if os.getenv('VOXORA_INSTALL_CHECK') == 'all' and not w.has_ai:
        raise RuntimeError('The complete voice pack was not detected.')
    if not os.getenv('VOXORA_INSTALL_CHECK'):
        w.grab().save(str(root/'tests/host-preview.png'))
    w.close()
    app.PREFS.unlink(missing_ok=True)
    result['passed']=True
except BaseException:
    result['error']=traceback.format_exc()
finally:
    if not os.getenv('VOXORA_INSTALL_CHECK') or not result['passed']:
        out.write_text(json.dumps(result,indent=2),encoding='utf-8')
if not result['passed']:sys.exit(1)

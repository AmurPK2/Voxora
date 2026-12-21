"""Borrow only the three Windows capture defaults while the user is live."""
from pathlib import Path
import json
import os
import time
import warnings
from pycaw.pycaw import AudioUtilities as Audio
from pycaw.constants import ERole

SNAPSHOT = Path(__file__).with_name('mikrofon-restore.json')
ROLES = (ERole.eConsole, ERole.eMultimedia, ERole.eCommunications)
PAIRS = (('HitPaw Virtual Audio', 'HitPaw Virtual Audio'),
         ('CABLE Input (', 'CABLE Output ('),
         ('SteelSeries Sonar - Microphone','SteelSeries Sonar - Microphone'))


def capture_defaults():
    enum = Audio.GetDeviceEnumerator()
    return [enum.GetDefaultAudioEndpoint(1, r.value).GetId() for r in ROLES]


def available():
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', UserWarning)
        return {d.FriendlyName: d.id for d in Audio.GetAllDevices(1,1)}


def capture_for(output):
    for playback, capture in PAIRS:
        if playback in output:
            found = [(name,uid) for name,uid in available().items() if capture in name]
            if len(found)==1:
                return found[0]
    raise RuntimeError('No matching virtual microphone found. Try a different output.')


def check_sender(output):
    # Sonar can also be fed by the SteelSeries mixer. Never knowingly send
    # two sources into the virtual microphone when starting a session.
    if 'Sonar - Microphone' not in output:
        return
    from pycaw.pycaw import IAudioSessionControl2
    devices = [d for d in Audio.GetAllDevices(0,1) if d.FriendlyName==output]
    if len(devices)!=1:
        raise RuntimeError('Could not identify a single Sonar output. Select HitPaw.')
    sessions = devices[0].AudioSessionManager.GetSessionEnumerator()
    for i in range(sessions.GetCount()):
        item = sessions.GetSession(i)
        if item.GetState()==1 and item.QueryInterface(IAudioSessionControl2).GetProcessId()!=os.getpid():
            raise RuntimeError('Another app is sending audio to Sonar. Stop it or select HitPaw to avoid hearing both streams.')


def _set(uid, role):
    if not uid.startswith('{0.0.1.'):
        raise ValueError('Invalid microphone ID.')
    try:
        Audio.SetDefaultDevice(uid, [role])
    except Exception:
        if capture_defaults()[role.value] != uid:
            raise


def _matches(ids):
    for _ in range(10):
        if capture_defaults() == ids:
            return True
        time.sleep(.035)
    return False


class Routing:
    def __init__(self, file=SNAPSHOT):
        self.file = file
        self.target = None

    def activate(self, output):
        self.restore()
        name,uid = capture_for(output)
        before = capture_defaults()
        if not uid.startswith('{0.0.1.') or len(before)!=3:
            raise RuntimeError('Could not identify the default microphones.')
        pending = self.file.with_suffix('.tmp')
        pending.write_text(json.dumps(dict(previous=before, target=uid, pid=os.getpid())),encoding='utf-8')
        pending.replace(self.file)
        try:
            for role in ROLES:
                if capture_defaults()[role.value] != uid:
                    _set(uid,role)
            if not _matches([uid]*3):
                raise RuntimeError('Windows could not apply all three default microphone settings.')
            self.target = uid
            return name
        except Exception:
            self.restore()
            raise

    def restore(self):
        self.target = None
        if not self.file.is_file():
            return
        state = json.loads(self.file.read_text(encoding='utf-8'))
        previous, virtual = state['previous'], state['target']
        now = capture_defaults()
        # Respect a manual change made in Windows during a live session.
        desired = [old if actual == virtual else actual for actual,old in zip(now,previous)]
        if now != desired:
            live = set(available().values())
            for role,uid in zip(ROLES,desired):
                if uid in live and capture_defaults()[role.value] != uid:
                    _set(uid,role)
            if not _matches(desired):
                raise RuntimeError('Reconnect your original microphone and try again.')
        self.file.unlink(missing_ok=True)

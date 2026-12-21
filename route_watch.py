"""Read-only Windows route diagnostics while Voxora is sending to a virtual mic.

No audio clients, volume controls, samples, files or logs. Windows capture-session
state describes local device use, not what Discord sends across a network.
"""
from collections import deque
from threading import Event, Thread
from time import monotonic

import comtypes
import psutil
from pycaw.pycaw import (AudioUtilities, IAudioMeterInformation, IAudioSessionControl2,
                         IAudioSessionManager2)


_DISCORD = frozenset(('discord.exe', 'discordptb.exe', 'discordcanary.exe'))
_SCAN = 2.0
_METER = .08
_EMPTY = ('unknown', None, None, 0.)


def _interface(device, kind):
    return device.Activate(kind._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(kind)


def _scan(uid, stop):
    """Keep COM objects in the worker apartment. Never return PIDs or names."""
    enum = AudioUtilities.GetDeviceEnumerator()
    try:
        default_ok = all(enum.GetDefaultAudioEndpoint(1, role).GetId().casefold() == uid
                         for role in (0, 1, 2))
    except Exception:
        default_ok = None
    found = 0
    seen = incomplete = False
    meter = None
    try:
        devices = enum.EnumAudioEndpoints(1, 1)  # active capture endpoints only
        for i in range(devices.GetCount()):
            if stop.is_set():
                break
            try:
                dev = devices.Item(i)
                target = dev.GetId().casefold() == uid
                seen |= target
                sessions = _interface(dev, IAudioSessionManager2).GetSessionEnumerator()
                active = False
                for j in range(sessions.GetCount()):
                    if stop.is_set():
                        break
                    try:
                        session = sessions.GetSession(j)
                        state = session.GetState()
                        if state != 1:
                            incomplete |= state not in (0, 2)
                            continue
                        active = True
                        pid = session.QueryInterface(IAudioSessionControl2).GetProcessId()
                        if not pid:
                            incomplete = True
                        elif psutil.Process(pid).name().casefold() in _DISCORD:
                            found |= 1 if target else 2
                    except Exception:
                        incomplete = True
                if target and active and not stop.is_set():
                    # Meter only an already-active virtual capture endpoint.
                    try:
                        meter = _interface(dev, IAudioMeterInformation)
                    except Exception:
                        pass
            except Exception:
                incomplete = True
    except Exception:
        incomplete = True
    state = ('idle', 'target', 'other', 'both')[found]
    if ((incomplete or not seen) and found != 3) or (not found and default_ok is None):
        state = 'unknown'
    return state, default_ok, meter


class _Watch(Thread):
    """One generation. A stopped worker can never publish into a new watch."""
    def __init__(self, uid):
        super().__init__(name='Voxora route check', daemon=True)
        self.uid = uid
        self.stop_event = Event()
        self.state = _EMPTY

    def run(self):
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except Exception:
            return
        try:
            self._poll()
        finally:
            self.state = _EMPTY
            comtypes.CoUninitialize()

    def _poll(self):
        stop = self.stop_event
        while not stop.is_set():
            try:
                discord, default, meter = _scan(self.uid, stop)
            except Exception:
                discord, default, meter = 'unknown', None, None
            until = monotonic() + _SCAN
            recent = deque(maxlen=6)
            while not stop.is_set() and monotonic() < until:
                peak = None
                if meter is not None:
                    try:
                        level = float(meter.GetPeakValue())
                        if 0 <= level <= 1:
                            recent.append(level)
                            peak = max(recent)
                    except Exception:
                        meter = None
                self.state = discord, default, peak, monotonic()
                remaining = max(0., until - monotonic())
                stop.wait(min(_METER, remaining) if meter is not None else remaining)
            meter = None


class RouteWatch:
    """Start only after Routing.activate. Stop before restoring the prior mic."""
    def __init__(self, uid):
        self.uid = uid.casefold() if isinstance(uid, str) else ''
        self._worker = None

    def start(self):
        if not self.uid or self._worker is not None:
            return
        worker = _Watch(self.uid)
        try:
            worker.start()
        except RuntimeError:
            return
        self._worker = worker

    def stop(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.stop_event.set()  # never join a COM call on the GUI thread

    def _status(self, index):
        worker = self._worker
        snapshot = worker.state if worker else _EMPTY
        expiry = .7 if index == 2 else 2 * _SCAN + .5
        if monotonic() - snapshot[3] > expiry:
            return _EMPTY[index]
        return snapshot[index]

    @property
    def discord(self):
        return self._status(0)

    @property
    def default_ok(self):
        return self._status(1)

    @property
    def peak(self):
        return self._status(2)

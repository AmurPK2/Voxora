"""Run with .venv Python. All audio and COM calls here are fakes."""
from pathlib import Path
from threading import Event
import sys
from time import monotonic, sleep
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import route_watch as rw


def session(pid, active=True):
    s = Mock()
    s.GetState.return_value = int(active)
    s.QueryInterface.return_value.GetProcessId.return_value = pid
    return s


def endpoint(uid, *sessions, meter=None):
    dev = Mock()
    dev.GetId.return_value = uid
    manager = Mock()
    enum = manager.GetSessionEnumerator.return_value
    enum.GetCount.return_value = len(sessions)
    enum.GetSession.side_effect = sessions.__getitem__
    def activate(iid, flags, args):
        assert flags == rw.comtypes.CLSCTX_ALL and args is None
        if iid == rw.IAudioSessionManager2._iid_:
            api = manager
        else:
            assert iid == rw.IAudioMeterInformation._iid_ and uid == 'Virtual'
            if meter is None:
                raise OSError('No meter')
            api = meter
        result = Mock()
        result.QueryInterface.return_value = api
        return result
    dev.Activate.side_effect = activate
    return dev


def fake_enum(*devs):
    enum = Mock()
    enum.GetDefaultAudioEndpoint.return_value.GetId.return_value = 'VIRTUAL'
    devices = enum.EnumAudioEndpoints.return_value
    devices.GetCount.return_value = len(devs)
    devices.Item.side_effect = devs.__getitem__
    return enum


def scan(*devs, defaults=True):
    enum = fake_enum(*devs)
    if defaults is False:
        enum.GetDefaultAudioEndpoint.side_effect = [devs[0],devs[0],devs[1]]
    if defaults is None:
        enum.GetDefaultAudioEndpoint.side_effect = OSError()
    with patch.object(rw.AudioUtilities,'GetDeviceEnumerator',return_value=enum):
        result = rw._scan('virtual',Event())
        enum.EnumAudioEndpoints.assert_called_once_with(1,1)
        return result


def test_scan():
    def identify(pid):
        if pid==9:
            raise PermissionError()
        p=Mock()
        p.name.return_value={1:'DISCORD.exe',2:'DiscordPTB.exe',3:'DiscordCanary.exe',
                             4:'NotDiscord.exe'}[pid]
        return p
    target=endpoint('Virtual')
    talking=endpoint('Virtual',session(1))
    other=endpoint('Physical',session(2))
    meter=Mock()
    with patch.object(rw.psutil,'Process',side_effect=identify):
        assert scan(target, endpoint('Physical',session(1,False)))==('idle', True, None)
        assert target.Activate.call_count == 1
        assert scan(talking)==('target',True,None)
        assert scan(target,other,defaults=False)==('other',False,None)
        assert scan(talking,other)==('both',True,None)
        assert scan(endpoint('Virtual',session(3),meter=meter))==('target',True,meter)
        assert scan(endpoint('Virtual',session(4)))==('idle',True,None)
        assert scan(endpoint('Virtual',session(0)))[0]=='unknown'
        assert scan(endpoint('Virtual',session(9)))[0]=='unknown'
        assert scan()==('unknown',True,None)
        assert scan(talking,defaults=None)==('target',None,None)
        assert scan(target,defaults=None)==('unknown',None,None)
        assert all(a.args[0] == rw.IAudioSessionManager2._iid_ for a in other.Activate.call_args_list)
        assert all(a.args[0] in (rw.IAudioSessionManager2._iid_,rw.IAudioMeterInformation._iid_)
                   for a in talking.Activate.call_args_list)
        faulty=endpoint('Physical')
        faulty.Activate.side_effect=OSError()
        assert scan(target,faulty)[0]=='unknown'


def test_worker():
    blocker=Event()
    started=Event()
    meter=Mock()
    meter.GetPeakValue.return_value=.35
    def scan_stub(uid,stop):
        if not started.is_set():
            started.set()
            blocker.wait(2)
            return 'other',False,None
        return 'target',True,meter
    watch=rw.RouteWatch('VIRTUAL')
    def wait_for(test):
        deadline=monotonic()+2
        while not test():
            assert monotonic()<deadline
            sleep(.005)
    with patch.object(rw.comtypes,'CoInitializeEx') as init, \
            patch.object(rw.comtypes,'CoUninitialize') as release, \
            patch.object(rw,'_scan',side_effect=scan_stub):
        assert watch.discord=='unknown' and watch.default_ok is None and watch.peak is None
        watch.start()
        first=watch._worker
        assert started.wait(2) and first.daemon
        watch.start()
        assert watch._worker is first
        watch.stop()
        assert first.is_alive()
        watch.start()
        second=watch._worker
        blocker.set()
        first.join(2)
        wait_for(lambda: watch.peak==.35)
        assert watch.discord=='target' and watch.default_ok
        meter.GetPeakValue.side_effect=OSError()
        wait_for(lambda: watch.peak is None)
        assert watch.discord=='target'
        watch.stop()
        watch.stop()
        second.join(2)
        assert not second.is_alive() and not first.is_alive()
        assert init.call_count==release.call_count==2
        assert watch.discord=='unknown' and watch.default_ok is None and watch.peak is None


if __name__=='__main__':
    test_scan()
    test_worker()
    print('RouteWatch PASS · 5 states, 3 Windows roles, optional meter, error handling, stop and restart')

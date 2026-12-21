"""Small setup worker for the bundled Python. No settings or audio capture."""
import os
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]


def emit(kind, text):
    print(str(kind) + '\t' + ' '.join(str(text).split())[:350], flush=True)


def progress(start, end):
    def update(label, value):
        emit(start + int((end-start)*max(0, min(value,100))/100), label)
    return update


def check_app(root, all_voices):
    # Start our own host offscreen in a separate process. Exercise VST or DSP,
    # Qt, icon and imports using dummy devices and separate test preferences.
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen',
               VOXORA_INSTALL_CHECK='all' if all_voices else 'effects')
    try:
        test = subprocess.run([str(root / 'Voxora.exe'), '--self-test'],
                              cwd=root, env=env, timeout=90, check=False,
                              stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise RuntimeError('Startup test timed out. Close other copies of Voxora, then retry.') from None
    if test.returncode != 0:
        raise RuntimeError('Startup test failed. See tests\\host-result.json in the installation folder.')


def install(root, all_voices, cancelled):
    from scripts import runtime, virtual_mic
    boundary = 45 if all_voices else 91
    runtime.install(root, progress(8, boundary), cancelled)
    if cancelled():
        return
    if all_voices:
        from scripts import download_voices
        emit(boundary, 'Preparing the 16 local AI voices')
        download_voices.install(root, progress(boundary, 93), cancelled)
    if cancelled():
        return
    emit(94, 'Testing Voxora with the microphone off')
    check_app(root, all_voices)
    if cancelled():
        return
    try:
        route = virtual_mic.detect()
    except Exception:
        route = ''
    emit('route', route)
    emit(99, 'Finishing setup')


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ('all', 'effects', 'driver'):
        return 2
    cancelled = threading.Event()
    def listen():
        # Only the parent setup UI can request cancellation over this pipe.
        try:
            os.read(0, 1)
        except OSError:
            return
        cancelled.set()
    try:
        if sys.argv[1] == 'driver':
            from scripts.virtual_mic import setup
            emit('driver', setup())
            return 0
        threading.Thread(target=listen, daemon=True).start()
        install(ROOT, sys.argv[1] == 'all', cancelled.is_set)
        return 2 if cancelled.is_set() else 0
    except Exception as exc:
        if cancelled.is_set():
            return 2
        emit('error', str(exc) or 'Setup could not complete this step.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

"""Exercise a fresh Effects-only installation with no real audio or preferences."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import sounddevice as sd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog
import app
from effects import PRESETS
from my_voice import MyVoice


def devices():
    return [dict(name="USB Microphone", index=1, default_samplerate=48000,
                 max_input_channels=1)], [
        dict(name="CABLE Input (VB-Audio Virtual Cable)", index=2,
             default_samplerate=48000, max_output_channels=2),
        dict(name="Studio Headphones", index=3,
             default_samplerate=48000, max_output_channels=2)]


def check_controls(window):
    assert window.mode == "idle" and window.session is None
    assert not window.ai and not window.anime and window.banks.checkedId() == 0
    assert not window.banks.button(1).isEnabled()
    assert not window.banks.button(2).isEnabled()
    assert window.banks.button(3).isEnabled()
    assert window.personal_btn.isEnabled() and window.demo.isEnabled()
    assert not window.samples.isEnabled()
    assert window.fast_send.isChecked()
    assert window.action.isEnabled()


def main():
    q = QApplication([])
    assert q.platformName() == "offscreen"
    q.setStyle("Fusion")
    q.setStyleSheet(app.THEME)
    blocked = Mock(side_effect=AssertionError("Unexpected device, audio or routing access"))
    devices_off = dict.fromkeys(("InputStream", "OutputStream", "Stream", "play",
                                 "rec", "playrec", "query_devices", "query_hostapis"), blocked)
    route = Mock(target=None, activate=blocked)
    with TemporaryDirectory(dir=ROOT / "tests") as temp:
        # Exercise the same fresh-start logic as a regular installation.
        # Both the working profile and any settings saved on close stay isolated.
        base = Path(temp)
        prefs = base / "valg.json"
        with patch.multiple(sd, **devices_off), patch.multiple(
                app, ROOT=base, PREFS=prefs, ai_installed=lambda: False,
                Routing=lambda *args: route, Session=blocked, endpoints=devices,
                capture_defaults=blocked, check_sender=blocked):
            assert not prefs.exists()
            window = app.Window()
            window.setAttribute(Qt.WA_DontShowOnScreen)
            window.show()
            q.processEvents()
            check_controls(window)
            assert len(window.presets) == len(PRESETS) == 9
            for index, preset in enumerate(PRESETS):
                window.cards[index].click()
                assert window.settings.effect == preset.effect
            dialog = MyVoice(window)
            assert dialog.session is None and dialog.record.isEnabled()
            assert [dialog.selector.itemData(i) for i in range(dialog.selector.count())] == [
                preset.name for preset in PRESETS]
            dialog.reject()
            with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")) as picker:
                window.demo.click()
                picker.assert_called_once()
            window.banks.button(3).click()
            assert window.board_visible and window.pad_output is None
            window.banks.button(0).click()
            window.stop()
            check_controls(window)
            window.close()
            q.processEvents()
            blocked.assert_not_called()
    print("PASS clean startup, nine Effects, AI unavailable, My voice, Preview, Fast send, no streams")


if __name__ == "__main__":
    main()

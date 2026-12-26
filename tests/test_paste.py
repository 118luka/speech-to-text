import ctypes
import sys
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from stt import DesktopApp, WindowsInput, send_paste_shortcut
from stt_qt import Backend


class PasteTargetTests(TestCase):
    def test_stopping_uses_the_current_external_field_or_keeps_the_start_target(self):
        start_target = (123, 456)
        stop_target = (123, 789)
        for focused, expected in ((stop_target, stop_target), (None, start_target)):
            with self.subTest(focused=focused):
                backend = SimpleNamespace(
                    recording=True,
                    _update_status={},
                    _paste_target=start_target,
                    _recording_event=Mock(),
                    _microphone_watch_token=0,
                    _restore_recording_controls=Mock(),
                    recordingChanged=Mock(),
                    modeChanged=Mock(),
                    stateChanged=Mock(),
                    _transcribe=Mock(),
                )
                with patch("stt_qt.foreground_paste_target", return_value=focused), patch("stt_qt.threading.Thread"):
                    Backend.toggle(backend)
                self.assertEqual(backend._paste_target, expected)


@skipUnless(sys.platform == "win32", "Windows keyboard input")
class PasteTests(TestCase):
    def setUp(self):
        logs = patch("stt.logger")
        self.addCleanup(logs.stop)
        logs.start()
        windows = patch("stt.ctypes.WinDLL")
        self.addCleanup(windows.stop)
        self.user32 = windows.start().return_value
        self.user32.GetAsyncKeyState.return_value = 0
        self.user32.SendInput.return_value = 4
        self.target = (123, 456)

    def test_waits_for_the_hotkey_then_sends_a_single_native_batch(self):
        self.user32.GetAsyncKeyState.side_effect = [0x8000] + [0] * 7
        with patch("stt.foreground_paste_target", return_value=self.target), patch("stt.time.sleep") as sleep:
            self.assertTrue(send_paste_shortcut(self.target))

        sleep.assert_called_once()
        self.user32.SendInput.assert_called_once()
        count, events, size = self.user32.SendInput.call_args.args
        self.assertEqual(count, 4)
        self.assertEqual(size, 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        self.assertEqual(size, ctypes.sizeof(WindowsInput))
        self.assertEqual([(event.data.keyboard.wVk, event.data.keyboard.dwFlags) for event in events],
                         [(0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2)])

    def test_focus_change_leaves_the_transcript_in_the_clipboard(self):
        with patch("stt.foreground_paste_target", return_value=(123, 789)), patch("stt.time.sleep"):
            with patch.object(DesktopApp, "copy_only") as copy:
                self.assertFalse(DesktopApp.copy_and_paste("Diktat", target=self.target))
        copy.assert_called_once_with("Diktat")
        self.user32.SendInput.assert_not_called()

    def test_reports_blocked_input_and_releases_keys_after_partial_input(self):
        self.user32.SendInput.side_effect = [0, 2, 2]
        with patch("stt.foreground_paste_target", return_value=self.target):
            self.assertFalse(send_paste_shortcut(self.target))
            self.assertFalse(send_paste_shortcut(self.target))

        count, releases, _ = self.user32.SendInput.call_args.args
        self.assertEqual(count, 2)
        self.assertEqual([(event.data.keyboard.wVk, event.data.keyboard.dwFlags) for event in releases],
                         [(0x56, 2), (0x11, 2)])

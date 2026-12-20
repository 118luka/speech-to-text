"""macOS behavior that should not depend on microphone permissions in tests."""
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from stt import DesktopApp, Recorder


class MacOSIntegrationTests(unittest.TestCase):
    def test_denied_accessibility_keeps_text_in_clipboard(self):
        app_services = SimpleNamespace(AXIsProcessTrusted=lambda: False)
        with patch('stt.sys.platform', 'darwin'), patch.dict(sys.modules, {'ApplicationServices': app_services}), \
             patch.object(DesktopApp, 'copy_only') as copy:
            self.assertFalse(DesktopApp.copy_and_paste('Hallo'))
        copy.assert_called_once_with('Hallo')

    def test_successful_paste_posts_command_v(self):
        from unittest.mock import Mock
        events = []
        quartz = SimpleNamespace(
            CGEventCreateKeyboardEvent=lambda source, key, down: (key, down),
            CGEventSetFlags=lambda event, flags: None,
            CGEventPost=lambda tap, event: events.append(event),
            kCGEventFlagMaskCommand=1, kCGHIDEventTap=0,
        )
        app_services = SimpleNamespace(AXIsProcessTrusted=lambda: True)
        with patch('stt.sys.platform', 'darwin'), \
             patch.dict(sys.modules, {'ApplicationServices': app_services, 'Quartz': quartz}), \
             patch.object(DesktopApp, 'copy_only'), patch('stt.time.sleep'):
            self.assertTrue(DesktopApp.copy_and_paste('Hallo'))
        self.assertEqual(events, [(9, True), (9, False)])

    def test_unsupported_16khz_format_uses_native_device_rate(self):
        import sounddevice as sd
        recorder = Recorder()
        sentinel = object()
        info = {'default_samplerate': 48000, 'max_input_channels': 2}
        with patch('stt.sys.platform', 'darwin'), \
             patch.object(sd, 'InputStream', side_effect=[sd.PortAudioError('unsupported', -9997), sentinel]) as stream, \
             patch.object(sd, 'query_devices', return_value=info):
            self.assertIs(recorder._open_stream(), sentinel)
        self.assertEqual(stream.call_args.kwargs['samplerate'], 48000)
        self.assertEqual(stream.call_args.kwargs['channels'], 2)
        self.assertIsNotNone(recorder._resampler)


if __name__ == '__main__':
    unittest.main()

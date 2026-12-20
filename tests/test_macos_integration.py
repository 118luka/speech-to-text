"""macOS behavior that should not depend on microphone permissions in tests."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from stt import DesktopApp, Recorder


class MacOSIntegrationTests(unittest.TestCase):
    def test_denied_automation_keeps_text_in_clipboard(self):
        with patch('stt.sys.platform', 'darwin'), \
             patch.object(DesktopApp, 'copy_only') as copy, \
             patch('stt.time.sleep'), \
             patch('stt.subprocess.run', return_value=SimpleNamespace(returncode=1)):
            self.assertFalse(DesktopApp.copy_and_paste('Hallo'))
        copy.assert_called_once_with('Hallo')

    def test_successful_automation_reports_paste(self):
        with patch('stt.sys.platform', 'darwin'), \
             patch.object(DesktopApp, 'copy_only'), \
             patch('stt.time.sleep'), \
             patch('stt.subprocess.run', return_value=SimpleNamespace(returncode=0)):
            self.assertTrue(DesktopApp.copy_and_paste('Hallo'))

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

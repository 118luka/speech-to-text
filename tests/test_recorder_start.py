import sys
import tempfile
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from stt import Recorder


class PortAudioError(Exception):
    pass


class RecorderStartTests(TestCase):
    def test_saving_releases_recorder_frames_without_disrupting_live_reader(self):
        recorder = Recorder()
        recorder.frames = [np.array([[0.5], [-0.5]], dtype=np.float32),
                           np.array([[1.0]], dtype=np.float32)]
        live_frames = recorder.frames
        with tempfile.TemporaryDirectory() as folder, patch("stt.ROOT", Path(folder)):
            path = recorder.stop_to_file()
            with wave.open(str(path), "rb") as recording:
                self.assertEqual(recording.getnframes(), 3)
                self.assertEqual(recording.readframes(3), np.array([16383, -16383, 32767], dtype=np.int16).tobytes())
        self.assertEqual(recorder.frames, [])
        self.assertEqual(len(live_frames), 2)
        self.assertEqual(recorder.duration, 3 / 16000)

    def test_prepare_opens_inactive_stream_and_first_start_reuses_it(self):
        stream = Mock(active=True)
        device = SimpleNamespace(InputStream=Mock(return_value=stream), PortAudioError=PortAudioError)
        with patch.dict(sys.modules, {"sounddevice": device}):
            recorder = Recorder()
            recorder.prepare()
            recorder.prepare()
            device.InputStream.assert_called_once()
            stream.start.assert_not_called()
            self.assertEqual(recorder.frames, [])
            recorder.start()
            device.InputStream.assert_called_once()
            stream.start.assert_called_once()
            recorder.stop()
            stream.close.assert_called_once()
            self.assertIsNone(recorder.stream)

    def test_disconnected_prepared_microphone_is_reopened(self):
        disconnected = Mock()
        disconnected.start.side_effect = PortAudioError()
        replacement = Mock()
        device = SimpleNamespace(
            InputStream=Mock(side_effect=[disconnected, replacement]),
            PortAudioError=PortAudioError,
        )
        with patch.dict(sys.modules, {"sounddevice": device}):
            recorder = Recorder()
            recorder.prepare()
            recorder.start()
            disconnected.close.assert_called_once()
            replacement.start.assert_called_once()
            recorder.close()
            replacement.close.assert_called_once()

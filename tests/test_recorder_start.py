import sys
import tempfile
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from stt import ExclusiveMicrophoneError, Recorder


class PortAudioError(Exception):
    pass


class RecorderStartTests(TestCase):
    def exclusive_device(self, **overrides):
        device = SimpleNamespace(
            InputStream=Mock(return_value=Mock(active=True)),
            query_hostapis=Mock(return_value=[{"name": "Windows WASAPI", "default_input_device": 7}]),
            WasapiSettings=Mock(),
            PortAudioError=PortAudioError,
        )
        vars(device).update(overrides)
        return device

    def test_exclusive_start_releases_shared_stream_and_reserves_wasapi_device(self):
        shared = Mock()
        exclusive = Mock(active=True)
        device = self.exclusive_device(InputStream=Mock(side_effect=[shared, exclusive]))
        with patch.dict(sys.modules, {"sounddevice": device}):
            recorder = Recorder()
            recorder.prepare()
            recorder.start(exclusive=True)
            shared.close.assert_called_once()
            device.WasapiSettings.assert_called_once_with(exclusive=True)
            options = device.InputStream.call_args.kwargs
            self.assertEqual(options["device"], 7)
            self.assertIs(options["extra_settings"], device.WasapiSettings.return_value)
            self.assertTrue(recorder.is_active())
            recorder.stop()
            exclusive.close.assert_called_once()
            self.assertFalse(recorder.is_active())

    def test_exclusive_start_failure_releases_stream_without_shared_fallback(self):
        device = self.exclusive_device()
        stream = device.InputStream.return_value
        stream.start.side_effect = PortAudioError("Device busy")
        with patch.dict(sys.modules, {"sounddevice": device}):
            recorder = Recorder()
            with self.assertRaises(ExclusiveMicrophoneError):
                recorder.start(exclusive=True)
            device.InputStream.assert_called_once()
            stream.close.assert_called_once()
            self.assertIsNone(recorder.stream)

    def test_exclusive_native_stereo_is_saved_as_16_khz_mono(self):
        device = self.exclusive_device(
            InputStream=Mock(side_effect=[
                PortAudioError("Unsupported rate", -9997),
                PortAudioError("Unsupported channels", -9998),
                Mock(active=True),
            ]),
            query_devices=Mock(return_value={"default_samplerate": 48000, "max_input_channels": 2}),
        )
        with tempfile.TemporaryDirectory() as folder, patch("stt.ROOT", Path(folder)):
            with patch.dict(sys.modules, {"sounddevice": device}):
                recorder = Recorder()
                recorder.start(exclusive=True)
                options = device.InputStream.call_args.kwargs
                self.assertEqual((options["samplerate"], options["channels"]), (48000, 2))
                data = np.tile(np.array([[0.5, 0.25]], dtype=np.float32), (4800, 1))
                options["callback"](data, len(data), None, None)
                path = recorder.stop_to_file()
            with wave.open(str(path), "rb") as recording:
                self.assertEqual((recording.getframerate(), recording.getnchannels()), (16000, 1))
                self.assertEqual(recording.getnframes(), 1600)
                samples = np.frombuffer(recording.readframes(1600), dtype="<i2")
                self.assertAlmostEqual(float(np.mean(samples[100:-100])) / 32767, 0.375, places=3)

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

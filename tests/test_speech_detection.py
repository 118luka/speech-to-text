from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

from speech_detection import SAMPLE_RATE, prepare_speech
from stt_qt import Backend, NoSpeechDetected


class SpeechDetectionTests(unittest.TestCase):
    def test_silence_never_reaches_either_transcription_engine(self):
        backend = SimpleNamespace(_groq=Mock())
        with TemporaryDirectory() as folder:
            recording = Path(folder) / "silent.wav"
            with wave.open(str(recording), "wb") as target:
                target.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
                target.writeframes(bytes(SAMPLE_RATE * 2))
            with patch("stt_qt.load_whisper_model") as load_whisper:
                for source in ("Groq (schnell & genau)", "Lokal (Whisper)"):
                    with self.subTest(source=source), self.assertRaises(NoSpeechDetected):
                        Backend._transcribe_audio(backend, recording, source)
                load_whisper.assert_not_called()
            backend._groq.assert_not_called()

    def test_filter_preserves_the_original_for_history_retries(self):
        with TemporaryDirectory() as folder:
            recording = Path(folder) / "original.wav"
            prepared = Path(folder) / "speech.wav"
            pcm = b"\x01\x00" * 4 + b"\x00\x00" * 4 + b"\x02\x00" * 4
            with wave.open(str(recording), "wb") as target:
                target.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
                target.writeframes(pcm)
            original = recording.read_bytes()
            with patch("speech_detection._speech_ranges", return_value=iter([(0, 4), (8, 12)])):
                self.assertEqual(prepare_speech(recording, prepared), prepared)
            with wave.open(str(prepared), "rb") as result:
                self.assertEqual(result.readframes(result.getnframes()), pcm[:8] + pcm[-8:])
            self.assertEqual(recording.read_bytes(), original)

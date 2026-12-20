import json
from pathlib import Path
from threading import Event
from unittest import TestCase
from unittest.mock import MagicMock, patch
import wave

import numpy as np

from groq_dictation import GROQ_TURBO_MODEL, GroqClient, GroqUnavailable, Transcript
from live_dictation import LiveDictation


class FixtureDetector:
    """Treats each supplied audio batch as a completed speech range."""

    def __init__(self):
        self.offset = 0
        self.start = None

    def feed(self, pcm, *, final=False):
        if pcm:
            start = self.offset
            self.offset += len(pcm) // 2
            yield start, self.offset


class LiveDictationTests(TestCase):
    def test_discards_old_silence_and_preserves_speech_padding(self):
        processed = Event()
        calls = []

        class Detector:
            def __init__(self):
                self.offset = 0
                self.start = None

            def feed(self, pcm, *, final=False):
                start = self.offset
                self.offset += len(pcm) // 2
                if pcm and any(pcm):
                    yield max(0, start - 2), self.offset
                elif pcm:
                    processed.set()

        def transcribe(audio, previous, cancelled):
            with wave.open(str(audio), "rb") as recording:
                calls.append(recording.readframes(recording.getnframes()))
            return "Sprache"

        frames = [bytes(200)]
        with patch("live_dictation.SpeechRanges", Detector), patch("live_dictation.PADDING_SAMPLES", 2):
            task = LiveDictation(frames, transcribe)
            self.addCleanup(task.cancel)
            self.assertTrue(processed.wait(2))
            frames.append(b"\x01\x00" * 3)
            self.assertEqual(task.finish(), "Sprache")
        self.assertEqual(calls, [bytes(4) + b"\x01\x00" * 3])

    def test_sends_long_part_before_stop_and_keeps_tail_in_order(self):
        submitted = Event()
        calls = []

        def transcribe(audio, previous, cancelled):
            with wave.open(str(audio), "rb") as stream:
                calls.append((stream.getnframes(), previous))
            submitted.set()
            return "Eins" if len(calls) == 1 else "Zwei"

        frames = [np.zeros(12, dtype=np.float32)]
        with patch("live_dictation.SpeechRanges", FixtureDetector), patch("live_dictation.TARGET_SPEECH_FRAMES", 10):
            task = LiveDictation(frames, transcribe)
            self.addCleanup(task.cancel)
            self.assertTrue(submitted.wait(2))
            frames.append(np.zeros(4, dtype=np.float32))
            self.assertEqual(task.finish(), "Eins Zwei")
        self.assertEqual(calls, [(12, ""), (4, "Eins")])

    def test_short_dictation_sends_one_request_on_stop(self):
        calls = []

        def transcribe(audio, previous, cancelled):
            calls.append(previous)
            return "Ein kurzer Satz."

        with patch("live_dictation.SpeechRanges", FixtureDetector):
            task = LiveDictation([np.ones(8, dtype=np.float32)], transcribe)
            self.addCleanup(task.cancel)
            self.assertEqual(task.finish(), "Ein kurzer Satz.")
        self.assertEqual(calls, [""])

    def test_cancel_discards_in_flight_result_and_unsent_tail(self):
        started = Event()
        release = Event()
        calls = []

        def transcribe(audio, previous, cancelled):
            calls.append(previous)
            started.set()
            release.wait(2)
            return "Darf nicht eingefügt werden."

        frames = [np.ones(12, dtype=np.float32)]
        with patch("live_dictation.SpeechRanges", FixtureDetector), patch("live_dictation.TARGET_SPEECH_FRAMES", 10):
            task = LiveDictation(frames, transcribe)
            self.addCleanup(task.cancel)
            self.assertTrue(started.wait(2))
            frames.append(np.ones(6, dtype=np.float32))
            task.cancel()
            release.set()
            self.assertEqual(task.finish(), "")
        self.assertEqual(len(calls), 1)


class ContextCorrectionTests(TestCase):
    def test_transcription_defaults_to_large_v3_and_allows_turbo(self):
        connection = MagicMock()
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"text": "Deutsch."}'
        with patch("groq_dictation.http.client.HTTPSConnection", return_value=connection):
            with patch("groq_dictation._audio_payload", return_value=(b"audio", "wav")):
                client = GroqClient()
                for options, model in (({}, "whisper-large-v3"), ({"model": GROQ_TURBO_MODEL}, GROQ_TURBO_MODEL)):
                    with self.subTest(model=model):
                        self.assertEqual(client.transcribe(Path("test.wav"), "test", "", **options).text, "Deutsch.")
                        body = connection.request.call_args.args[2]
                        self.assertIn(b'name="model"\r\n\r\n' + model.encode() + b"\r\n", body)
                        self.assertIn(b'name="language"\r\n\r\nde\r\n', body)

    def test_rate_limit_cooldown_does_not_consume_audio_requests(self):
        client = GroqClient()
        connection = MagicMock()
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 429
        response.will_close = False
        response.getheader.return_value = "20"
        response.read.return_value = b"{}"
        with patch("groq_dictation.http.client.HTTPSConnection", return_value=connection):
            with self.assertRaises(GroqUnavailable):
                client._request("/chat/completions", "test", body={})
            with self.assertRaises(GroqUnavailable):
                client._request("/chat/completions", "test", body={})
            self.assertEqual(connection.request.call_count, 1)

            response.status = 200
            self.assertEqual(client._request("/audio/transcriptions", "test", body={}), {})
            self.assertEqual(connection.request.call_count, 2)

    def test_confident_ordinary_sentence_bypasses_text_api(self):
        client = GroqClient()
        text = "Die Datei liegt im Downloads-Ordner."
        with patch.object(client, "_request") as request:
            self.assertEqual(client.correct(Transcript(text), "test"), text)
        request.assert_not_called()

    def test_corrects_suspicious_compound_without_touching_other_text(self):
        client = GroqClient()
        text = "Bitte öffne den Downloads-Adler. Das ist Rechnung 25."
        edits = {"edits": [
            {"original": "Downloads-Adler", "ersatz": "Downloads-Ordner"},
            {"original": "Rechnung", "ersatz": "Bestellung"},
            {"original": "25", "ersatz": "26"},
        ]}
        response = {"choices": [{"message": {"content": json.dumps(edits)}}]}
        with patch.object(client, "_request", return_value=response):
            self.assertEqual(
                client.correct(Transcript(text), "test"),
                "Bitte öffne den Downloads-Ordner. Das ist Rechnung 25.",
            )

    def test_failed_or_slow_correction_preserves_the_original(self):
        client = GroqClient()
        text = Transcript("Die Datei liegt im Downloads-Adler.")
        with patch.object(client, "_request", side_effect=GroqUnavailable):
            self.assertEqual(client.correct(text, "test"), text.text)

        release = Event()
        with patch.object(client, "_request", side_effect=lambda *args, **kwargs: release.wait(2)):
            try:
                with patch("groq_dictation.CORRECTION_SECONDS", 0.02):
                    self.assertEqual(client.correct(text, "test"), text.text)
            finally:
                release.set()

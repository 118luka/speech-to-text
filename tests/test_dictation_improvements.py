import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from dictation_cleanup import resolve_self_corrections
from groq_dictation import GROQ_DEFAULT_MODEL, GROQ_TURBO_MODEL, GroqParts, GroqUnavailable
from stt import DesktopApp
from stt_qt import Backend


class SelfCorrectionTests(TestCase):
    def test_explicit_corrections_replace_the_retracted_item(self):
        examples = (
            ("Treffen am Dienstag, nein, am Mittwoch.", "Treffen am Mittwoch."),
            ("Treffen am Dienstag. Nein, am Mittwoch.", "Treffen am Mittwoch."),
            ("Es kostet 15 Euro, ich meine 20 Euro.", "Es kostet 20 Euro."),
            ("Schick es an Max, nein, an Lisa.", "Schick es an Lisa."),
        )
        for original, expected in examples:
            with self.subTest(original=original):
                self.assertEqual(resolve_self_corrections(original), expected)

    def test_ambiguous_alternatives_and_a_regular_no_are_preserved(self):
        for text in ("Treffen am Dienstag, nein, Mittwoch oder Donnerstag.", "Nein, das meine ich ernst."):
            self.assertEqual(resolve_self_corrections(text), text)


class GroqPartsTests(TestCase):
    def test_retry_reuses_only_parts_from_the_selected_model(self):
        completed = [{"sha256": "digest", "text": "Teiltranskript"}]
        for saved_model, selected_model, expected in (
            (None, GROQ_TURBO_MODEL, completed),
            (None, GROQ_DEFAULT_MODEL, []),
            (GROQ_DEFAULT_MODEL, GROQ_DEFAULT_MODEL, completed),
            (GROQ_DEFAULT_MODEL, GROQ_TURBO_MODEL, []),
        ):
            with self.subTest(saved_model=saved_model, selected_model=selected_model):
                entry = {"groq_parts": completed, "status": "fehlgeschlagen"}
                if saved_model is not None:
                    entry["groq_model"] = saved_model
                backend = Mock(settings={"history": [entry]})
                backend._clean.side_effect = lambda text: text
                backend._transcribe_audio.return_value = "Neues Transkript"

                Backend._retry_audio(backend, 0, Path("test.wav"), "Groq (schnell & genau)", selected_model)

                parts = backend._transcribe_audio.call_args.kwargs["parts"]
                self.assertEqual(parts.model, selected_model)
                self.assertEqual(parts.completed, expected)
                self.assertEqual(entry, {"text": "Neues Transkript", "status": "fertig"})

    def test_only_failed_part_is_retried_and_checked_parts_can_be_reused(self):
        notice = Mock()
        cancelled = lambda: False
        with TemporaryDirectory() as folder:
            first = Path(folder) / "first.wav"
            second = Path(folder) / "second.wav"
            first.write_bytes(b"One")
            second.write_bytes(b"Two")
            checkpoint = GroqParts()
            self.assertEqual(checkpoint.submit(first, lambda: "Eins", notice, cancelled), "Eins")
            failed = Mock(side_effect=GroqUnavailable())
            with self.assertRaisesRegex(GroqUnavailable, "nach 2 Versuchen"):
                checkpoint.submit(second, failed, notice, cancelled)
            self.assertEqual(failed.call_count, 2)
            self.assertEqual([call.args[0] for call in notice.call_args_list], ["Abschnitt 2 · erneuter Versuch", ""])

            resume = GroqParts(checkpoint.completed)
            reuse = Mock()
            self.assertEqual(resume.submit(first, reuse, notice, cancelled), "Eins")
            reuse.assert_not_called()
            retry = Mock(side_effect=[GroqUnavailable(), "Zwei"])
            self.assertEqual(resume.submit(second, retry, notice, cancelled), "Zwei")
            self.assertEqual(retry.call_count, 2)


class AudioRetentionTests(TestCase):
    def test_only_expired_application_audio_is_pruned(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            recordings = root / "recordings"
            recordings.mkdir()
            for name, days in (("stt-1.wav", 9), ("stt-2.wav", 2), ("stt-3.wav", .5), ("eigene-datei.wav", 40)):
                path = recordings / name
                path.touch()
                timestamp = time.time() - days * 86_400
                os.utime(path, (timestamp, timestamp))
            working_copy = root / "last_recording.wav"
            working_copy.touch()
            timestamp = time.time() - 8 * 86_400
            os.utime(working_copy, (timestamp, timestamp))
            with patch("stt.ROOT", root), patch("stt.DATA_ROOT", root), patch("stt.RECORDINGS", recordings):
                self.assertTrue(DesktopApp.prune_audio_archive())
                self.assertFalse(working_copy.exists())
                self.assertEqual({path.name for path in recordings.iterdir()}, {"stt-2.wav", "stt-3.wav", "eigene-datei.wav"})
                self.assertTrue(DesktopApp.prune_audio_archive(1))
                self.assertEqual({path.name for path in recordings.iterdir()}, {"stt-3.wav", "eigene-datei.wav"})


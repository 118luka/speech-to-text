"""Schnelle, reproduzierbare Tests für das Lernen aus Textkorrekturen."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from stt_qt import Backend


class CorrectionLearningTests(unittest.TestCase):
    def test_empty_value_pattern_falls_back_to_text_pattern(self):
        class Control:
            def GetPattern(self, pattern_id):
                if pattern_id == "value":
                    return SimpleNamespace(Value="")
                return SimpleNamespace(DocumentRange=SimpleNamespace(GetText=lambda _limit: "Asai ist fertig."))

        fake_automation = SimpleNamespace(
            PatternId=SimpleNamespace(ValuePattern="value", TextPattern="text"),
            GetFocusedControl=lambda: Control(),
        )
        with patch.dict("sys.modules", {"uiautomation": fake_automation}):
            self.assertEqual(Backend._focused_text(), "Asai ist fertig.")

    def test_single_letter_correction_becomes_a_complete_word_rule(self):
        before = "Bitte bestelle eine Asai Bowl."
        after = "Bitte bestelle eine Acai Bowl."
        self.assertEqual(Backend._find_correction(before, after, "Bitte bestelle eine Asai Bowl."), ("Asai", "Acai"))

    def test_whitespace_changes_do_not_hide_a_word_correction(self):
        before = "Notiz:\nAsai ist fertig."
        after = "Notiz:\nAcai ist fertig."
        self.assertEqual(Backend._find_correction(before, after, "Asai ist fertig."), ("Asai", "Acai"))

    def test_inserted_letter_becomes_a_complete_word_rule(self):
        before = "Die Marke heißt Acai."
        after = "Die Marke heißt Acaí."
        self.assertEqual(Backend._find_correction(before, after, "Die Marke heißt Acai."), ("Acai", "Acaí"))

    def test_change_outside_the_dictation_is_ignored(self):
        before = "Titel: Notiz\nAsai ist fertig."
        after = "Neuer Titel: Notiz\nAsai ist fertig."
        self.assertIsNone(Backend._find_correction(before, after, "Asai ist fertig."))

    def test_history_appends_older_entries_in_groups_of_three(self):
        rows = [{"text": f"{'Testordner' if index % 2 == 0 else 'Anderes'} {index}"} for index in range(8)]
        backend = SimpleNamespace(settings={"history": rows})
        backend._history_matches = lambda: Backend._history_matches(backend)
        backend._history_rows = Backend._history_rows
        indices = lambda page: [entry["historyIndex"] for entry in page]
        Backend.reset_history(backend)
        self.assertEqual(indices(Backend.history(backend)), [0, 1, 2])
        self.assertEqual(Backend.hidden_history_count(backend), 5)
        self.assertEqual(indices(Backend.load_more_history(backend)), [3, 4, 5])
        self.assertEqual(indices(Backend.load_more_history(backend)), [6, 7])
        self.assertEqual(Backend.load_more_history(backend), [])
        self.assertEqual(Backend.hidden_history_count(backend), 0)

        Backend.search_history(backend, "TESTordner")
        self.assertEqual(indices(Backend.history(backend)), [0, 2, 4])
        self.assertEqual(indices(Backend.load_more_history(backend)), [6])
        Backend.search_history(backend, "unbekannt")
        self.assertEqual(Backend.history(backend), [])
        Backend.reset_history(backend)
        self.assertEqual(indices(Backend.history(backend)), [0, 1, 2])


if __name__ == "__main__":
    unittest.main()

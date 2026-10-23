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

    def test_history_is_paginated_in_tens(self):
        emitted = []
        backend = SimpleNamespace(
            settings={"history": [{"text": str(index)} for index in range(23)]},
            _history_visible_count=10,
            historyChanged=SimpleNamespace(emit=lambda: emitted.append(True)),
        )
        self.assertEqual(len(Backend.history(backend)), 10)
        self.assertTrue(Backend.history_has_more(backend))
        self.assertEqual(Backend.hidden_history_count(backend), 13)

        Backend.load_more_history(backend)
        self.assertEqual(len(Backend.history(backend)), 20)
        self.assertEqual(Backend.hidden_history_count(backend), 3)
        self.assertEqual(emitted, [True])


if __name__ == "__main__":
    unittest.main()

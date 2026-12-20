"""Recording, persistence and matching for multiple macOS shortcuts."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('STT_DATA_DIR', tempfile.mkdtemp(prefix='stt-shortcuts-'))

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget

from macos_shortcuts import MacShortcutDispatcher, shortcut_from_event, valid_shortcuts
from stt_qt import Backend


@unittest.skipUnless(sys.platform == "darwin", "macOS shortcuts")
class ShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_records_physical_key_and_macos_modifier_mapping(self):
        modifiers = Qt.KeyboardModifier.ControlModifier.value | Qt.KeyboardModifier.ShiftModifier.value
        self.assertEqual(shortcut_from_event(Qt.Key.Key_A.value, modifiers, 0), ('<shift>+<cmd>+<0>', 'Shift + ⌘ + A'))
        self.assertEqual(shortcut_from_event(Qt.Key.Key_Space.value, Qt.KeyboardModifier.MetaModifier.value, 49), ('<ctrl>+<49>', 'Ctrl + Leertaste'))
        self.assertIsNone(shortcut_from_event(Qt.Key.Key_Control.value, modifiers, 55))
        with self.assertRaises(ValueError):
            shortcut_from_event(Qt.Key.Key_A.value, 0, 0)
        self.assertEqual(shortcut_from_event(Qt.Key.Key_F5.value, 0, 96), ('<96>', 'F5'))

    def test_capture_save_duplicate_remove_and_reload(self):
        with tempfile.TemporaryDirectory() as folder, patch('stt_qt.CONFIG', __import__('pathlib').Path(folder) / 'settings.json'), \
             patch.object(Backend, '_claim_instance', return_value=False):
            backend = Backend(self.app)
            window = QWidget()
            backend.begin_shortcut_capture()
            event = QKeyEvent(QEvent.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier,
                              77, 0, 0, 'a', False, 1)
            QCoreApplication.sendEvent(window, event)
            self.assertEqual([x['spec'] for x in backend.macos_shortcuts()], ['<ctrl>+<49>', '<cmd>+<0>'])
            self.assertFalse(backend._shortcut_capture)
            backend.begin_shortcut_capture()
            QCoreApplication.sendEvent(window, event)
            self.assertTrue(backend._shortcut_capture)
            self.assertEqual(len(backend.macos_shortcuts()), 2)
            backend.cancel_shortcut_capture()
            backend.remove_macos_shortcut('<ctrl>+<49>')
            with open(__import__('pathlib').Path(folder) / 'settings.json', encoding='utf8') as f:
                import json
                saved = json.load(f)
            self.assertEqual(valid_shortcuts(saved['macos_shortcuts']), [{'spec': '<cmd>+<0>', 'label': '⌘ + A'}])
            backend.remove_macos_shortcut('<cmd>+<0>')
            self.assertEqual(backend.macos_shortcuts(), [])
            self.app.removeEventFilter(backend)

    def test_multiple_hotkeys_match_physical_codes_and_reset_when_replaced(self):
        from pynput import keyboard
        activated = []
        listener = keyboard.Listener()
        dispatcher = MacShortcutDispatcher(keyboard, listener.canonical, lambda: activated.append(True))
        dispatcher.replace([{'spec': '<cmd>+<0>'}, {'spec': '<ctrl>+<49>'}])
        dispatcher.feed(keyboard.Key.cmd, True)
        dispatcher.feed(keyboard.KeyCode.from_char('å', vk=0), True)
        dispatcher.feed(keyboard.KeyCode.from_char('å', vk=0), True)
        dispatcher.feed(keyboard.KeyCode.from_char('å', vk=0), False)
        dispatcher.feed(keyboard.Key.cmd, False)
        dispatcher.feed(keyboard.Key.ctrl, True)
        dispatcher.feed(keyboard.Key.space, True)
        dispatcher.feed(keyboard.Key.space, False)
        dispatcher.feed(keyboard.Key.ctrl, False)
        self.assertEqual(len(activated), 2)
        dispatcher.replace([{'spec': '<ctrl>+<49>'}])
        dispatcher.feed(keyboard.Key.cmd, True)
        dispatcher.feed(keyboard.KeyCode.from_char('a', vk=0), True)
        self.assertEqual(len(activated), 2)

    def test_malformed_persisted_settings_do_not_break_valid_entries(self):
        rows = [None, {'spec': '<ctrl>+<49>', 'label': 'Ctrl + Leertaste'},
                {'spec': '<ctrl>+<49>', 'label': 'duplicate'},
                {'spec': '<cmd>+<9999>', 'label': 'bad'}]
        self.assertEqual(valid_shortcuts(rows), [{'spec': '<ctrl>+<49>', 'label': 'Ctrl + Leertaste'}])


if __name__ == '__main__':
    unittest.main()

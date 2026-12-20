"""macOS overlay and permission behavior without real input or TCC changes."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from stt_qt import Backend


class FloatingWidgetTests(TestCase):
    def test_widget_stays_visible_when_main_window_hidden(self):
        orb = Mock()
        backend = SimpleNamespace(_closing=False, _active=True, window=Mock(), orb=orb,
                                  _accessibility_granted=True)
        backend.window.isVisible.return_value = False
        with patch('stt_qt.sys.platform', 'darwin'):
            Backend._sync_orb_visibility(backend)
        orb.set_shown.assert_called_once_with(True)


    def test_permission_granted_clears_status_when_warning_was_closed(self):
        orb = Mock()
        orb.permission_button.isVisible.return_value = False
        backend = SimpleNamespace(orb=orb, stateChanged=Mock())
        Backend._on_accessibility_changed(backend, True)
        self.assertTrue(backend._accessibility_granted)
        backend.stateChanged.emit.assert_called_once_with("Tastenkürzel sind bereit.")
        orb.error_popup.hide.assert_not_called()

    def test_permission_granted_clears_status_before_widget_is_created(self):
        backend = SimpleNamespace(orb=None, stateChanged=Mock())
        Backend._on_accessibility_changed(backend, True)
        backend.stateChanged.emit.assert_called_once_with("Tastenkürzel sind bereit.")

    def test_permission_granted_closes_visible_permission_warning(self):
        orb = Mock()
        orb.permission_button.isVisible.return_value = True
        backend = SimpleNamespace(orb=orb, stateChanged=Mock())
        Backend._on_accessibility_changed(backend, True)
        orb.error_popup.hide.assert_called_once_with()
        backend.stateChanged.emit.assert_called_once_with("Tastenkürzel sind bereit.")

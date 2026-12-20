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


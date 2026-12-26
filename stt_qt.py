"""Qt/QML-Oberfläche für Speech to Text – die Audio-Logik bleibt lokal in Python."""

from __future__ import annotations

import ctypes
import asyncio
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
import json
import re
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave
try:
    import winreg
except ImportError:
    winreg = None
from ctypes import wintypes
from pathlib import Path
from urllib.parse import quote, urlencode

from update_runtime import UPDATE_DIR, read_install_result, update_in_progress, use_update_dependencies

if __name__ == "__main__" and not os.environ.get("STT_UPDATE_OWNED_LAUNCH") and update_in_progress():
    raise SystemExit(0)
use_update_dependencies()

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPointF, QProcess, QProcessEnvironment, QRectF, QSettings, QTimer, Qt, QUrl, QVariantAnimation, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPainterPath, QPen, QWindow
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout

from dictation_cleanup import resolve_self_corrections
from groq_dictation import GROQ_DEFAULT_MODEL, GROQ_MODELS, GROQ_TURBO_MODEL, GroqClient, GroqParts, GroqUnavailable
from live_dictation import LiveDictation
from macos_update import GITHUB_DEVICE_URL, MacUpdateManager, RELEASES_URL, github_device_code, github_login_command, github_login_environment
from macos_shortcuts import MacShortcutDispatcher, shortcut_from_event, valid_shortcuts
from speech_detection import SAMPLE_RATE, prepare_speech, speech_detector
from stt import APP_ID, APP_ICON, CACHE, CONFIG, FILLERS, LOCAL_MODELS, RECORDINGS, AudioDucker, DesktopApp, Recorder, SINGLE_INSTANCE_PORT, load_whisper_model, logger, read_config
from stt import AUDIO_RETENTION_OPTIONS, DEFAULT_AUDIO_RETENTION_DAYS, ExclusiveMicrophoneError, foreground_paste_target
from update_manager import UpdateManager


ROOT = Path(__file__).parent.resolve()
GROQ_CHUNK_SECONDS = 180
# Deutlich unter dem 25-MB-Upload-Limit, damit Multipart-Overhead nicht stört.
GROQ_CHUNK_MAX_BYTES = 20 * 1024 * 1024
HISTORY_PAGE_SIZE = 3
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE = "Speech to Text"


class NoSpeechDetected(RuntimeError):
    pass


class MediaPlaybackController:
    """Pausiert nur Medien, die beim Aufnahmestart tatsächlich liefen."""

    def __init__(self):
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt-media")
        self._paused_source_id = None

    def pause(self):
        if sys.platform != "darwin":
            self._executor.submit(self._pause_current_session)

    def resume(self):
        self._executor.submit(self._resume_our_session)

    @staticmethod
    async def _manager():
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
        return await GlobalSystemMediaTransportControlsSessionManager.request_async()

    def _pause_current_session(self):
        async def pause():
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionPlaybackStatus
            manager = await self._manager()
            session = manager.get_current_session()
            if not session or session.get_playback_info().playback_status != GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING:
                return None
            if await session.try_pause_async():
                return session.source_app_user_model_id
            return None

        try:
            self._paused_source_id = asyncio.run(pause())
        except Exception:
            # Eine nicht steuerbare Webseite/App darf die Aufnahme nie stören.
            self._paused_source_id = None

    def _resume_our_session(self):
        source_id, self._paused_source_id = self._paused_source_id, None
        if not source_id:
            return

        async def resume():
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionPlaybackStatus
            manager = await self._manager()
            session = next((item for item in manager.get_sessions() if item.source_app_user_model_id == source_id), None)
            if session and session.get_playback_info().playback_status == GlobalSystemMediaTransportControlsSessionPlaybackStatus.PAUSED:
                await session.try_play_async()

        try:
            asyncio.run(resume())
        except Exception:
            pass

    def close(self):
        self.resume()
        # Die eventuell noch wartende Wiederaufnahme darf beim Schließen nicht
        # verworfen werden, sonst bliebe die Musik nach einem Diktat pausiert.
        self._executor.shutdown(wait=False)


class WidgetBubble(QWidget):
    """Kompakter Hinweis über dem Widget mit Platz für eine optionale Aktion."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMaximumWidth(248)
        self.tail_x = 24
        self.above = True

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        top = 1 if self.above else 7
        box = QRectF(1, top, self.width() - 2, self.height() - 8)
        bottom = box.bottom()
        tip_y = bottom + 6 if self.above else top - 6
        edge_y = bottom - 2 if self.above else top + 2
        tail = QPainterPath(QPointF(self.tail_x - 6, edge_y))
        tail.lineTo(self.tail_x, tip_y)
        tail.lineTo(self.tail_x + 6, edge_y)
        tail.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#272121"))
        painter.drawPath(tail)
        painter.drawRoundedRect(box, 14, 14)


def configure_macos_overlay(widget):
    """Keep a Qt tool window visible when the app is inactive and on all Spaces."""
    if sys.platform != "darwin" or QApplication.platformName() != "cocoa":
        return
    try:
        import objc
        from AppKit import (NSStatusWindowLevel, NSWindowCollectionBehaviorCanJoinAllSpaces,
                            NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorMoveToActiveSpace)
        view = objc.objc_object(c_void_p=ctypes.c_void_p(int(widget.winId())))
        window = view.window()
        if window is not None:
            window.setHidesOnDeactivate_(False)
            window.setLevel_(NSStatusWindowLevel)
            behavior = window.collectionBehavior() & ~NSWindowCollectionBehaviorMoveToActiveSpace
            window.setCollectionBehavior_(behavior | NSWindowCollectionBehaviorCanJoinAllSpaces
                                           | NSWindowCollectionBehaviorFullScreenAuxiliary)
    except Exception:
        logger.exception("Schwebendes macOS-Widget konnte nicht konfiguriert werden")


class StatusOrb(QWidget):
    """Nicht aktivierende Werkzeugpalette, sichtbar neben anderen Fenstern."""

    HOLD_MS = 320
    POSITION_KEY = "widget/position"

    def __init__(self, backend: "Backend"):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.backend = backend
        self.mode = backend.mode
        self._icon_angle = 0
        self._icons = {
            "ready": QSvgRenderer(str(ROOT / "icons/audio-lines.svg"), self),
            "working": QSvgRenderer(str(ROOT / "icons/loader-circle.svg"), self),
            "error": QSvgRenderer(str(ROOT / "icons/triangle-alert.svg"), self),
            "microphone_warning": QSvgRenderer(str(ROOT / "icons/triangle-alert.svg"), self),
            "suggestion": QSvgRenderer(str(ROOT / "icons/book-open.svg"), self),
        }
        self._visual_timer = QTimer(self, interval=50)
        self._visual_timer.timeout.connect(self._animate)
        self._wave_heights = [4] * 6
        self._wave_start = self._wave_target = self._wave_heights
        self._wave_animation = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=65)
        self._wave_animation.valueChanged.connect(self._display_wave_levels)
        self._hold_timer = QTimer(self, singleShot=True, interval=self.HOLD_MS)
        self._hold_timer.timeout.connect(self._begin_drag)
        self._placement = QSettings("Speech to Text", "Speech to Text")
        self._press_position = None
        self._press_origin = QPoint()
        self._press_moved = False
        self._dragging = False
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Speech to Text maximieren")
        self.setToolTip("Klicken zum Öffnen · Gedrückt halten und ziehen zum Verschieben")
        backend.modeChanged.connect(self.set_mode)
        self.error_popup = WidgetBubble()
        self._bubble_is_retry = False
        self._bubble_slide = QVariantAnimation(self, startValue=5, endValue=0, duration=170)
        self._bubble_slide.setEasingCurve(QEasingCurve.OutCubic)
        self._bubble_slide.valueChanged.connect(self._animate_bubble)

        self.error_label = QLabel()
        self.error_label.setTextFormat(Qt.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setMaximumWidth(184)
        self.error_label.setStyleSheet("color: #ffafb2; font-size: 13px; font-weight: 600;")
        self.close_notice = QPushButton("×")
        self.close_notice.setAccessibleName("Meldung schließen")
        self.close_notice.setFixedSize(20, 20)
        self.close_notice.clicked.connect(self.error_popup.hide)
        self.permission_button = QPushButton("Bedienungshilfen öffnen")
        self.permission_button.clicked.connect(backend.open_accessibility_settings)
        self.permission_button.hide()
        self.retry_button = QPushButton("Erneut versuchen")
        self.retry_button.clicked.connect(backend.retry_last_error)
        self.error_popup.setStyleSheet(
            "QPushButton { color: #f5eaea; border: 0; border-radius: 8px; padding: 3px 4px; background: transparent; }"
            "QPushButton:hover { background: #4a3838; }"
        )
        self._bubble_layout = QVBoxLayout(self.error_popup)
        self._bubble_layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        self._bubble_layout.setContentsMargins(12, 12, 9, 12)
        self._bubble_layout.setSpacing(3)
        row = QHBoxLayout()
        row.setSpacing(5)
        row.addWidget(self.error_label)
        row.addWidget(self.close_notice, alignment=Qt.AlignTop)
        self._bubble_layout.addLayout(row)
        self._bubble_layout.addWidget(self.retry_button, alignment=Qt.AlignLeft)
        self._bubble_layout.addWidget(self.permission_button, alignment=Qt.AlignLeft)
        self._notice_timer = QTimer(self, singleShot=True, interval=2800)
        self._notice_timer.timeout.connect(self.error_popup.hide)
        backend.stateChanged.connect(self._show_status)
        backend.errorOccurred.connect(self.show_error)
        backend.retryNotice.connect(self._show_retry_notice)
        backend.widgetStyleChanged.connect(self._apply_style)
        self._apply_style()

    def _apply_style(self):
        self._pill_style = self.backend.widget_style() == 2
        dimensions = (128, 52) if self._pill_style else (58, 58)
        self.setFixedSize(*dimensions)
        if self.isVisible():
            self._restore_position()
        self.update()

    def _show_status(self, message):
        if not self.isVisible() or sys.platform != "darwin":
            return
        if message.startswith("Aufnahme läuft") or message.startswith("Fertig"):
            self._show_bubble(message)
            self._notice_timer.start()

    def show_accessibility_warning(self):
        if self.isVisible():
            self._show_bubble("Tastenkürzel benötigen Zugriff auf Bedienungshilfen.", permission=True)

    def show_error(self, message, retryable):
        if self.isVisible():
            self._show_bubble(message, retryable=retryable)

    def _show_retry_notice(self, message):
        if message and self.isVisible():
            self._show_bubble(message, in_progress=True)
        elif self._bubble_is_retry:
            self.error_popup.hide()

    def _show_bubble(self, message, *, retryable=False, in_progress=False, permission=False):
        self._notice_timer.stop()
        self._bubble_is_retry = in_progress
        self.error_label.setText(message)
        width = self.error_label.fontMetrics().horizontalAdvance(message) + 2
        self.error_label.setFixedWidth(min(184, width))
        self.retry_button.setVisible(retryable)
        self.permission_button.setVisible(permission)
        self.close_notice.setVisible(not in_progress)
        self._position_error_popup()
        if not self.error_popup.isVisible():
            self.error_popup.setWindowOpacity(.72)
            self.error_popup.show()
            configure_macos_overlay(self.error_popup)
            self._bubble_slide.start()

    def _animate_bubble(self, value):
        self.error_popup.setWindowOpacity(1 - value * .056)
        self._position_error_popup(value)

    def _position_error_popup(self, slide=0):
        area = self.screen().availableGeometry()
        popup = self.error_popup
        self._bubble_layout.activate()
        popup.adjustSize()
        popup.above = self.y() - area.top() >= popup.height() + 16
        center = self.x() + self.width() // 2
        left = max(area.left(), min(center - popup.width() // 2, area.right() + 1 - popup.width()))
        popup.tail_x = max(15, min(center - left, popup.width() - 15))
        y = self.y() - popup.height() - 7 + slide if popup.above else self.y() + self.height() + 7 - slide
        popup.move(left, max(area.top(), min(y, area.bottom() + 1 - popup.height())))
        popup.update()

    def set_shown(self, shown):
        if shown:
            if not self.isVisible() or self.isMinimized():
                self._restore_position()
        else:
            self.error_popup.hide()
        if shown and self.isMinimized():
            self.showNormal()
        else:
            self.setVisible(shown)
        if shown:
            configure_macos_overlay(self)
        self.set_mode(self.mode)
        if shown and self.backend.retry_notice and not self.error_popup.isVisible():
            self._show_retry_notice(self.backend.retry_notice)

    def _restore_position(self):
        stored = self._placement.value(self.POSITION_KEY)
        if isinstance(stored, QPoint):
            screen = QApplication.screenAt(stored + self.rect().center())
            if screen is not None:
                self._move_to_screen(stored, screen)
                return
        screen = self.backend.window.screen() or QApplication.primaryScreen()
        area = screen.availableGeometry()
        self._move_to_screen(
            QPoint(area.right() - self.width() - 20, area.bottom() - self.height() - 20), screen,
        )

    def _move_to_screen(self, position, screen):
        area = screen.availableGeometry()
        self.move(
            max(area.left(), min(position.x(), area.right() + 1 - self.width())),
            max(area.top(), min(position.y(), area.bottom() + 1 - self.height())),
        )
        if self.error_popup.isVisible():
            self._position_error_popup()

    def set_mode(self, mode: str):
        was_recording = self.mode == "recording" and self._visual_timer.isActive()
        self.mode = mode
        self.setToolTip({"recording": "Aufnahme läuft – Shortcut erneut drücken zum Stoppen",
                         "working": "Transkription läuft", "error": "Fehler bei der Aufnahme oder Transkription"}.get(
                             mode, "Speech to Text · Klicken zum Öffnen · Gedrückt halten und ziehen"))
        if mode == "recording":
            self.error_popup.hide()
        if self.isVisible() and mode in {"recording", "working"}:
            if mode == "recording" and not was_recording:
                self._wave_heights = self.backend.waveform_levels()
                self._wave_target = self._wave_heights
            if not self._visual_timer.isActive():
                self._visual_timer.start()
        else:
            self._visual_timer.stop()
        if not self.isVisible() or mode != "recording":
            self._wave_animation.stop()
        self.update()

    def _animate(self):
        if self.mode == "recording":
            levels = self.backend.waveform_levels()
            if levels != self._wave_target:
                self._wave_animation.stop()
                self._wave_start = self._wave_heights
                self._wave_target = levels
                self._wave_animation.start()
        else:
            self._icon_angle = (self._icon_angle + 18) % 360
            self.update()

    def _display_wave_levels(self, progress):
        self._wave_heights = [
            start + (target - start) * progress
            for start, target in zip(self._wave_start, self._wave_target)
        ]
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        self._press_position = event.globalPosition().toPoint()
        self._press_origin = self.pos()
        self._press_moved = False
        self._hold_timer.start()
        event.accept()

    def _begin_drag(self):
        self._dragging = True
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._press_position is None or not event.buttons() & Qt.LeftButton:
            super().mouseMoveEvent(event)
            return
        pointer = event.globalPosition().toPoint()
        if (pointer - self._press_position).manhattanLength() >= QApplication.startDragDistance():
            self._press_moved = True
        if self._dragging:
            self._drag_to(pointer)
        event.accept()

    def _drag_to(self, pointer):
        screen = QApplication.screenAt(pointer)
        if screen is not None:
            self._move_to_screen(self._press_origin + pointer - self._press_position, screen)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self._press_position is None:
            super().mouseReleaseEvent(event)
            return
        if self._dragging:
            self._drag_to(event.globalPosition().toPoint())
            if self.pos() != self._press_origin:
                self._placement.setValue(self.POSITION_KEY, self.pos())
                self._placement.sync()
        should_open = not self._dragging and not self._press_moved and self.rect().contains(event.position().toPoint())
        self._reset_press()
        event.accept()
        if should_open:
            self.backend.show_maximized()

    def hideEvent(self, event):
        self._visual_timer.stop()
        self._wave_animation.stop()
        self._reset_press()
        super().hideEvent(event)

    def _reset_press(self):
        self._hold_timer.stop()
        self._press_position = None
        self._dragging = False
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        fill = "#8e2028" if self.mode == "recording" else "#080808" if self._pill_style else "#191919"
        painter.setBrush(QColor(fill if self.mode == "recording" else "#303030" if self.underMouse() else fill))
        painter.setPen(QPen(QColor("#ff9999" if self.mode == "recording" else "#858585" if self.underMouse() else "#424242"), 2 if self.mode == "recording" else 1))
        radius = self.height() / 2 if self._pill_style else 14
        painter.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), radius, radius)
        center_x, center_y = self.width() // 2, self.height() // 2

        if self.mode == "recording":
            # Dieselben sechs abgerundeten Balken wie im Aufnahmebutton (stt.qml).
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#f5f5f5"))
            for index, height in enumerate(self._wave_heights):
                x = center_x - 19 + index * 7
                painter.drawRoundedRect(QRectF(x, center_y - height / 2, 3, height), 1.5, 1.5)
        else:
            painter.translate(center_x, center_y)
            if self.mode == "working":
                painter.rotate(self._icon_angle)
            icon_radius = 15 if self._pill_style else 12
            self._icons[self.mode].render(painter, QRectF(-icon_radius, -icon_radius, icon_radius * 2, icon_radius * 2))


class Backend(QObject):
    stateChanged = Signal(str)
    transcriptChanged = Signal(str)
    recordingChanged = Signal(bool)
    modeChanged = Signal(str)
    historyChanged = Signal()
    rulesChanged = Signal()
    requestToggle = Signal()
    requestCancel = Signal()
    exclusiveMicrophoneLost = Signal(int)
    requestShow = Signal()
    requestSuggestion = Signal(str, str)
    errorOccurred = Signal(str, bool)
    retryNotice = Signal(str)
    widgetStyleChanged = Signal()
    correctionSuggestionChanged = Signal()
    retryStateChanged = Signal()
    updateStatusChanged = Signal()
    updateCheckFinished = Signal(dict)
    macUpdatePrepared = Signal(object, str)
    accessibilityChanged = Signal(bool)
    shortcutsChanged = Signal()
    shortcutCaptureChanged = Signal(bool, str)

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.settings = read_config()
        self._settings_lock = threading.Lock()
        self._shortcut_lock = threading.Lock()
        self._shortcut_capture = False
        self._shortcut_revision = 0
        self._shortcuts = valid_shortcuts(self.settings.get("macos_shortcuts"))
        self._hotkey_listener = None
        self._accessibility_granted = None
        self.accessibilityChanged.connect(self._on_accessibility_changed, Qt.QueuedConnection)
        if sys.platform == "darwin":
            app.installEventFilter(self)
        self.recorder = Recorder()
        self.ducker = AudioDucker()
        self.media = MediaPlaybackController()
        self.model = None
        self.model_name = None
        self.recording = False
        self._recording_event = threading.Event()
        self._processing = False
        self._closing = False
        self._live_dictation = None
        self._recording_parts = None
        self._recording_source = ""
        self._paste_target = None
        self._groq_client = GroqClient()
        self.mode = "ready"
        self.retry_notice = ""
        self.modeChanged.connect(self._remember_mode)
        self.retryNotice.connect(self._remember_retry_notice)
        self.correction_token = 0
        self.suggestion = None
        self._last_error_entry = None
        self._history_visible_count = HISTORY_PAGE_SIZE
        self._history_query = ()
        self._retrying_history_index = -1
        self._microphone_test_active = False
        self._microphone_watch_token = 0
        self.updater = MacUpdateManager(ROOT) if sys.platform == "darwin" else UpdateManager(ROOT)
        self._update_status = {"state": "checking", "message": "Update-Status wird geprüft …"}
        self._install_result = read_install_result()
        self._update_check_running = False
        self._github_login = None
        self._github_login_output = ""
        self._github_login_cancelled = False
        self.updateCheckFinished.connect(self._publish_update_check, Qt.QueuedConnection)
        self.macUpdatePrepared.connect(self._finish_macos_update, Qt.QueuedConnection)
        self._window_positioned = False
        self.window = None
        self.orb = None
        self._focus_check = QTimer(self, singleShot=True, interval=80)
        self._focus_check.timeout.connect(self._sync_orb_visibility)
        # Windows zeigt Benachrichtigungen für klassische Desktop-Apps über
        # das System-Tray an. Das Icon entspricht bewusst dem App-Icon und
        # bleibt klein im ausgeblendeten Tray-Bereich, während der Punkt unten
        # rechts weiterhin die eigentliche Schnellsteuerung ist.
        self.tray = None
        self.requestToggle.connect(self.toggle)
        self.requestCancel.connect(self.cancel)
        self.exclusiveMicrophoneLost.connect(self._exclusive_microphone_lost, Qt.QueuedConnection)
        self.requestShow.connect(self.show_main)
        self.requestSuggestion.connect(self._set_suggestion)
        self._instance_socket = None
        self._active = self._claim_instance()
        if self._active:
            if sys.platform != "darwin" and not self.exclusive_microphone_enabled():
                threading.Thread(target=self._prepare_microphone, name="stt-microphone", daemon=True).start()
            self._retention_timer = QTimer(self, interval=15 * 60 * 1000)
            self._retention_timer.timeout.connect(self._prune_recordings)
            self._retention_timer.start()
            QTimer.singleShot(0, self._prune_recordings)
            threading.Thread(target=self._listen_for_second_start, daemon=True).start()
            threading.Thread(target=self._hotkey_loop, daemon=True).start()
            if sys.platform == "win32":
                threading.Thread(target=self._escape_watch_loop, daemon=True).start()
            self._begin_update_check()

    def _prepare_microphone(self):
        try:
            self.recorder.prepare()
        except Exception:
            logger.info("Mikrofon konnte beim App-Start nicht vorbereitet werden", exc_info=True)

    @Slot(str)
    def _remember_mode(self, mode):
        self.mode = mode

    @Slot(str)
    def _remember_retry_notice(self, message):
        self.retry_notice = message

    @Slot(result="QVariantList")
    def waveform_levels(self):
        levels = list(self.recorder.waveform)[-6:]
        levels = [0.0] * (6 - len(levels)) + levels
        return [4 + min(20, int(level ** 0.5 * 150)) for level in levels]

    def _claim_instance(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", SINGLE_INSTANCE_PORT))
            sock.listen(2); sock.settimeout(.5)
            self._instance_socket = sock
            return True
        except OSError:
            sock.close()
            try:
                with socket.create_connection(("127.0.0.1", SINGLE_INSTANCE_PORT), timeout=.7) as client:
                    client.sendall(b"show")
            except OSError:
                pass
            return False

    def _listen_for_second_start(self):
        while self._active:
            try:
                client, _address = self._instance_socket.accept()
                with client: client.recv(32)
                self.requestShow.emit()
            except socket.timeout:
                continue
            except OSError:
                break

    def _hotkey_loop(self):
        if sys.platform == "darwin":
            try:
                from pynput import keyboard
                from ApplicationServices import AXIsProcessTrusted
                last_trusted = None
                while self._active:
                    trusted = bool(AXIsProcessTrusted())
                    if trusted != last_trusted:
                        self.accessibilityChanged.emit(trusted)
                        last_trusted = trusted
                    if trusted:
                        break
                    time.sleep(1)
                if not self._active:
                    return
                revision = -1
                dispatcher = None

                def activate():
                    with self._shortcut_lock:
                        allowed = self._active and not self._shortcut_capture
                    if allowed:
                        self.requestToggle.emit()

                def handle(key, pressed):
                    nonlocal revision
                    with self._shortcut_lock:
                        if revision != self._shortcut_revision:
                            dispatcher.replace(self._shortcuts)
                            revision = self._shortcut_revision
                        capturing = self._shortcut_capture
                    if not capturing:
                        dispatcher.feed(key, pressed)

                listener = keyboard.Listener(on_press=lambda key: handle(key, True),
                                             on_release=lambda key: handle(key, False))
                dispatcher = MacShortcutDispatcher(keyboard, listener.canonical, activate)
                self._hotkey_listener = listener
                listener.start()
                listener.join()
            except Exception:
                logger.exception("Globales Tastenkürzel nicht verfügbar; Bedienung im Fenster bleibt möglich")
                self.stateChanged.emit("Globale Tastenkürzel nicht verfügbar. Prüfe die Bedienungshilfen-Freigabe.")
            finally:
                self._hotkey_listener = None
            return
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, 0x0002, 0x20):
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:
                self.requestToggle.emit()
        user32.UnregisterHotKey(None, 1)

    @Slot(bool)
    def _on_accessibility_changed(self, granted):
        self._accessibility_granted = granted
        if not granted:
            self.stateChanged.emit("Globale Tastenkürzel benötigen Zugriff auf Bedienungshilfen.")
            if self.orb:
                self.orb.show_accessibility_warning()
        else:
            if self.orb and self.orb.permission_button.isVisible():
                self.orb.error_popup.hide()
            self.stateChanged.emit("Tastenkürzel sind bereit.")

    @Slot()
    def open_accessibility_settings(self):
        if sys.platform != "darwin":
            return
        try:
            from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt
            AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
        except Exception:
            logger.exception("Bedienungshilfen-Hinweis konnte nicht geöffnet werden")
        QDesktopServices.openUrl(QUrl("x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"))

    @Slot(result="QVariantList")
    def macos_shortcuts(self):
        with self._shortcut_lock:
            return [dict(item) for item in self._shortcuts]

    @Slot()
    def begin_shortcut_capture(self):
        if sys.platform != "darwin":
            return
        with self._shortcut_lock:
            self._shortcut_capture = True
            self._shortcut_revision += 1
        self.shortcutCaptureChanged.emit(True, "Tastenkombination drücken · Esc zum Abbrechen")

    @Slot()
    def cancel_shortcut_capture(self):
        with self._shortcut_lock:
            self._shortcut_capture = False
            self._shortcut_revision += 1
        self.shortcutCaptureChanged.emit(False, "")

    @Slot(str)
    def remove_macos_shortcut(self, spec):
        with self._shortcut_lock:
            updated = [item for item in self._shortcuts if item["spec"] != spec]
            if len(updated) == len(self._shortcuts):
                return
            self._shortcuts = updated
            self._shortcut_revision += 1
            self.settings["macos_shortcuts"] = [dict(item) for item in updated]
        self._save()
        self.shortcutsChanged.emit()

    def eventFilter(self, watched, event):
        if sys.platform != "darwin" or not self._shortcut_capture:
            return super().eventFilter(watched, event)
        if event.type() == QEvent.ApplicationDeactivate:
            self.cancel_shortcut_capture()
            return super().eventFilter(watched, event)
        if event.type() == QEvent.ShortcutOverride:
            event.accept()
            return True
        if event.type() != QEvent.KeyPress:
            return super().eventFilter(watched, event)
        if event.isAutoRepeat():
            return True
        if event.key() == Qt.Key_Escape and event.modifiers() == Qt.NoModifier:
            self.cancel_shortcut_capture()
            return True
        try:
            result = shortcut_from_event(event.key(), event.modifiers().value, event.nativeVirtualKey())
        except ValueError as error:
            self.shortcutCaptureChanged.emit(True, str(error))
            return True
        if result is None:
            return True
        spec, label = result
        with self._shortcut_lock:
            if any(item["spec"] == spec for item in self._shortcuts):
                duplicate = True
            else:
                duplicate = False
                self._shortcuts.append({"spec": spec, "label": label})
                self.settings["macos_shortcuts"] = [dict(item) for item in self._shortcuts]
                self._shortcut_capture = False
                self._shortcut_revision += 1
        if duplicate:
            self.shortcutCaptureChanged.emit(True, "Diese Tastenkombination ist bereits gespeichert.")
        else:
            self._save()
            self.shortcutsChanged.emit()
            self.shortcutCaptureChanged.emit(False, "Tastenkombination gespeichert: " + label)
        return True

    def _escape_watch_loop(self):
        """Esc wird systemweit erkannt, ohne es anderen Programmen wegzunehmen."""
        user32 = ctypes.windll.user32
        vk_escape = 0x1B
        was_down = False
        while self._active:
            self._recording_event.wait()
            if not self._active:
                break
            if not self.recording:
                was_down = False
                continue
            is_down = bool(user32.GetAsyncKeyState(vk_escape) & 0x8000)
            if is_down and not was_down and self.recording:
                self.requestCancel.emit()
            was_down = is_down
            time.sleep(0.03)

    def _check_updates(self, interactive=False):
        try:
            result = self.updater.check(interactive=interactive)
        except Exception:
            logger.exception("Update-Prüfung fehlgeschlagen")
            result = {"state": "error", "message": "Die Suche nach Updates konnte nicht abgeschlossen werden."}
        self.updateCheckFinished.emit(result)

    @Slot(dict)
    def _publish_update_check(self, result):
        self._update_check_running = False
        self._update_status = result
        self.updateStatusChanged.emit()

    def _begin_update_check(self, interactive=False):
        if self._update_check_running or self._update_status.get("state") in {"installing", "authenticating"}:
            return
        self._update_check_running = True
        self._update_status = {
            **self._update_status, "state": "checking", "message": "Es wird nach Updates gesucht …",
            "install_notice": "",
        }
        self.updateStatusChanged.emit()
        threading.Thread(target=self._check_updates, args=(interactive,), daemon=True).start()

    @Slot()
    def check_for_updates(self):
        self._begin_update_check(interactive=True)

    @Slot()
    def open_releases(self):
        QDesktopServices.openUrl(QUrl(RELEASES_URL))

    @Slot()
    def sign_in_for_updates(self):
        if (sys.platform != "darwin" or self._closing or self._update_check_running
                or self._update_status.get("state") != "sign_in"):
            return
        command = github_login_command()
        if not command:
            return
        process = QProcess(self)
        environment = QProcessEnvironment()
        for key, value in github_login_environment().items():
            environment.insert(key, value)
        process.setProcessEnvironment(environment)
        process.setProcessChannelMode(QProcess.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())
        process.readyReadStandardOutput.connect(self._read_github_login)
        process.finished.connect(self._finish_github_login)
        process.errorOccurred.connect(self._github_login_error)
        self._github_login = process
        self._github_login_output = ""
        self._github_login_cancelled = False
        self._update_status.update(state="authenticating", message="GitHub-Anmeldung wird vorbereitet …")
        self.updateStatusChanged.emit()
        process.start(command[0], list(command[1:]))

    def _read_github_login(self):
        process = self._github_login
        if process is None:
            return
        output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if self._update_status.get("device_code") or self._github_login_cancelled:
            return
        self._github_login_output = (self._github_login_output + output)[-2048:]
        code = github_device_code(self._github_login_output)
        if code:
            self._update_status.update(device_code=code, message="Bestätige den Einmalcode im Browser und kehre zurück.")
            self.updateStatusChanged.emit()
            self.open_github_login()

    @Slot()
    def open_github_login(self):
        code = self._update_status.get("device_code")
        if code:
            self.app.clipboard().setText(code)
            QDesktopServices.openUrl(QUrl(GITHUB_DEVICE_URL))

    @Slot()
    def cancel_github_login(self):
        if self._github_login:
            self._github_login_cancelled = True
            self._github_login.kill()

    def _github_login_error(self, error):
        if error == QProcess.FailedToStart:
            self._finish_github_login(1, QProcess.CrashExit)

    def _finish_github_login(self, exit_code, exit_status):
        process, self._github_login = self._github_login, None
        if process is None:
            return
        process.deleteLater()
        self._github_login_output = ""
        self._update_status.pop("device_code", None)
        if self._closing:
            return
        if exit_code == 0 and exit_status == QProcess.NormalExit and not self._github_login_cancelled:
            self._update_status["state"] = "checking"
            self._begin_update_check()
            return
        message = ("GitHub-Anmeldung abgebrochen." if self._github_login_cancelled
                   else "GitHub-Anmeldung fehlgeschlagen. Du kannst es erneut versuchen.")
        self._update_status.update(state="sign_in", message=message)
        self.updateStatusChanged.emit()

    @Slot(result="QVariantMap")
    def update_status(self):
        return {
            "running_version": self.updater.running_version,
            "running_revision": self.updater.running_revision,
            **self._update_status,
            "install_result": self._install_result,
        }

    @Slot(result=bool)
    def open_update_help_in_codex(self):
        diagnostics = self._update_status.get("diagnostics") or self._update_status.get("message", "")
        latest_attempt = self._install_result.get("message")
        if latest_attempt:
            diagnostics += f"\nLetzter Installationsversuch: {latest_attempt}"
        prompt = (
            "Hilf mir, ein Update-Problem mit der Windows-App Speech to Text zu untersuchen.\n"
            "Prüfe in diesem Projektordner zunächst nur lesend den Git-Zweig, den lokalen Commit, "
            "die Update-Quelle und bei Bedarf stt-update.log. Erkläre mir die wahrscheinliche Ursache "
            "und den nächsten sicheren Schritt. Frag mich nach dem beobachteten Verhalten, "
            "falls die Angaben dafür nicht ausreichen. Ändere erst nach meiner Freigabe etwas. "
            "Behalte lokale Änderungen und persönliche App-Daten bei und gib keine Zugangsdaten aus.\n\n"
            f"Update-Status beim Öffnen dieser Anfrage:\n{diagnostics}"
        )
        query = urlencode({"path": str(ROOT), "prompt": prompt}, quote_via=quote)
        if QDesktopServices.openUrl(QUrl(f"codex://threads/new?{query}")):
            return True
        self.app.clipboard().setText(f"Projektordner: {ROOT}\n\n{prompt}")
        return False

    @Slot()
    def install_update(self):
        if self._closing or self._update_status.get("state") != "available":
            return
        if self.recording or self._processing or self._retrying_history_index >= 0 or self._microphone_test_active:
            self._update_status["install_notice"] = "Warte, bis die Aufnahme, Transkription oder der Mikrofontest beendet ist."
            self.updateStatusChanged.emit()
            return
        if sys.platform == "darwin":
            result = dict(self._update_status)
            self._update_status.update(state="installing", message="Update wird heruntergeladen …", install_notice="")
            self.updateStatusChanged.emit()
            threading.Thread(target=self._prepare_macos_update, args=(result,), daemon=True).start()
            return
        if self.updater.start_update(os.getpid(), self._update_status):
            self._update_status.update(state="installing", message="Update wird installiert …", install_notice="")
            self.updateStatusChanged.emit()
            self.quit()
        else:
            self._update_status["install_notice"] = "Das Update konnte nicht gestartet werden. Bitte versuche es erneut."
            self.updateStatusChanged.emit()

    def _prepare_macos_update(self, result):
        try:
            prepared = self.updater.prepare_update(result)
        except RuntimeError as error:
            self.macUpdatePrepared.emit(None, str(error))
        except Exception:
            logger.exception("macOS-Update konnte nicht vorbereitet werden")
            self.macUpdatePrepared.emit(None, "Update konnte nicht geladen oder geprüft werden. Downloads: GitHub.")
        else:
            self.macUpdatePrepared.emit(prepared, "")

    @Slot(object, str)
    def _finish_macos_update(self, prepared, error):
        if prepared:
            try:
                self.updater.start_update(os.getpid(), prepared)
            except OSError:
                logger.exception("macOS-Update konnte nicht gestartet werden")
                error = "Update konnte nicht gestartet werden. Downloads: GitHub."
            else:
                self.quit()
                return
        self._update_status.update(state="available", message="Neue Version verfügbar.", install_notice=error)
        self.updateStatusChanged.emit()

    def acknowledge_update(self, ready_file):
        try:
            marker = Path(ready_file).resolve()
            if marker.parent != UPDATE_DIR.resolve():
                return
            with marker.open("x", encoding="utf-8") as file:
                file.write("ready")
        except OSError:
            logger.exception("Update-Start konnte nicht bestätigt werden")
            return
        deadline = time.monotonic() + 10

        def refresh():
            result = read_install_result()
            if result.get("transaction") == marker.name:
                self._install_result = result
                self.updateStatusChanged.emit()
            elif not self._closing and time.monotonic() < deadline:
                QTimer.singleShot(250, self, refresh)

        refresh()

    @Slot()
    def toggle(self):
        if self._update_status.get("state") == "installing":
            return
        if self.recording:
            # Beim Stoppen kann der Nutzer bereits im gewünschten Eingabefeld sein.
            self._paste_target = foreground_paste_target() or self._paste_target
            self._processing = True
            self.recording = False
            self._recording_event.clear()
            self._microphone_watch_token += 1
            self._restore_recording_controls()
            self.recordingChanged.emit(False)
            self.modeChanged.emit("working")
            self.stateChanged.emit("Text wird verarbeitet …")
            threading.Thread(target=self._transcribe, daemon=True).start()
            return
        if self._processing or self._retrying_history_index >= 0 or self._microphone_test_active:
            return
        exclusive = self.exclusive_microphone_enabled()
        try:
            self._paste_target = foreground_paste_target()
            self.recorder.start(exclusive=exclusive)
            self._recording_source = self.current_source()
            key = self.current_api_key().strip()
            if self._recording_source != "Lokal (Whisper)":
                self._recording_parts = GroqParts(model=self.current_groq_model())
            if key and self._recording_parts is not None:
                prompt = self._groq_prompt()
                parts = self._recording_parts
                self._live_dictation = LiveDictation(
                    self.recorder.frames,
                    lambda audio, previous, cancelled: self._groq(
                        audio, key=key, prompt=prompt, previous=previous, cancelled=cancelled,
                        parts=parts,
                    ),
                )
            self.recording = True
            self._recording_event.set()
            self._microphone_watch_token += 1
            watch_token = self._microphone_watch_token
            self.recordingChanged.emit(True)
            self.modeChanged.emit("recording")
            status = "Aufnahme läuft · Mikrofon exklusiv" if exclusive else "Aufnahme läuft"
            self.stateChanged.emit(status)
            threading.Thread(target=self._watch_microphone_signal, args=(watch_token, exclusive, status), daemon=True).start()
            QTimer.singleShot(0, lambda: self._apply_recording_controls(watch_token))
        except Exception as error:
            logger.exception("Aufnahme konnte nicht gestartet werden")
            if self._live_dictation:
                self._live_dictation.cancel()
                self._live_dictation = None
            self._recording_parts = None
            try:
                self.recorder.stop()
            except Exception:
                logger.exception("Mikrofon konnte nach dem Startfehler nicht freigegeben werden")
            message = str(error) if isinstance(error, ExclusiveMicrophoneError) else "Aufnahme konnte nicht gestartet werden."
            self.errorOccurred.emit(message, False)
            self.media.resume()
            self.stateChanged.emit(f"Mikrofonfehler: {error}")
            self.modeChanged.emit("error")

    def _apply_recording_controls(self, token):
        if self._closing or not self.recording or token != self._microphone_watch_token:
            return
        DesktopApp.clear_clipboard()
        try:
            self.ducker.apply(self.settings.get("audio_duck", "Aus"))
        except Exception:
            logger.exception("Audio-Absenkung konnte nicht gestartet werden")
        if self.settings.get("pause_media", False):
            self.media.pause()

    def _restore_recording_controls(self):
        try:
            self.ducker.restore()
        except Exception:
            logger.exception("Audio-Absenkung konnte nicht beendet werden")
        self.media.resume()

    @Slot()
    def cancel(self):
        """Esc beendet eine Aufnahme ohne Einfügen, behält das Audio aber für später."""
        if not self.recording:
            return
        try:
            self.recording = False
            self._recording_event.clear()
            self._microphone_watch_token += 1
            if self._live_dictation:
                self._live_dictation.cancel()
                self._live_dictation = None
            self._recording_parts = None
            self._restore_recording_controls()
            audio_file = self.recorder.stop_to_file()
            audio_name = DesktopApp.archive_audio(audio_file, self.audio_retention_days())
            self.settings.setdefault("history", []).insert(0, {
                "at": time.time(), "text": "", "audio": audio_name,
                "duration": self.recorder.duration, "status": "abgebrochen",
            })
            self._save()
            self.recordingChanged.emit(False); self.historyChanged.emit()
            self.stateChanged.emit("Aufnahme abgebrochen · Audio ist im Verlauf gespeichert")
            self.modeChanged.emit("ready")
        except Exception as error:
            self.stateChanged.emit(f"Abbruchfehler: {error}"); self.modeChanged.emit("error")

    @Slot(int)
    def _exclusive_microphone_lost(self, token):
        if not self.recording or token != self._microphone_watch_token:
            return
        self.cancel()
        message = "Exklusiver Mikrofonzugriff wurde unterbrochen."
        self.stateChanged.emit(message)
        self.errorOccurred.emit(message, False)
        self.modeChanged.emit("error")

    def _watch_microphone_signal(self, token, exclusive, status):
        """Warnt erst nach einigen Sekunden ohne jedes Eingangssignal.

        Stille und ein stummgeschaltetes Mikrofon lassen sich technisch nicht
        zuverlässig unterscheiden. Deshalb ist dies bewusst eine Warnung und
        kein Fehlerzustand: Sprechen hebt sie sofort wieder auf.
        """
        quiet_since = time.monotonic()
        # Das erste Laden des Detektors kann parallel zum Diktat erfolgen.
        try:
            speech_detector()
        except Exception:
            logger.exception("Spracherkennung konnte nicht vorgeladen werden")
        warning_visible = False
        while self.recording and token == self._microphone_watch_token:
            if exclusive and not self.recorder.is_active():
                self.exclusiveMicrophoneLost.emit(token)
                return
            if self.recorder.level >= 0.00035:
                quiet_since = time.monotonic()
                if warning_visible:
                    warning_visible = False
                    self.modeChanged.emit("recording")
                    self.stateChanged.emit(status)
            elif not warning_visible and time.monotonic() - quiet_since >= 3.0:
                warning_visible = True
                self.modeChanged.emit("microphone_warning")
                self.stateChanged.emit("Kein Mikrofonsignal – Mikrofon möglicherweise stumm")
            time.sleep(0.2)

    def _transcribe(self):
        audio_file = None
        output = ""
        try:
            audio_file = self.recorder.stop_to_file()
            if self._live_dictation:
                raw = self._live_dictation.finish()
            else:
                raw = self._transcribe_audio(audio_file, self._recording_source, parts=self._recording_parts)
            if self._closing:
                return
            output = self._clean(raw)
            if not output:
                raise NoSpeechDetected("Keine Sprache erkannt")
            pasted = DesktopApp.copy_and_paste(output, target=self._paste_target)
            audio_name = DesktopApp.archive_audio(audio_file, self.audio_retention_days())
            self.settings.setdefault("history", []).insert(0, {"at": time.time(), "text": output, "audio": audio_name, "duration": self.recorder.duration, "status": "fertig"})
            self._save()
            self.transcriptChanged.emit(output)
            self.historyChanged.emit()
            message = "Fertig · Einfügen ausgelöst" if pasted else "Text kopiert · mit Strg+V einfügen"
            self.stateChanged.emit(message)
            self.modeChanged.emit("ready")
            if pasted:
                self.start_correction_watch(output)
            else:
                self.errorOccurred.emit(message, False)
        except NoSpeechDetected as error:
            self.stateChanged.emit(str(error))
            self.modeChanged.emit("ready")
            if sys.platform == "darwin":
                self.errorOccurred.emit("Keine Sprache erkannt. Bitte Mikrofon prüfen.", False)
        except Exception as error:
            logger.exception("Transkription oder Einfügen fehlgeschlagen")
            if self._closing:
                return
            entry = None
            if audio_file and audio_file.exists():
                audio_name = DesktopApp.archive_audio(audio_file, self.audio_retention_days())
                entry = {"at": time.time(), "text": output, "audio": audio_name, "duration": self.recorder.duration, "status": "fehlgeschlagen", "error": str(error)}
                if audio_name and self._recording_parts and self._recording_parts.completed:
                    entry["groq_parts"] = self._recording_parts.completed
                    entry["groq_model"] = self._recording_parts.model
                    entry["groq_live"] = self._live_dictation is not None
                self.settings.setdefault("history", []).insert(0, entry)
                self._save(); self.historyChanged.emit()
            self._last_error_entry = entry
            message = str(error) if isinstance(error, GroqUnavailable) else (
                "Text konnte nicht eingefügt werden." if output else "Transkription fehlgeschlagen."
            )
            self.errorOccurred.emit(message, bool(entry and (output or entry.get("audio"))))
            self.stateChanged.emit(f"Fehler: {error}")
            self.modeChanged.emit("error")
        finally:
            if self._live_dictation:
                self._live_dictation.cancel()
                self._live_dictation = None
            self._recording_parts = None
            self._processing = False

    @Slot()
    def retry_last_error(self):
        entry = self._last_error_entry
        if not entry:
            return
        if self.orb:
            self.orb.error_popup.hide()
        # Beim Klick auf das Popup liegt der Eingabefokus nicht zuverlässig
        # im ursprünglichen Textfeld. Daher nur kopieren, nie blind einfügen.
        if entry.get("text"):
            try:
                DesktopApp.copy_only(entry["text"])
                entry["status"] = "fertig"; entry.pop("error", None)
                self._save(); self.historyChanged.emit(); self.transcriptChanged.emit(entry["text"])
                self.stateChanged.emit("Text kopiert – mit Strg+V einfügen")
                self.modeChanged.emit("ready")
                self._last_error_entry = None
            except Exception:
                logger.exception("Erneutes Kopieren fehlgeschlagen")
                self.errorOccurred.emit("Zwischenablage weiterhin belegt.", True)
            return
        entries = self.settings.get("history", [])
        index = next ( (i for i, item in enumerate(entries) if item is entry), -1 )
        if index >= 0:
            self.retry(index, self.current_source())

    def _transcribe_audio(self, audio_file: Path, source: str, *, parts=None):
        with tempfile.TemporaryDirectory(prefix="stt-speech-") as folder:
            speech_file = prepare_speech(audio_file, Path(folder) / "speech.wav")
            if speech_file is None:
                raise NoSpeechDetected("Keine Sprache erkannt")
            if source != "Lokal (Whisper)":
                return self._groq(speech_file, parts=parts)

            import numpy as np

            choice = self.current_local_model()
            if self.model_name != choice:
                self.stateChanged.emit(f"Aktiviere {choice} im Arbeitsspeicher …")
                self.model = load_whisper_model(choice, download_root=str(CACHE))
                self.model_name = choice
            with wave.open(str(speech_file), "rb") as stream:
                pcm = stream.readframes(stream.getnframes())
            audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
            # Kurze Diktate passen in ein einziges Whisper-Fenster.
            # Längere Aufnahmen brauchen die Zeitmarken für saubere Übergänge.
            return self.model.transcribe(
                audio, language="de", fp16=False, temperature=0, verbose=None,
                condition_on_previous_text=False, without_timestamps=len(audio) <= 28 * SAMPLE_RATE,
            )["text"]

    @Slot(int, str)
    def retry(self, history_index, source):
        if self._update_status.get("state") == "installing":
            return
        if self._retrying_history_index >= 0 or self._processing or self.recording or self._microphone_test_active:
            self.stateChanged.emit("Eine Aufnahme oder Transkription läuft bereits")
            return
        entries = self.settings.get("history", [])
        if history_index < 0 or history_index >= len(entries):
            return
        item = entries[history_index]
        audio_name = item.get("audio")
        audio_path = RECORDINGS / audio_name if audio_name else None
        if not audio_path or not audio_path.exists():
            self.stateChanged.emit("Die Audioaufnahme ist nicht mehr verfügbar")
            return
        self._retrying_history_index = history_index
        self.retryStateChanged.emit()
        self.modeChanged.emit("working"); self.stateChanged.emit("Aufnahme wird erneut transkribiert …")
        model = self.current_groq_model()
        threading.Thread(target=self._retry_audio, args=(history_index, audio_path, source, model), daemon=True).start()

    def _retry_audio(self, history_index, audio_path, source, model):
        item = self.settings["history"][history_index]
        parts = None
        try:
            if source != "Lokal (Whisper)":
                completed = item.get("groq_parts", ()) if item.get("groq_model", GROQ_TURBO_MODEL) == model else ()
                parts = GroqParts(completed, model=model)
            if parts is not None and item.get("groq_live"):
                task = LiveDictation.from_recording(
                    audio_path, lambda audio, previous, cancelled: self._groq(
                        audio, previous=previous, cancelled=cancelled, parts=parts,
                    ),
                )
                output = self._clean(task.finish())
            else:
                output = self._clean(self._transcribe_audio(audio_path, source, parts=parts))
            if not output:
                raise RuntimeError("Kein Text erkannt")
            item["text"] = output; item["status"] = "fertig"; item.pop("error", None)
            item.pop("groq_parts", None)
            item.pop("groq_model", None)
            item.pop("groq_live", None)
            self._save(); self.historyChanged.emit(); self.transcriptChanged.emit(output)
            self.stateChanged.emit("Erneute Transkription fertig"); self.modeChanged.emit("ready")
        except Exception as error:
            logger.exception("Erneute Transkription fehlgeschlagen")
            item["status"] = "fehlgeschlagen"; item["error"] = str(error)
            if parts is not None:
                item["groq_parts"] = parts.completed
                item["groq_model"] = parts.model
            self._save(); self.historyChanged.emit()
            self._last_error_entry = item
            self.errorOccurred.emit(str(error) if isinstance(error, GroqUnavailable) else "Erneute Transkription fehlgeschlagen.", True)
            self.stateChanged.emit(f"Erneuter Versuch fehlgeschlagen: {error}"); self.modeChanged.emit("error")
        finally:
            self._retrying_history_index = -1
            self.retryStateChanged.emit()

    def _groq_prompt(self):
        terms = list(self.settings.get("replacements", {}).values())
        return "Deutsch. Wichtige Schreibweisen: " + ", ".join(terms[:40]) if terms else "Deutsch."

    def _groq(self, audio_file: Path, *, key=None, prompt=None, previous="", cancelled=None, parts=None):
        key = self.current_api_key().strip() if key is None else key
        if not key:
            raise RuntimeError("Groq API-Schlüssel fehlt")
        prompt = self._groq_prompt() if prompt is None else prompt
        parts = GroqParts(model=self.current_groq_model()) if parts is None else parts
        is_cancelled = cancelled or (lambda: self._closing)

        with tempfile.TemporaryDirectory(prefix="speech-to-text-") as folder:
            chunks = self._split_wav(audio_file, Path(folder)) if self._wav_needs_chunking(audio_file) else [audio_file]
            texts = []
            for chunk in chunks:
                if is_cancelled():
                    return ""
                context = texts[-1] if texts else previous
                texts.append(parts.submit(
                    chunk, lambda: self._upload_part(chunk, key, prompt, context, is_cancelled, parts.model),
                    self.retryNotice.emit, is_cancelled,
                ))
            return self._merge_chunk_texts(texts)

    def _upload_part(self, chunk, key, prompt, context, cancelled, model):
        result = self._groq_client.transcribe(chunk, key, prompt, model=model)
        if cancelled():
            return ""
        return self._groq_client.correct(result, key, context)

    @staticmethod
    def _wav_needs_chunking(audio_file: Path):
        if audio_file.stat().st_size > GROQ_CHUNK_MAX_BYTES:
            return True
        try:
            with wave.open(str(audio_file), "rb") as source:
                return source.getnframes() / source.getframerate() > GROQ_CHUNK_SECONDS
        except wave.Error:
            return False

    @staticmethod
    def _split_wav(audio_file: Path, output_dir: Path):
        """Erstellt kurze WAV-Teile mit 1,25 Sekunden Überlappung."""
        chunks = []
        with wave.open(str(audio_file), "rb") as source:
            params = source.getparams()
            bytes_per_frame = params.sampwidth * params.nchannels
            by_duration = int(params.framerate * GROQ_CHUNK_SECONDS)
            by_size = max(params.framerate, GROQ_CHUNK_MAX_BYTES // bytes_per_frame)
            chunk_frames = min(by_duration, by_size)
            overlap_frames = min(int(params.framerate * 1.25), chunk_frames // 10)
            start_frame = 0
            part = 1
            while start_frame < params.nframes:
                source.setpos(start_frame)
                frame_count = min(chunk_frames, params.nframes - start_frame)
                destination = output_dir / f"part-{part:03d}.wav"
                with wave.open(str(destination), "wb") as target:
                    target.setparams(params)
                    target.writeframes(source.readframes(frame_count))
                chunks.append(destination)
                if start_frame + frame_count >= params.nframes:
                    break
                start_frame += frame_count - overlap_frames
                part += 1
        return chunks

    @staticmethod
    def _merge_chunk_texts(texts):
        """Fügt Teile zusammen und entfernt exakt doppelte Überlappungswörter."""
        merged = []
        for text in texts:
            words = text.split()
            if merged:
                max_overlap = min(20, len(merged), len(words))
                overlap = 0
                for size in range(max_overlap, 0, -1):
                    old = [word.lower().strip(".,;:!?\"'“”") for word in merged[-size:]]
                    new = [word.lower().strip(".,;:!?\"'“”") for word in words[:size]]
                    if old == new:
                        overlap = size
                        break
                words = words[overlap:]
            merged.extend(words)
        return " ".join(merged)

    def _clean(self, text):
        text = resolve_self_corrections(text)
        for pattern in FILLERS:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)
        for spoken, written in sorted(self.settings.get("replacements", {}).items(), key=lambda item: len(item[0]), reverse=True):
            text = re.sub(r"\b" + re.escape(spoken) + r"\b", written, text, flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _focused_text():
        """Liest ausschließlich Text aus dem aktuell fokussierten Eingabefeld.

        Browser-Editoren bieten oft ein leeres ValuePattern und den echten
        Inhalt nur über TextPattern an. Beide Wege werden deshalb geprüft.
        """
        import uiautomation as auto
        control = auto.GetFocusedControl()
        value_pattern = control.GetPattern(auto.PatternId.ValuePattern)
        if value_pattern:
            value = value_pattern.Value
            if isinstance(value, str) and value.strip():
                return value
        text_pattern = control.GetPattern(auto.PatternId.TextPattern)
        if text_pattern:
            value = text_pattern.DocumentRange.GetText(-1)
            if isinstance(value, str) and value.strip():
                return value
        return None

    @staticmethod
    def _transcript_span(text, transcript):
        """Findet den Diktatbereich auch bei abweichenden Leerzeichen/Zeilen."""
        if not text or not transcript:
            return None

        def normalized_with_positions(value):
            characters, positions, previous_space = [], [], False
            for position, character in enumerate(value):
                normalized = unicodedata.normalize("NFKC", character)
                for item in normalized:
                    item = " " if item.isspace() else item
                    if item == " " and previous_space:
                        continue
                    # casefold kann ein Zeichen erweitern (ß -> ss). Jeder
                    # daraus entstehende Buchstabe behält seine Ursprungsstelle.
                    for folded in item.casefold():
                        characters.append(folded)
                        positions.append(position)
                    previous_space = item == " "
            while characters and characters[0] == " ":
                characters.pop(0); positions.pop(0)
            while characters and characters[-1] == " ":
                characters.pop(); positions.pop()
            return "".join(characters), positions

        normalized_text, positions = normalized_with_positions(text)
        normalized_transcript, _unused = normalized_with_positions(transcript)
        start = normalized_text.find(normalized_transcript)
        if start < 0 or not positions:
            return None
        end = start + len(normalized_transcript) - 1
        if end >= len(positions):
            return None
        return positions[start], positions[end] + 1

    @staticmethod
    def _word_span(text, start, end):
        """Erweitert eine Buchstabenänderung auf das ganze betroffene Wort."""
        def part_of_word(character):
            return character.isalnum() or character in "_-'"

        while start > 0 and part_of_word(text[start - 1]):
            start -= 1
        while end < len(text) and part_of_word(text[end]):
            end += 1
        return start, end

    @staticmethod
    def _find_correction(before, after, transcript):
        span = Backend._transcript_span(before, transcript)
        if not span:
            return None
        start, end = span
        matcher = SequenceMatcher(None, before, after, autojunk=False)
        for tag, before_start, before_end, after_start, after_end in matcher.get_opcodes():
            if tag not in {"replace", "delete", "insert"}:
                continue
            # Bei Einfügungen gibt es keinen alten Zeichenbereich. Die
            # Einfügeposition muss dann innerhalb des Diktats liegen.
            overlaps = before_start < end and before_end > start
            insertion_inside = tag == "insert" and start <= before_start <= end
            if not overlaps and not insertion_inside:
                continue
            before_word_start, before_word_end = Backend._word_span(before, before_start, before_end)
            after_word_start, after_word_end = Backend._word_span(after, after_start, after_end)
            old = before[before_word_start:before_word_end].strip(" \t\r\n.,;:!?\"'“”")
            new = after[after_word_start:after_word_end].strip(" \t\r\n.,;:!?\"'“”")
            if old and new and old.casefold() != new.casefold() and len(old) <= 50 and len(new) <= 50:
                return old, new
        return None

    def _watch_for_correction(self, transcript, token):
        """Beobachtet nach dem Einfügen höchstens 90 Sekunden lang das aktive Textfeld."""
        try:
            # Der Einfügevorgang und Browser-Renderer können noch kurz laufen.
            # Wir versuchen deshalb mehrere kurze, ressourcenschonende Reads.
            baseline = None
            for _attempt in range(8):
                time.sleep(.35)
                candidate = self._focused_text()
                if candidate and self._transcript_span(candidate, transcript):
                    baseline = candidate
                    break
            if not baseline:
                logger.info("Lernmodus: eingefügtes Diktat im aktiven Textfeld nicht lesbar")
                return
            logger.info("Lernmodus: beobachte Textfeld für Korrekturen")
            changed, changed_at = None, 0.0
            deadline = time.time() + 90
            while token == self.correction_token and time.time() < deadline:
                time.sleep(.75)
                current = self._focused_text()
                if not current or current == baseline:
                    continue
                if current != changed:
                    changed, changed_at = current, time.time()
                    continue
                if time.time() - changed_at >= 1.2:
                    correction = self._find_correction(baseline, current, transcript)
                    if correction:
                        logger.info("Lernmodus: Korrekturvorschlag erkannt")
                        self.requestSuggestion.emit(*correction)
                    else:
                        logger.info("Lernmodus: Änderung außerhalb des Diktats oder nicht als Wortkorrektur erkennbar")
                    return
        except Exception:
            # Manche Programme geben den Text bewusst nicht an Windows weiter.
            logger.exception("Lernmodus: Textfeld konnte nicht gelesen werden")
            return

    def start_correction_watch(self, transcript):
        self.correction_token += 1
        if sys.platform != "win32" or not self.settings.get("learning_enabled", True):
            return
        threading.Thread(
            target=self._watch_for_correction,
            args=(transcript, self.correction_token), daemon=True,
        ).start()

    @Slot(str, str)
    def _set_suggestion(self, spoken, written):
        if spoken.lower() == written.lower() or spoken in self.settings.get("replacements", {}):
            return
        if self.suggestion == {"spoken": spoken, "written": written}:
            return
        self.suggestion = {"spoken": spoken, "written": written}
        self.correctionSuggestionChanged.emit()
        self.stateChanged.emit("Korrekturvorschlag im Wörterbuch bereit")
        self.modeChanged.emit("suggestion")
        self._notify_dictionary_suggestion()

    def _notify_dictionary_suggestion(self):
        """Zeigt eine datensparsame Windows-Benachrichtigung zum Vorschlag."""
        if not self.tray or not QSystemTrayIcon.supportsMessages():
            return
        self.tray.showMessage(
            "Speech to Text",
            "Neuer Korrekturvorschlag im Wörterbuch verfügbar. "
            "Öffne die App, um ihn zu übernehmen oder zu verwerfen.",
            QSystemTrayIcon.MessageIcon.Information,
            8000,
        )

    def _save(self):
        with self._settings_lock:
            temporary = CONFIG.with_suffix(".tmp")
            try:
                temporary.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
                temporary.replace(CONFIG)
            finally:
                temporary.unlink(missing_ok=True)

    def _history_matches(self):
        return [
            (index, item) for index, item in enumerate(self.settings.get("history", []))
            if not self._history_query or all(term in item.get("text", "").casefold() for term in self._history_query)
        ]

    @staticmethod
    def _history_rows(matches):
        return [
            {"historyIndex": index, "text": item.get("text", ""), "at": item.get("at", 0),
             "status": item.get("status", "fertig"),
             "audioAvailable": bool(item.get("audio") and (RECORDINGS / item["audio"]).is_file())}
            for index, item in matches
        ]

    @Slot(result="QVariantList")
    def history(self):
        return self._history_rows(self._history_matches()[:self._history_visible_count])

    @Slot(result=int)
    def hidden_history_count(self):
        return max(0, len(self._history_matches()) - self._history_visible_count)

    @Slot()
    def reset_history(self):
        self._history_query = ()
        self._history_visible_count = HISTORY_PAGE_SIZE

    @Slot(str)
    def search_history(self, query):
        self._history_query = tuple(query.casefold().split())
        self._history_visible_count = HISTORY_PAGE_SIZE

    @Slot(result="QVariantList")
    def load_more_history(self):
        start = self._history_visible_count
        entries = self._history_matches()[start:start + HISTORY_PAGE_SIZE]
        self._history_visible_count += len(entries)
        return self._history_rows(entries)

    @Slot(result=int)
    def audio_retention_days(self):
        days = self.settings.get("audio_retention_days", DEFAULT_AUDIO_RETENTION_DAYS)
        return days if days in AUDIO_RETENTION_OPTIONS else DEFAULT_AUDIO_RETENTION_DAYS

    @Slot(int)
    def set_audio_retention_days(self, days):
        if days in AUDIO_RETENTION_OPTIONS and days != self.audio_retention_days():
            self.settings["audio_retention_days"] = days
            self._save()
            self._prune_recordings()

    def _prune_recordings(self):
        if self._closing:
            return
        if self._processing or self._retrying_history_index >= 0:
            QTimer.singleShot(30_000, self._prune_recordings)
        elif DesktopApp.prune_audio_archive(self.audio_retention_days()):
            self.historyChanged.emit()

    @Slot(result=int)
    def widget_style(self):
        return 2 if self.settings.get("widget_style") == 2 else 1

    @Slot(int)
    def set_widget_style(self, style):
        if style in (1, 2) and style != self.widget_style():
            self.settings["widget_style"] = style
            self._save()
            self.widgetStyleChanged.emit()

    @Slot(result="QVariantList")
    def rules(self): return [{"spoken": key, "written": value} for key, value in self.settings.get("replacements", {}).items()]

    @Slot(result="QVariantMap")
    def correction_suggestion(self): return self.suggestion or {}

    @Slot(result=int)
    def retrying_history_index(self): return self._retrying_history_index

    @Slot()
    def accept_suggestion(self):
        if not self.suggestion:
            return
        self.settings.setdefault("replacements", {})[self.suggestion["spoken"]] = self.suggestion["written"]
        self._save()
        self.suggestion = None
        self.rulesChanged.emit(); self.correctionSuggestionChanged.emit()
        self.stateChanged.emit("Korrekturregel gespeichert")
        self.modeChanged.emit("ready")

    @Slot()
    def reject_suggestion(self):
        if self.suggestion:
            self.suggestion = None
            self.correctionSuggestionChanged.emit()
            self.stateChanged.emit("Korrekturvorschlag verworfen")
            self.modeChanged.emit("ready")

    @Slot(result=bool)
    def learning_enabled(self): return self.settings.get("learning_enabled", True)

    @Slot(bool)
    def set_learning_enabled(self, enabled):
        self.settings["learning_enabled"] = enabled
        self._save()

    @Slot(result=bool)
    def autostart_enabled(self):
        if winreg is None:
            return False
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
                return bool(winreg.QueryValueEx(key, AUTOSTART_VALUE)[0])
        except FileNotFoundError:
            return False
        except OSError:
            logger.exception("Windows-Autostart konnte nicht gelesen werden")
            return False

    @Slot(bool, result=bool)
    def set_autostart_enabled(self, enabled):
        if winreg is None:
            return False
        try:
            if enabled:
                python = Path(sys.executable)
                pythonw = python.with_name("pythonw.exe")
                executable = pythonw if pythonw.is_file() else python
                command = subprocess.list2cmdline([str(executable), str(ROOT / "stt_qt.py")])
                if len(command) > 260:
                    return False
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, AUTOSTART_VALUE, 0, winreg.REG_SZ, command)
            else:
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
                        winreg.DeleteValue(key, AUTOSTART_VALUE)
                except FileNotFoundError:
                    pass
        except OSError:
            logger.exception("Windows-Autostart konnte nicht geändert werden")
            return False
        return True

    @Slot(result=bool)
    def media_pause_enabled(self): return self.settings.get("pause_media", False)

    @Slot(result=bool)
    def exclusive_microphone_enabled(self): return sys.platform == "win32" and self.settings.get("exclusive_microphone", False)

    @Slot(bool)
    def set_exclusive_microphone_enabled(self, enabled):
        self.settings["exclusive_microphone"] = enabled
        self._save()

    @Slot(bool)
    def set_media_pause_enabled(self, enabled):
        self.settings["pause_media"] = enabled
        self._save()
        self.stateChanged.emit("Medienpause aktiviert" if enabled else "Medienpause deaktiviert")

    @Slot(result=str)
    def audio_duck_mode(self): return self.settings.get("audio_duck", "Aus")

    @Slot(str)
    def set_audio_duck_mode(self, mode):
        allowed = {"Aus", "Leiser – 30 %", "Leiser – 20 %", "Stumm"}
        if mode in allowed:
            self.settings["audio_duck"] = mode
            self._save()
            self.stateChanged.emit("Audio während Aufnahme: " + mode)

    @Slot(result=str)
    def current_source(self): return self.settings.get("transcription_source", "Groq (schnell & genau)")

    @Slot(result=str)
    def current_api_key(self): return self.settings.get("groq_api_key", "")

    @Slot(result=str)
    def current_groq_model(self):
        model = self.settings.get("groq_model")
        return model if model in GROQ_MODELS else GROQ_DEFAULT_MODEL

    @Slot(result=str)
    def current_local_model(self):
        return self.settings.get("model", "base")

    @Slot(str, str)
    def add_rule(self, spoken, written):
        if spoken.strip() and written.strip():
            self.settings.setdefault("replacements", {})[spoken.strip()] = written.strip(); self._save(); self.rulesChanged.emit()

    @Slot(str)
    def delete_rule(self, spoken):
        self.settings.get("replacements", {}).pop(spoken, None); self._save(); self.rulesChanged.emit()

    @Slot(str, result=bool)
    def copy_text(self, text):
        if not text.strip():
            return False
        try:
            DesktopApp.copy_only(text)
            self.stateChanged.emit("Text in die Zwischenablage kopiert")
            return True
        except Exception as error:
            self.stateChanged.emit(f"Kopieren fehlgeschlagen: {error}")
            return False

    @Slot(str, str, str, str)
    def save_settings(self, source, key, groq_model, local_model):
        self.settings["transcription_source"] = source
        self.settings["groq_api_key"] = key.strip()
        if groq_model in GROQ_MODELS:
            self.settings["groq_model"] = groq_model
        if local_model in LOCAL_MODELS:
            self.settings["model"] = local_model
        self._save(); self.stateChanged.emit("Einstellungen gespeichert")

    @Slot(result=bool)
    def onboarding_needed(self):
        return not self.settings.get("onboarding_completed", False)

    @Slot()
    def finish_onboarding(self):
        self.settings["onboarding_completed"] = True
        self._save()

    @Slot(str, str)
    def complete_onboarding(self, source, key):
        self.settings["transcription_source"] = source
        self.settings["groq_api_key"] = key.strip()
        self.settings["onboarding_completed"] = True
        self._save()
        self.stateChanged.emit("Einrichtung abgeschlossen – Speech to Text ist bereit")

    @Slot()
    def open_microphone_settings(self):
        QDesktopServices.openUrl(QUrl("x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone" if sys.platform == "darwin" else "ms-settings:privacy-microphone"))

    @Slot()
    def open_groq_keys(self):
        QDesktopServices.openUrl(QUrl("https://console.groq.com/keys"))

    @Slot()
    def test_microphone(self):
        if self._update_status.get("state") == "installing":
            return
        if self.recording or self._processing or self._retrying_history_index >= 0 or self._microphone_test_active:
            return
        try:
            self.recorder.start(exclusive=self.exclusive_microphone_enabled())
            self._microphone_test_active = True
            self.stateChanged.emit("Mikrofon wird getestet – sprich kurz etwas …")
            QTimer.singleShot(1500, self._finish_microphone_test)
        except Exception as error:
            self.stateChanged.emit(str(error) if isinstance(error, ExclusiveMicrophoneError)
                                   else f"Mikrofon wurde nicht erkannt: {error}")

    def _finish_microphone_test(self):
        try:
            self.recorder.stop()
            self.recorder.frames = []
            self.stateChanged.emit("Mikrofon erkannt – Test erfolgreich")
        except Exception as error:
            self.stateChanged.emit(f"Mikrofontest fehlgeschlagen: {error}")
        finally:
            self._microphone_test_active = False

    @Slot()
    def show_main(self):
        if self.window:
            if self.window.visibility() in (QWindow.Minimized, QWindow.Hidden):
                self.window.showNormal()
                self._fit_window_on_screen(force_center=not self._window_positioned)
            self.window.raise_()
            self.window.requestActivate()

    @Slot()
    def show_maximized(self):
        if self.window:
            self.window.showMaximized()
            self.window.raise_()
            self.window.requestActivate()

    @Slot()
    def hide_main(self):
        if self.window:
            self.window.showMinimized()

    def attach_window(self, window):
        self.window = window
        if APP_ICON.exists():
            window.setIcon(QIcon(str(APP_ICON)))
        window.visibilityChanged.connect(self._sync_orb_visibility)
        window.windowStateChanged.connect(self._sync_orb_visibility)
        window.activeChanged.connect(self._on_window_active_changed)

    def _on_window_active_changed(self):
        if self.window.isActive():
            self._focus_check.stop()
            self._sync_orb_visibility()
        else:
            # Kurze Fokuswechsel sollen das Widget nicht aufflackern lassen.
            self._focus_check.start()

    def _sync_orb_visibility(self, *_):
        if self._closing:
            return
        show_orb = (self._active if sys.platform == "darwin" else self.window.isVisible() and (
            self.window.visibility() == QWindow.Minimized or not self.window.isActive()
        ))
        created = show_orb and self.orb is None
        if created:
            self.orb = StatusOrb(self)
        if self.orb:
            self.orb.set_shown(show_orb)
            if created and self._accessibility_granted is False:
                self.orb.show_accessibility_warning()

    def _fit_window_on_screen(self, force_center=False):
        """Hält das Fenster innerhalb des nutzbaren Bereichs (inklusive Taskleiste)."""
        if not self.window:
            return
        screen = self.window.screen() or self.app.primaryScreen()
        area = screen.availableGeometry()
        margin = 24
        max_width = max(400, area.width() - margin * 2)
        max_height = max(520, area.height() - margin * 2)
        width = min(self.window.width(), max_width)
        height = min(self.window.height(), max_height)
        self.window.setWidth(width)
        self.window.setHeight(height)
        x, y = self.window.x(), self.window.y()
        outside = x < area.x() or y < area.y() or x + width > area.right() + 1 or y + height > area.bottom() + 1
        if force_center or outside:
            self.window.setX(area.x() + (area.width() - width) // 2)
            self.window.setY(area.y() + (area.height() - height) // 2)
        self._window_positioned = True

    @Slot()
    def quit(self):
        self._closing = True
        self.cancel_github_login()
        if self._live_dictation:
            self._live_dictation.cancel()
        self._active = False
        self._recording_event.set()
        if self._hotkey_listener:
            self._hotkey_listener.stop()
        try:
            self.recorder.close()
        except Exception:
            logger.exception("Mikrofon konnte beim Beenden nicht freigegeben werden")
        self.ducker.restore()
        self.media.close()
        try: self._instance_socket.close()
        except Exception: pass
        self._focus_check.stop()
        if self.orb:
            self.orb.set_shown(False)
            self.orb.error_popup.close()
            self.orb.close()
        if self.tray: self.tray.hide()
        self.app.quit()


def main():
    ready_file = os.environ.pop("STT_UPDATE_READY_FILE", "")
    os.environ.pop("STT_UPDATE_OWNED_LAUNCH", None)
    # Der native Windows-Control-Stil legt beim Hover eine helle Fläche über
    # individuell gestaltete QML-Buttons. Basic respektiert unsere Hintergründe.
    QQuickStyle.setStyle("Basic")
    # Ohne App-ID ordnet Windows das von pythonw gestartete Fenster Python zu.
    # Eine feste ID gibt dem Qt-Fenster dieselbe Identität wie der Desktop-App.
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass
    app = QApplication(sys.argv)
    if APP_ICON.exists(): app.setWindowIcon(QIcon(str(APP_ICON)))
    backend = Backend(app)
    if not backend._active:
        return 0
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("isMacOS", sys.platform == "darwin")
    engine.load(QUrl.fromLocalFile(str(ROOT / "stt.qml")))
    if not engine.rootObjects(): return 1
    backend.attach_window(engine.rootObjects()[0])
    # QSystemTrayIcon ist der Windows-kompatible Kanal für Toast-/Balloon-
    # Benachrichtigungen. Ohne ein sichtbares Tray-Icon werden diese von
    # Windows für klassische Desktop-Anwendungen häufig unterdrückt.
    backend.tray = QSystemTrayIcon(app.windowIcon(), app)
    backend.tray.setToolTip("Speech to Text")
    backend.tray.show()
    backend._fit_window_on_screen(force_center=True)
    if sys.platform == "darwin":
        backend.show_main()
    else:
        backend.hide_main()
    if ready_file:
        QTimer.singleShot(0, backend, lambda: backend.acknowledge_update(ready_file))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())


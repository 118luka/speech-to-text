"""Qt/QML-Oberfläche für Speech to Text – die Audio-Logik bleibt lokal in Python."""

from __future__ import annotations

import ctypes
import asyncio
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
import json
import re
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout

from stt import APP_ICON, CACHE, CONFIG, FILLERS, RECORDINGS, AudioDucker, DesktopApp, Recorder, SINGLE_INSTANCE_PORT, load_whisper_model, logger, read_config
from update_manager import UpdateManager


ROOT = Path(__file__).parent.resolve()
GROQ_CHUNK_SECONDS = 180
# Deutlich unter dem 25-MB-Upload-Limit, damit Multipart-Overhead nicht stört.
GROQ_CHUNK_MAX_BYTES = 20 * 1024 * 1024
HISTORY_PAGE_SIZE = 10


class MediaPlaybackController:
    """Pausiert nur Medien, die beim Aufnahmestart tatsächlich liefen."""

    def __init__(self):
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt-media")
        self._paused_source_id = None

    def pause(self):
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


class StatusOrb(QWidget):
    """Das kleine, runde Audio-Symbol unten rechts."""
    def __init__(self, backend: "Backend"):
        super().__init__()
        self.backend = backend
        self.mode = "ready"
        self._visual_timer = QTimer(self)
        self._visual_timer.setInterval(55)
        self._visual_timer.timeout.connect(self.update)
        self.setFixedSize(58, 58)
        # Ein Tool-Fenster kann Windows beim Wechsel zu einer anderen App
        # ausblenden. Ein eigenständiges, nicht aktivierendes Fenster bleibt
        # sichtbar, ohne beim Einblenden den Eingabefokus zu übernehmen.
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - 78, screen.bottom() - 84)
        backend.modeChanged.connect(self.set_mode)
        self._topmost_timer = QTimer(self)
        self._topmost_timer.setInterval(2000)
        self._topmost_timer.timeout.connect(self._keep_on_top)
        self._topmost_timer.start()
        self.error_popup = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.error_popup.setAttribute(Qt.WA_ShowWithoutActivating)
        self.error_popup.setStyleSheet("QWidget { background: #202a33; color: white; border-radius: 12px; } QPushButton { background: #3866e8; padding: 8px; border-radius: 8px; } QPushButton:hover { background: #547ef2; }")
        layout = QVBoxLayout(self.error_popup)
        self.error_label = QLabel("Fehler aufgetreten")
        self.error_label.setWordWrap(True)
        layout.addWidget(self.error_label)
        buttons = QHBoxLayout()
        self.retry_button = QPushButton("Erneut versuchen")
        self.retry_button.clicked.connect(backend.retry_last_error)
        buttons.addWidget(self.retry_button)
        close_button = QPushButton("Schließen")
        close_button.clicked.connect(self.error_popup.hide)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
        self.error_popup.setFixedWidth(300)
        backend.errorOccurred.connect(self.show_error)

    def show_error(self, message, retryable):
        self.error_label.setText("Fehler aufgetreten: " + message)
        self.retry_button.setVisible(retryable)
        self.error_popup.adjustSize()
        area = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        self.error_popup.move(max(area.left(), self.x() - self.error_popup.width() - 10), max(area.top(), min(self.y(), area.bottom() - self.error_popup.height())))
        self.error_popup.show()
        self.error_popup.raise_()

    def _keep_on_top(self):
        if not self.isVisible():
            self.show()
        # Andere Always-on-top-Fenster können den Punkt überdecken. Ohne
        # Aktivierung erneut an die Spitze der Topmost-Gruppe setzen.
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SetWindowPos(self.winId().__int__(), wintypes.HWND(-1), 0, 0, 0, 0, 0x0013)

    def set_mode(self, mode: str):
        self.mode = mode
        if mode == "recording":
            self._visual_timer.start()
        else:
            self._visual_timer.stop()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.backend.show_main()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        colors = {
            "recording": "#ef495a", "working": "#456cf4", "error": "#c8475b",
            "suggestion": "#8b62df", "microphone_warning": "#eaa93d",
        }
        color = QColor(colors.get(self.mode, "#20b978"))
        painter.setBrush(color)
        painter.setPen(QPen(QColor("#8bf0c1") if self.mode == "ready" else color.lighter(140), 2))
        painter.drawEllipse(4, 4, 50, 50)
        painter.setPen(QPen(QColor("white"), 3, Qt.SolidLine, Qt.RoundCap))
        if self.mode == "recording":
            # Jede Säule basiert auf der tatsächlich aufgenommenen
            # Mikrofonlautstärke der letzten Millisekunden.
            levels = list(self.backend.recorder.waveform)[-14:]
            if not levels:
                levels = [0.0]
            count = len(levels)
            for index, level in enumerate(levels):
                x = 13 + (index + .5) * 32 / count
                height = 3 + min(19, int((level ** .5) * 180))
                painter.drawLine(int(x), 29 - height // 2, int(x), 29 + height // 2)
        elif self.mode == "working":
            painter.drawArc(18, 18, 22, 22, 35 * 16, 260 * 16)
        elif self.mode == "microphone_warning":
            # Kein sicherer Beweis für ein stummes Mikrofon, aber ein klarer
            # Hinweis, dass seit dem Aufnahmestart kein Eingangssignal ankommt.
            painter.setPen(QPen(QColor("#1b2026"), 4, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(29, 16, 29, 32)
            painter.setBrush(QColor("#1b2026")); painter.setPen(Qt.NoPen)
            painter.drawEllipse(27, 38, 4, 4)
        else:
            painter.setBrush(QColor("white")); painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(24, 15, 10, 17, 5, 5)
            painter.setPen(QPen(QColor("white"), 2, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(19, 22, 20, 17, 0, -180 * 16)
            painter.drawLine(29, 39, 29, 43); painter.drawLine(23, 43, 35, 43)


class Backend(QObject):
    stateChanged = Signal(str)
    transcriptChanged = Signal(str)
    recordingChanged = Signal(bool)
    modeChanged = Signal(str)
    historyChanged = Signal()
    rulesChanged = Signal()
    requestToggle = Signal()
    requestCancel = Signal()
    requestShow = Signal()
    requestSuggestion = Signal(str, str)
    errorOccurred = Signal(str, bool)
    correctionSuggestionChanged = Signal()
    retryStateChanged = Signal()
    updateStatusChanged = Signal()

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.settings = read_config()
        self.recorder = Recorder()
        self.ducker = AudioDucker()
        self.media = MediaPlaybackController()
        self.model = None
        self.model_name = None
        self.recording = False
        self.correction_token = 0
        self.suggestion = None
        self._last_error_entry = None
        # Lange Transkripte sind für QML deutlich teurer als das Einlesen der
        # Einstellungsdatei. Deshalb geben wir beim Start nur eine kleine,
        # aktuelle Seite an die UI und erweitern sie ausschließlich auf Klick.
        self._history_visible_count = HISTORY_PAGE_SIZE
        self._retrying_history_index = -1
        self._microphone_test_active = False
        self._microphone_watch_token = 0
        self.updater = UpdateManager(ROOT)
        self._update_status = {"state": "checking", "message": "Update-Status wird geprüft …"}
        self._window_positioned = False
        self.window = None
        self.orb = None
        # Windows zeigt Benachrichtigungen für klassische Desktop-Apps über
        # das System-Tray an. Das Icon entspricht bewusst dem App-Icon und
        # bleibt klein im ausgeblendeten Tray-Bereich, während der Punkt unten
        # rechts weiterhin die eigentliche Schnellsteuerung ist.
        self.tray = None
        self.requestToggle.connect(self.toggle)
        self.requestCancel.connect(self.cancel)
        self.requestShow.connect(self.show_main)
        self.requestSuggestion.connect(self._set_suggestion)
        self._instance_socket = None
        self._active = self._claim_instance()
        if self._active:
            threading.Thread(target=self._listen_for_second_start, daemon=True).start()
            threading.Thread(target=self._hotkey_loop, daemon=True).start()
            threading.Thread(target=self._escape_watch_loop, daemon=True).start()
            threading.Thread(target=self._check_updates, daemon=True).start()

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
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, 0x0002, 0x20):
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:
                self.requestToggle.emit()
        user32.UnregisterHotKey(None, 1)

    def _escape_watch_loop(self):
        """Esc wird systemweit erkannt, ohne es anderen Programmen wegzunehmen."""
        user32 = ctypes.windll.user32
        vk_escape = 0x1B
        was_down = False
        while self._active:
            is_down = bool(user32.GetAsyncKeyState(vk_escape) & 0x8000)
            if is_down and not was_down and self.recording:
                self.requestCancel.emit()
            was_down = is_down
            time.sleep(0.03)

    def _check_updates(self, interactive=False):
        self._update_status = self.updater.check(interactive=interactive)
        self.updateStatusChanged.emit()

    @Slot()
    def check_for_updates(self):
        self._update_status = {"state": "checking", "message": "Es wird nach Updates gesucht …"}
        self.updateStatusChanged.emit()
        threading.Thread(target=self._check_updates, kwargs={"interactive": True}, daemon=True).start()

    @Slot(result="QVariantMap")
    def update_status(self):
        return self._update_status

    @Slot()
    def install_update(self):
        if self.updater.start_update(os.getpid()):
            self._update_status = {"state": "installing", "message": "Update wird installiert …"}
            self.updateStatusChanged.emit()
            self.quit()
        else:
            self._update_status = {"state": "error", "message": "Das Update konnte nicht gestartet werden."}
            self.updateStatusChanged.emit()

    @Slot()
    def toggle(self):
        if self.recording:
            self.recording = False
            self._microphone_watch_token += 1
            self.ducker.restore()
            self.media.resume()
            self.recordingChanged.emit(False)
            self.modeChanged.emit("working")
            self.stateChanged.emit("Text wird verarbeitet …")
            threading.Thread(target=self._transcribe, daemon=True).start()
            return
        try:
            DesktopApp.clear_clipboard()
            self.recorder.start()
            self.ducker.apply(self.settings.get("audio_duck", "Aus"))
            if self.settings.get("pause_media", False):
                self.media.pause()
            self.recording = True
            self._microphone_watch_token += 1
            watch_token = self._microphone_watch_token
            self.recordingChanged.emit(True)
            self.modeChanged.emit("recording")
            self.stateChanged.emit("Aufnahme läuft")
            threading.Thread(target=self._watch_microphone_signal, args=(watch_token,), daemon=True).start()
        except Exception as error:
            logger.exception("Aufnahme konnte nicht gestartet werden")
            self.errorOccurred.emit("Aufnahme konnte nicht gestartet werden.", False)
            self.media.resume()
            self.stateChanged.emit(f"Mikrofonfehler: {error}")
            self.modeChanged.emit("error")

    @Slot()
    def cancel(self):
        """Esc beendet eine Aufnahme ohne Einfügen, behält das Audio aber für später."""
        if not self.recording:
            return
        try:
            self.recording = False
            self._microphone_watch_token += 1
            self.ducker.restore()
            self.media.resume()
            audio_file = self.recorder.stop_to_file()
            audio_name = DesktopApp.archive_audio(audio_file)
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

    def _watch_microphone_signal(self, token):
        """Warnt erst nach einigen Sekunden ohne jedes Eingangssignal.

        Stille und ein stummgeschaltetes Mikrofon lassen sich technisch nicht
        zuverlässig unterscheiden. Deshalb ist dies bewusst eine Warnung und
        kein Fehlerzustand: Sprechen hebt sie sofort wieder auf.
        """
        quiet_since = time.monotonic()
        warning_visible = False
        while self.recording and token == self._microphone_watch_token:
            if self.recorder.level >= 0.00035:
                quiet_since = time.monotonic()
                if warning_visible:
                    warning_visible = False
                    self.modeChanged.emit("recording")
                    self.stateChanged.emit("Aufnahme läuft")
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
            raw = self._transcribe_audio(audio_file, self.settings.get("transcription_source", "Groq (schnell & genau)"))
            output = self._clean(raw)
            if not output:
                raise RuntimeError("Kein Text erkannt")
            DesktopApp.copy_and_paste(output)
            audio_name = DesktopApp.archive_audio(audio_file)
            self.settings.setdefault("history", []).insert(0, {"at": time.time(), "text": output, "audio": audio_name, "duration": self.recorder.duration, "status": "fertig"})
            self._save()
            self.transcriptChanged.emit(output)
            self.historyChanged.emit()
            self.stateChanged.emit("Fertig · Text eingefügt")
            self.modeChanged.emit("ready")
            self.start_correction_watch(output)
        except Exception as error:
            logger.exception("Transkription oder Einfügen fehlgeschlagen")
            entry = None
            if audio_file and audio_file.exists():
                audio_name = DesktopApp.archive_audio(audio_file)
                entry = {"at": time.time(), "text": output, "audio": audio_name, "duration": self.recorder.duration, "status": "fehlgeschlagen", "error": str(error)}
                self.settings.setdefault("history", []).insert(0, entry)
                self._save(); self.historyChanged.emit()
            self._last_error_entry = entry
            self.errorOccurred.emit("Text konnte nicht eingefügt werden." if output else "Transkription fehlgeschlagen.", bool(entry and (output or entry.get("audio"))))
            self.stateChanged.emit(f"Fehler: {error}")
            self.modeChanged.emit("error")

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

    def _transcribe_audio(self, audio_file: Path, source: str):
        if source == "Lokal (Whisper)":
            choice = self.settings.get("model", "small")
            if self.model_name != choice:
                self.stateChanged.emit(f"Aktiviere {choice} im Arbeitsspeicher …")
                self.model = load_whisper_model(choice, download_root=str(CACHE))
                self.model_name = choice
            return self.model.transcribe(str(audio_file), language="de", fp16=False, temperature=0, verbose=None)["text"]
        return self._groq(audio_file)

    @Slot(int, str)
    def retry(self, history_index, source):
        if self._retrying_history_index >= 0:
            self.stateChanged.emit("Eine erneute Transkription läuft bereits")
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
        threading.Thread(target=self._retry_audio, args=(history_index, audio_path, source), daemon=True).start()

    def _retry_audio(self, history_index, audio_path, source):
        try:
            output = self._clean(self._transcribe_audio(audio_path, source))
            if not output:
                raise RuntimeError("Kein Text erkannt")
            item = self.settings["history"][history_index]
            item["text"] = output; item["status"] = "fertig"; item.pop("error", None)
            self._save(); self.historyChanged.emit(); self.transcriptChanged.emit(output)
            self.stateChanged.emit("Erneute Transkription fertig"); self.modeChanged.emit("ready")
        except Exception as error:
            logger.exception("Erneute Transkription fehlgeschlagen")
            item = self.settings["history"][history_index]
            item["status"] = "fehlgeschlagen"; item["error"] = str(error)
            self._save(); self.historyChanged.emit()
            self._last_error_entry = item
            self.errorOccurred.emit("Erneute Transkription fehlgeschlagen.", True)
            self.stateChanged.emit(f"Erneuter Versuch fehlgeschlagen: {error}"); self.modeChanged.emit("error")
        finally:
            self._retrying_history_index = -1
            self.retryStateChanged.emit()

    def _groq(self, audio_file: Path):
        key = self.settings.get("groq_api_key", "").strip()
        if not key:
            raise RuntimeError("Groq API-Schlüssel fehlt")
        terms = [written for _spoken, written in self.settings.get("replacements", {}).items()]
        prompt = "Deutsch. Wichtige Schreibweisen: " + ", ".join(terms[:40]) if terms else "Deutsch."

        # Lange Recorder-Dateien sind WAV-Dateien. Sie werden vor dem Upload
        # gesplittet, weil Groq im Free-Tier pro Datei maximal 25 MB annimmt.
        if audio_file.suffix.lower() == ".wav" and self._wav_needs_chunking(audio_file):
            with tempfile.TemporaryDirectory(prefix="speech-to-text-") as folder:
                chunks = self._split_wav(audio_file, Path(folder))
                texts = []
                for index, chunk in enumerate(chunks, start=1):
                    self.stateChanged.emit(f"Transkribiere Teil {index} von {len(chunks)} …")
                    # Die letzten Wörter helfen dem Modell am Übergang zweier Teile.
                    continuation = " ".join(texts[-1].split()[-35:]) if texts else ""
                    chunk_prompt = f"{prompt} Fortsetzung: {continuation}" if continuation else prompt
                    texts.append(self._groq_upload(chunk, key, chunk_prompt))
                return self._merge_chunk_texts(texts)
        return self._groq_upload(audio_file, key, prompt)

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

    @staticmethod
    def _groq_upload(audio_file: Path, key: str, prompt: str):
        config = f'header = "Authorization: Bearer {key}"\nheader = "Accept: application/json"\n'
        command = [shutil.which("curl.exe") or "curl.exe", "--config", "-", "--silent", "--show-error", "--fail-with-body", "--max-time", "60", "--form", "model=whisper-large-v3-turbo", "--form", "language=de", "--form", "temperature=0", "--form", f"prompt={prompt}", "--form", f"file=@{audio_file};type=audio/wav", "https://api.groq.com/openai/v1/audio/transcriptions"]
        result = subprocess.run(command, input=config, text=True, encoding="utf-8", errors="replace", capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError("Groq ist gerade nicht erreichbar")
        return json.loads(result.stdout).get("text", "")

    def _clean(self, text):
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
        if not self.settings.get("learning_enabled", True):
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
        CONFIG.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")

    @Slot(result="QVariantList")
    def history(self):
        return self.settings.get("history", [])[:self._history_visible_count]

    @Slot(result=bool)
    def history_has_more(self):
        return len(self.settings.get("history", [])) > self._history_visible_count

    @Slot(result=int)
    def hidden_history_count(self):
        return max(0, len(self.settings.get("history", [])) - self._history_visible_count)

    @Slot()
    def load_more_history(self):
        """Lädt die nächste kleine Verlaufsseite erst auf ausdrücklichen Klick."""
        total = len(self.settings.get("history", []))
        if self._history_visible_count >= total:
            return
        self._history_visible_count = min(total, self._history_visible_count + HISTORY_PAGE_SIZE)
        self.historyChanged.emit()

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
    def media_pause_enabled(self): return self.settings.get("pause_media", False)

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

    @Slot(str, str)
    def save_settings(self, source, key):
        self.settings["transcription_source"] = source
        self.settings["groq_api_key"] = key.strip()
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
        QDesktopServices.openUrl(QUrl("ms-settings:privacy-microphone"))

    @Slot()
    def open_groq_keys(self):
        QDesktopServices.openUrl(QUrl("https://console.groq.com/keys"))

    @Slot()
    def test_microphone(self):
        if self.recording or self._microphone_test_active:
            return
        try:
            self.recorder.start()
            self._microphone_test_active = True
            self.stateChanged.emit("Mikrofon wird getestet – sprich kurz etwas …")
            QTimer.singleShot(1500, self._finish_microphone_test)
        except Exception as error:
            self.stateChanged.emit(f"Mikrofon wurde nicht erkannt: {error}")

    def _finish_microphone_test(self):
        try:
            if self.recorder.stream:
                self.recorder.stream.stop()
                self.recorder.stream.close()
                self.recorder.stream = None
            self.recorder.frames = []
            self.stateChanged.emit("Mikrofon erkannt – Test erfolgreich")
        except Exception as error:
            self.stateChanged.emit(f"Mikrofontest fehlgeschlagen: {error}")
        finally:
            self._microphone_test_active = False

    @Slot()
    def show_main(self):
        if self.window:
            self.window.showNormal()
            self._fit_window_on_screen(force_center=not self._window_positioned)
            self.window.raise_(); self.window.requestActivate()
        # Der Punkt bleibt bewusst sichtbar – auch bei aktivem Hauptfenster.
        if self.orb: self.orb.show()

    @Slot()
    def hide_main(self):
        # Nicht verstecken: minimierte Fenster bleiben in der Windows-Taskleiste.
        if self.window: self.window.showMinimized()
        if self.orb: self.orb.show()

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
        self._active = False
        self.ducker.restore()
        self.media.close()
        try: self._instance_socket.close()
        except Exception: pass
        if self.orb:
            self.orb._topmost_timer.stop()
            self.orb.error_popup.close()
            self.orb.close()
        if self.tray: self.tray.hide()
        self.app.quit()


def main():
    # Der native Windows-Control-Stil legt beim Hover eine helle Fläche über
    # individuell gestaltete QML-Buttons. Basic respektiert unsere Hintergründe.
    QQuickStyle.setStyle("Basic")
    app = QApplication(sys.argv)
    if APP_ICON.exists(): app.setWindowIcon(QIcon(str(APP_ICON)))
    backend = Backend(app)
    if not backend._active:
        return 0
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(QUrl.fromLocalFile(str(ROOT / "stt.qml")))
    if not engine.rootObjects(): return 1
    backend.window = engine.rootObjects()[0]
    backend.orb = StatusOrb(backend)
    # QSystemTrayIcon ist der Windows-kompatible Kanal für Toast-/Balloon-
    # Benachrichtigungen. Ohne ein sichtbares Tray-Icon werden diese von
    # Windows für klassische Desktop-Anwendungen häufig unterdrückt.
    backend.tray = QSystemTrayIcon(app.windowIcon(), app)
    backend.tray.setToolTip("Speech to Text")
    backend.tray.show()
    backend._fit_window_on_screen(force_center=True)
    QTimer.singleShot(120, backend.hide_main)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

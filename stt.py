"""Native Windows-Diktat-App mit globalem Strg+Leertaste-Kürzel."""

from __future__ import annotations

import ctypes
from collections import deque
from difflib import SequenceMatcher
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import wave
try:
    import winsound
except ImportError:
    winsound = None
from ctypes import wintypes
from pathlib import Path

import numpy as np

from groq_dictation import GROQ_DEFAULT_MODEL, GROQ_MODELS
from speech_detection import SAMPLE_RATE


ROOT = Path(__file__).parent.resolve()
DATA_ROOT = Path(os.environ.get("STT_DATA_DIR", str(Path.home() / "Library" / "Application Support" / "Speech to Text"))) if sys.platform == "darwin" else ROOT
DATA_ROOT.mkdir(parents=True, exist_ok=True)
CONFIG = DATA_ROOT / "desktop_settings.json"
LOG = DATA_ROOT / "stt.log"
RECORDINGS = DATA_ROOT / "recordings"
CACHE = Path.home() / ".cache" / "whisper"
LOCAL_MODELS = ("base", "small", "medium", "large-v3")
DEFAULT_AUDIO_RETENTION_DAYS = 7
AUDIO_RETENTION_OPTIONS = (1, 7, 28)
APP_ICON = ROOT / ("stt-icon.png" if sys.platform == "darwin" else "stt-icon.ico")
APP_ID = "fonpilot.speechtotext"
SINGLE_INSTANCE_PORT = 48761
# PortAudio error codes for paInvalidChannelCount and paInvalidSampleRate.
UNSUPPORTED_AUDIO_FORMAT = {-9998, -9997}
FILLERS = [r"\b(?:ähm+|äh|ehm+|ähh+|hm+|mhm)\b", r"\b(?:quasi|sozusagen)\b"]

logging.basicConfig(
    filename=LOG, level=logging.INFO, encoding="utf-8",
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("stt")


class GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


class KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t),
    ]


class InputData(ctypes.Union):
    # MOUSEINPUT legt Größe und Ausrichtung der nativen INPUT-Union fest.
    _fields_ = [("keyboard", KeyboardInput), ("mouse", MouseInput)]


class WindowsInput(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("data", InputData)]


def foreground_paste_target():
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    info = GuiThreadInfo(cbSize=ctypes.sizeof(GuiThreadInfo))
    if not user32.GetGUIThreadInfo(0, ctypes.byref(info)) or not info.hwndActive or not info.hwndFocus:
        return None
    process = wintypes.DWORD()
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    if not user32.GetWindowThreadProcessId(info.hwndActive, ctypes.byref(process)) or process.value == os.getpid():
        return None
    return info.hwndActive, info.hwndFocus


def send_paste_shortcut(target):
    if not target:
        logger.info("Automatisches Einfügen übersprungen: kein externes Eingabefenster")
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    control, paste_key, key_up = 0x11, 0x56, 0x0002
    # Warten, bis Strg+Leertaste und andere Modifikatortasten losgelassen sind.
    deadline = time.monotonic() + .6
    while any(user32.GetAsyncKeyState(key) & 0x8000 for key in (control, 0x20, 0x10, 0x12, 0x5B, 0x5C, paste_key)):
        if time.monotonic() >= deadline:
            logger.info("Automatisches Einfügen übersprungen: Taste noch gedrückt")
            return False
        time.sleep(.02)

    events = (WindowsInput * 4)(
        WindowsInput(1, InputData(keyboard=KeyboardInput(control, 0, 0, 0, 0))),
        WindowsInput(1, InputData(keyboard=KeyboardInput(paste_key, 0, 0, 0, 0))),
        WindowsInput(1, InputData(keyboard=KeyboardInput(paste_key, 0, key_up, 0, 0))),
        WindowsInput(1, InputData(keyboard=KeyboardInput(control, 0, key_up, 0, 0))),
    )
    if foreground_paste_target() != target:
        logger.info("Automatisches Einfügen übersprungen: Eingabefokus hat sich geändert")
        return False
    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(WindowsInput), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    ctypes.set_last_error(0)
    sent = user32.SendInput(len(events), events, ctypes.sizeof(WindowsInput))
    if sent == len(events):
        logger.info("Einfügekürzel an Windows übergeben")
        return True
    logger.warning("Windows hat das Einfügekürzel nur teilweise oder gar nicht angenommen (%s/%s, Fehler %s)",
                   sent, len(events), ctypes.get_last_error())
    if sent:
        # Bei einer Teilübertragung die synthetisch gedrückten Tasten freigeben.
        releases = events[2:] if sent == 2 else events[3:]
        user32.SendInput(len(releases), (WindowsInput * len(releases))(*releases), ctypes.sizeof(WindowsInput))
    return False


def log_unhandled(exception_type, value, traceback):
    logger.critical("Unbehandelter Programmfehler", exc_info=(exception_type, value, traceback))


sys.excepthook = log_unhandled
threading.excepthook = lambda args: log_unhandled(args.exc_type, args.exc_value, args.exc_traceback)


def run_ffmpeg_without_window(*args, **kwargs):
    """Verhindert das kurze Konsolenfenster von FFmpeg unter pythonw."""
    if sys.platform == "win32":
        kwargs.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
    return subprocess.run(*args, **kwargs)


_whisper_module = None


def load_whisper_model(name, *, download_root):
    """Importiert Whisper/Torch erst, wenn die lokale Transkription es braucht."""
    global _whisper_module
    if _whisper_module is None:
        import whisper
        # `whisper.audio` importiert `run` direkt. Diese gezielte Ersetzung
        # betrifft nur das Dekodieren der Audiodatei für Whisper.
        whisper.audio.run = run_ffmpeg_without_window
        _whisper_module = whisper
    return _whisper_module.load_model(name, download_root=download_root)


def read_config():
    defaults = {
        "model": "base", "transcription_source": "Groq (schnell & genau)", "groq_api_key": "",
        "audio_duck": "Aus", "pause_media": False, "learning_enabled": True, "voice_commands": True,
        "exclusive_microphone": False,
        "onboarding_completed": False,
        "replacements": {"Asai": "Acai"}, "history": [],
        "audio_retention_days": DEFAULT_AUDIO_RETENTION_DAYS,
    }
    try:
        saved = json.loads(CONFIG.read_text(encoding="utf-8"))
        defaults.update(saved)
    except (OSError, json.JSONDecodeError):
        pass
    return defaults


class ExclusiveMicrophoneError(RuntimeError):
    pass


class Recorder:
    def __init__(self):
        logger.info("STT gestartet")
        self.frames = []
        self.stream = None
        self.level = 0.0
        self.waveform = deque(maxlen=48)
        self.duration = 0.0
        self._stream_lock = threading.Lock()
        self._closed = False
        self._resampler = None

    def prepare(self):
        """Öffnet den ersten Stream, ohne Audio aufzunehmen."""
        with self._stream_lock:
            if not self._closed and self.stream is None:
                self.stream = self._open_stream()

    def _open_stream(self):
        import sounddevice as sd

        try:
            return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=self._capture)
        except sd.PortAudioError as error:
            if sys.platform != "darwin" or len(error.args) < 2 or error.args[1] not in UNSUPPORTED_AUDIO_FORMAT:
                raise
        info = sd.query_devices(kind="input")
        rate = info["default_samplerate"]
        channels = max(1, min(2, info["max_input_channels"]))
        from soxr import ResampleStream
        resampler = ResampleStream(rate, SAMPLE_RATE, 1, dtype="float32") if rate != SAMPLE_RATE else None
        def capture(data, frames, time_info, status):
            mono = data.mean(axis=1, keepdims=True) if channels > 1 else data
            if resampler is not None:
                mono = resampler.resample_chunk(mono)
            self._capture(mono, frames, time_info, status)
        stream = sd.InputStream(samplerate=rate, channels=channels, dtype="float32", callback=capture)
        self._resampler = resampler
        return stream

    def _open_exclusive_stream(self):
        import sounddevice as sd

        wasapi = next((api for api in sd.query_hostapis() if api["name"] == "Windows WASAPI"), None)
        if wasapi is None or wasapi["default_input_device"] < 0:
            raise ExclusiveMicrophoneError("Windows hat kein Standardmikrofon für den Exklusivmodus.")

        device = wasapi["default_input_device"]
        options = dict(device=device, dtype="float32", extra_settings=sd.WasapiSettings(exclusive=True))
        try:
            return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, callback=self._capture, **options)
        except sd.PortAudioError as error:
            # Nur bei einem nicht unterstützten Format auf die Geräterate ausweichen.
            if len(error.args) < 2 or error.args[1] not in UNSUPPORTED_AUDIO_FORMAT:
                raise

        info = sd.query_devices(device)
        rate = info["default_samplerate"]
        for channels in sorted({1, info["max_input_channels"]}):
            resampler = None
            if rate != SAMPLE_RATE:
                from soxr import ResampleStream

                resampler = ResampleStream(rate, SAMPLE_RATE, 1, dtype="float32")

            def capture(data, frames, time_info, status):
                mono = data.mean(axis=1, keepdims=True) if channels > 1 else data
                if resampler is not None:
                    mono = resampler.resample_chunk(mono)
                self._capture(mono, frames, time_info, status)

            try:
                stream = sd.InputStream(samplerate=rate, channels=channels, callback=capture, **options)
            except sd.PortAudioError as error:
                if channels == info["max_input_channels"] or len(error.args) < 2 or error.args[1] not in UNSUPPORTED_AUDIO_FORMAT:
                    raise
            else:
                self._resampler = resampler
                return stream

    def start(self, *, exclusive=False):
        import sounddevice as sd

        with self._stream_lock:
            if self._closed:
                raise RuntimeError("Das Mikrofon wurde bereits geschlossen.")
            self.frames = []
            self.level = 0.0
            self.waveform.clear()
            if exclusive:
                self._close_stream()
                try:
                    self.stream = self._open_exclusive_stream()
                    self.stream.start()
                except Exception as error:
                    self._close_stream()
                    if not isinstance(error, sd.PortAudioError):
                        raise
                    raise ExclusiveMicrophoneError(
                        "Exklusiver Mikrofonzugriff nicht verfügbar. Prüfe in Windows den Exklusivmodus "
                        "und den Vorrang für exklusive Anwendungen."
                    ) from error
                return

            prepared = self.stream is not None
            if not prepared:
                self.stream = self._open_stream()
            try:
                self.stream.start()
            except sd.PortAudioError:
                self._close_stream()
                if not prepared:
                    raise
                # Das beim App-Start geöffnete Gerät kann inzwischen getrennt sein.
                self.stream = self._open_stream()
                try:
                    self.stream.start()
                except sd.PortAudioError:
                    self._close_stream()
                    raise

    def _close_stream(self):
        stream, self.stream = self.stream, None
        self._resampler = None
        if stream is not None:
            stream.close()

    def _capture(self, data, frames, time_info, status):
        if not len(data):
            return
        self.frames.append(data.copy())
        self.level = float(np.sqrt(np.mean(np.square(data))))
        # Kurze tatsächliche RMS-Ausschnitte für die Live-Wellenform im Orb.
        # Es werden nur Pegelwerte, kein weiteres Audio gespeichert.
        for part in np.array_split(data[:, 0], min(6, len(data))):
            self.waveform.append(float(np.sqrt(np.mean(np.square(part)))))

    def stop(self):
        with self._stream_lock:
            if self.stream is not None:
                resampler = self._resampler
                try:
                    if self.stream.active:
                        self.stream.stop()
                finally:
                    self._close_stream()
                if resampler is not None:
                    tail = resampler.resample_chunk(np.empty((0, 1), dtype=np.float32), last=True)
                    self._capture(tail, len(tail), None, None)

    def is_active(self):
        with self._stream_lock:
            return self.stream is not None and self.stream.active

    def close(self):
        with self._stream_lock:
            self._closed = True
            self._close_stream()

    def stop_to_file(self) -> Path:
        self.stop()
        frames, self.frames = self.frames, []
        self.duration = sum(len(frame) for frame in frames) / SAMPLE_RATE
        path = DATA_ROOT / "last_recording.wav"
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(SAMPLE_RATE)
            for frame in frames:
                pcm = (np.clip(frame, -1, 1) * 32767).astype(np.int16)
                output.writeframesraw(pcm.tobytes())
        return path


class AudioDucker:
    """Senkt die Windows-Gesamtlautstärke nur für die Dauer der Aufnahme."""
    FACTORS = {"Leiser – 30 %": 0.30, "Leiser – 20 %": 0.20}

    def __init__(self):
        self.volume = None
        self.previous_level = None
        self.previous_mute = None

    def apply(self, mode):
        if mode == "Aus" or sys.platform != "win32":
            return
        from pycaw.pycaw import AudioUtilities
        volume = AudioUtilities.GetSpeakers().EndpointVolume
        previous_level = volume.GetMasterVolumeLevelScalar()
        previous_mute = bool(volume.GetMute())
        self.volume, self.previous_level, self.previous_mute = volume, previous_level, previous_mute
        if mode == "Stumm":
            self.volume.SetMute(1, None)
        else:
            self.volume.SetMasterVolumeLevelScalar(self.previous_level * self.FACTORS[mode], None)
        logger.info("Audio-Absenkung aktiv: %s", mode)

    def restore(self):
        if self.volume is None:
            return
        try:
            self.volume.SetMasterVolumeLevelScalar(self.previous_level, None)
            self.volume.SetMute(int(self.previous_mute), None)
            logger.info("Ursprüngliche Systemlautstärke wiederhergestellt")
        finally:
            self.volume = None
            self.previous_level = None
            self.previous_mute = None


class DesktopApp:
    def __init__(self):
        # Die alte Tk-Oberfläche gehört nicht zum Qt-Startpfad und wird daher
        # nur geladen, falls diese Legacy-Klasse wirklich gestartet wird.
        global tk, ttk, ctk
        import tkinter as tk
        from tkinter import ttk
        import customtkinter as ctk
        self.instance_socket = None
        self.instance_active = False
        self.is_secondary_instance = not self.acquire_single_instance()
        if self.is_secondary_instance:
            return
        self.settings = read_config()
        self.model = None
        self.model_name = None
        self.recording = False
        self.recorder = Recorder()
        self.audio_ducker = AudioDucker()
        self.correction_token = 0
        self.suggestion = None
        self.current_page = "dashboard"
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
        self.root = ctk.CTk()
        self.root.title("Speech to Text · STT")
        if APP_ICON.exists():
            self.root.iconbitmap(str(APP_ICON))
        self.root.geometry("1180x780")
        self.root.minsize(920, 650)
        self.source_var = tk.StringVar(value=self.settings.get("transcription_source", "Groq (schnell & genau)"))
        self.model_var = tk.StringVar(value=self.settings.get("model", "small"))
        self.groq_key_var = tk.StringVar(value=self.settings.get("groq_api_key", ""))
        self.duck_var = tk.StringVar(value=self.settings.get("audio_duck", "Aus"))
        self.learn_var = tk.BooleanVar(value=self.settings.get("learning_enabled", True))
        self.commands_var = tk.BooleanVar(value=self.settings.get("voice_commands", True))
        self.apply_theme()
        # Das X beendet die App vollständig; minimiert wird weiterhin nur über
        # das schwebende Audio-Symbol bzw. dessen Kontextmenü.
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.report_callback_exception = log_unhandled
        self.build_dashboard()
        self.build_indicator()
        threading.Thread(target=self.hotkey_loop, daemon=True).start()
        self.instance_active = True
        threading.Thread(target=self.single_instance_listener, daemon=True).start()
        self.root.after_idle(self.hide_main)

    def acquire_single_instance(self):
        """Reserviert einen lokalen Port. Ein zweiter Start öffnet die erste App."""
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            server.bind(("127.0.0.1", SINGLE_INSTANCE_PORT))
            server.listen(2)
            server.settimeout(.5)
            self.instance_socket = server
            return True
        except OSError:
            server.close()
            try:
                with socket.create_connection(("127.0.0.1", SINGLE_INSTANCE_PORT), timeout=.7) as client:
                    client.sendall(b"show")
            except OSError:
                pass
            return False

    def single_instance_listener(self):
        while self.instance_active:
            try:
                client, _address = self.instance_socket.accept()
                with client:
                    client.recv(32)
                self.root.after(0, self.show_main)
            except socket.timeout:
                continue
            except (OSError, tk.TclError):
                break

    def apply_theme(self):
        """Dunkles, kontrastreiches Erscheinungsbild ohne Zusatzbibliothek."""
        self.root.configure(bg="#091128")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background="#091128")
        style.configure("TLabel", background="#091128", foreground="#f5f7ff", font=("Segoe UI", 10))
        style.configure("TButton", background="#182344", foreground="#eaf0ff", borderwidth=0, padding=(13, 9), font=("Segoe UI", 10, "bold"))
        style.map("TButton", background=[("active", "#293a6e"), ("pressed", "#1a2956")])
        style.configure("Accent.TButton", background="#3566ff", foreground="white", padding=(17, 11), font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#4e79ff"), ("pressed", "#254bc9")])
        style.configure("TCombobox", fieldbackground="#111b38", background="#1a2850", foreground="#f4f7ff", arrowcolor="#86a4ff", padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", "#111b38")], foreground=[("readonly", "#f4f7ff")])
        style.configure("TEntry", fieldbackground="#111b38", foreground="#f4f7ff", insertcolor="white", bordercolor="#304372", padding=7)
        style.map("TEntry", bordercolor=[("focus", "#5d87ff")])

    def build_page_shell(self, active, title, subtitle):
        """Modernes, responsives Grundlayout ohne Canvas-Klickflächen."""
        shell = ctk.CTkFrame(self.root, fg_color="#07101f", corner_radius=0)
        shell.pack(fill="both", expand=True)
        shell.grid_columnconfigure(1, weight=1)
        shell.grid_rowconfigure(0, weight=1)
        self.dashboard = shell

        sidebar = ctk.CTkFrame(shell, width=230, corner_radius=0, fg_color="#0c1628")
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        ctk.CTkLabel(sidebar, text="✦", text_color="#6b8cff", font=("Segoe UI", 30, "bold")).pack(anchor="w", padx=27, pady=(32, 0))
        ctk.CTkLabel(sidebar, text="Speech to Text", text_color="#f5f7ff", font=("Segoe UI", 19, "bold")).pack(anchor="w", padx=27)
        ctk.CTkLabel(sidebar, text="SCHNELL. KLAR. PERSÖNLICH.", text_color="#7182a7", font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=29, pady=(1, 34))
        nav = (("◉", "Aufnahme", "dashboard"), ("▤", "Verlauf", "history"), ("✦", "Wörterbuch", "dictionary"), ("⚙", "Einstellungen", "settings"))
        for icon, label, page in nav:
            selected = page == active
            ctk.CTkButton(
                sidebar, text=f" {icon}    {label}", command=lambda target=page: self.show_page(target),
                anchor="w", height=44, corner_radius=12, font=("Segoe UI", 12, "bold"),
                fg_color="#294bba" if selected else "transparent",
                hover_color="#355bcf" if selected else "#17243d",
                text_color="#ffffff" if selected else "#bdc9e5",
            ).pack(fill="x", padx=18, pady=4)
        shortcut = ctk.CTkFrame(sidebar, fg_color="#111f37", corner_radius=14)
        shortcut.pack(side="bottom", fill="x", padx=18, pady=24)
        ctk.CTkLabel(shortcut, text="STRG + LEERTASTE", text_color="#91aaff", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        ctk.CTkLabel(shortcut, text="Startet und beendet\ndie Aufnahme.", text_color="#91a0bd", justify="left", font=("Segoe UI", 10)).pack(anchor="w", padx=14, pady=(0, 12))

        content = ctk.CTkFrame(shell, fg_color="transparent", corner_radius=0)
        content.grid(row=0, column=1, sticky="nsew", padx=36, pady=30)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(1, weight=1)
        header = ctk.CTkFrame(content, fg_color="transparent", corner_radius=0)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 24))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text=title, text_color="#f7f9ff", font=("Segoe UI", 30, "bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(header, text=subtitle, text_color="#91a0bd", font=("Segoe UI", 12)).grid(row=1, column=0, sticky="w", pady=(3, 0))
        return content

    def build_modern_dashboard(self):
        content = self.build_page_shell("dashboard", "Mach Sprechen einfach.", "Diktiere überall – Text wird direkt eingefügt und kopiert.")
        self.state = tk.StringVar(value="Bereit · Strg + Leertaste")
        self.stats_var = tk.StringVar(value=self.statistics_text())
        body = ctk.CTkFrame(content, fg_color="transparent", corner_radius=0)
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(0, weight=1)

        recording_card = ctk.CTkFrame(body, fg_color="#101c31", corner_radius=20, border_width=1, border_color="#1f3458")
        recording_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        recording_card.grid_columnconfigure(0, weight=1)
        recording_card.grid_rowconfigure(4, weight=1)
        ctk.CTkLabel(recording_card, text="NEUE AUFNAHME", text_color="#8499c8", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w", padx=26, pady=(26, 4))
        ctk.CTkLabel(recording_card, textvariable=self.state, text_color="#f4f7ff", font=("Segoe UI", 17, "bold"), wraplength=520, justify="left").grid(row=1, column=0, sticky="w", padx=26)
        self.record_button = ctk.CTkButton(recording_card, text="●   Aufnahme starten     Strg + Leertaste", command=self.toggle, height=48, corner_radius=14, fg_color="#496dff", hover_color="#6482ff", font=("Segoe UI", 13, "bold"))
        self.record_button.grid(row=2, column=0, sticky="w", padx=26, pady=(22, 26))
        ctk.CTkLabel(recording_card, text="LETZTE TRANSKRIPTION", text_color="#8499c8", font=("Segoe UI", 10, "bold")).grid(row=3, column=0, sticky="w", padx=26, pady=(0, 8))
        self.preview = ctk.CTkTextbox(recording_card, fg_color="#091425", text_color="#eaf0ff", border_width=1, border_color="#263f6d", corner_radius=13, font=("Segoe UI", 13), wrap="word")
        self.preview.grid(row=4, column=0, sticky="nsew", padx=26, pady=(0, 26))

        side = ctk.CTkFrame(body, fg_color="transparent", corner_radius=0)
        side.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        side.grid_rowconfigure(1, weight=1)
        status_card = ctk.CTkFrame(side, fg_color="#15264e", corner_radius=20)
        status_card.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        ctk.CTkLabel(status_card, text="LIVE-STATUS", text_color="#a8baff", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=20, pady=(17, 3))
        ctk.CTkLabel(status_card, textvariable=self.stats_var, text_color="#e3eaff", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=20, pady=(0, 17))
        quick = ctk.CTkFrame(side, fg_color="#101c31", corner_radius=20, border_width=1, border_color="#1f3458")
        quick.grid(row=1, column=0, sticky="nsew")
        ctk.CTkLabel(quick, text="Schnellzugriff", text_color="#f6f8ff", font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=20, pady=(21, 4))
        ctk.CTkLabel(quick, text="Groq verarbeitet Diktate\nonline mit Whisper.", text_color="#9aa9c6", justify="left", font=("Segoe UI", 12)).pack(anchor="w", padx=20)
        ctk.CTkButton(quick, text="Wörterbuch öffnen  →", command=lambda: self.show_page("dictionary"), height=39, corner_radius=11, fg_color="#1d315b", hover_color="#294577", font=("Segoe UI", 11, "bold")).pack(fill="x", padx=20, pady=(22, 9))
        ctk.CTkButton(quick, text="Verlauf ansehen  →", command=lambda: self.show_page("history"), height=39, corner_radius=11, fg_color="transparent", border_width=1, border_color="#36558b", hover_color="#172947", font=("Segoe UI", 11, "bold")).pack(fill="x", padx=20, pady=(0, 20))

    def build_settings_page(self):
        content = self.build_page_shell("settings", "Einstellungen", "Lege fest, wie Speech to Text für dich arbeitet.")
        panel = ctk.CTkFrame(content, fg_color="#101c31", corner_radius=20, border_width=1, border_color="#1f3458")
        panel.grid(row=1, column=0, sticky="nsew")
        panel.grid_columnconfigure(0, weight=1)
        def label(text):
            ctk.CTkLabel(panel, text=text, text_color="#a9b7d3", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=28, pady=(20, 6))
        label("TRANSKRIPTIONSMODUS")
        ctk.CTkOptionMenu(panel, variable=self.source_var, values=["Groq (schnell & genau)", "Lokal (Whisper)"], command=lambda _value: self.save(), height=40, corner_radius=11, fg_color="#1b315f", button_color="#355bcf", button_hover_color="#4c6fe0", font=("Segoe UI", 12)).pack(anchor="w", padx=28)
        label("GROQ API-SCHLÜSSEL")
        ctk.CTkEntry(panel, textvariable=self.groq_key_var, show="•", width=420, height=40, corner_radius=11, fg_color="#091425", border_color="#2c477b", font=("Segoe UI", 12)).pack(anchor="w", padx=28)
        ctk.CTkButton(panel, text="✓  Schlüssel speichern", command=self.save_groq_key, width=195, height=38, corner_radius=11, fg_color="#496dff", hover_color="#6482ff", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=28, pady=(10, 4))
        ctk.CTkLabel(panel, text="Der Schlüssel bleibt nur auf diesem PC. Nicht weitergeben.", text_color="#7f91b5", font=("Segoe UI", 10)).pack(anchor="w", padx=28)
        label("OFFLINE-MODELL")
        ctk.CTkOptionMenu(panel, variable=self.model_var, values=list(LOCAL_MODELS), command=lambda _value: self.save(), height=40, corner_radius=11, fg_color="#1b315f", button_color="#355bcf", button_hover_color="#4c6fe0", font=("Segoe UI", 12)).pack(anchor="w", padx=28)
        label("AUDIO WÄHREND DER AUFNAHME")
        ctk.CTkOptionMenu(panel, variable=self.duck_var, values=["Aus", "Leiser – 30 %", "Leiser – 20 %", "Stumm"], command=lambda _value: self.save(), height=40, corner_radius=11, fg_color="#1b315f", button_color="#355bcf", button_hover_color="#4c6fe0", font=("Segoe UI", 12)).pack(anchor="w", padx=28)
        ctk.CTkSwitch(panel, text="Korrekturen beobachten", variable=self.learn_var, command=self.save, progress_color="#496dff", font=("Segoe UI", 12)).pack(anchor="w", padx=28, pady=(22, 8))
        ctk.CTkSwitch(panel, text="Sprachbefehle aktiv", variable=self.commands_var, command=self.save, progress_color="#496dff", font=("Segoe UI", 12)).pack(anchor="w", padx=28, pady=(0, 28))

    def build_modern_history_page(self):
        content = self.build_page_shell("history", "Verlauf", "Deine letzten Transkriptionen – mit einem Klick kopierbar.")
        ctk.CTkButton(content, text="Verlauf löschen", command=self.clear_history, width=128, height=34, corner_radius=10, fg_color="#1d315b", hover_color="#294577", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="e", pady=(0, 4))
        scroll = ctk.CTkScrollableFrame(content, fg_color="#0d182b", corner_radius=18, border_width=1, border_color="#1f3458")
        scroll.grid(row=1, column=0, sticky="nsew")
        entries = self.settings.get("history", [])
        if not entries:
            ctk.CTkLabel(scroll, text="Noch keine Transkriptionen vorhanden.", text_color="#95a5c4", font=("Segoe UI", 14)).pack(padx=26, pady=30)
        for item in entries:
            text = item.get("text", "")
            stamp = time.strftime("%d.%m.%Y · %H:%M Uhr", time.localtime(item.get("at", 0)))
            card = ctk.CTkFrame(scroll, fg_color="#111f36", corner_radius=16)
            card.pack(fill="x", padx=14, pady=8)
            ctk.CTkLabel(card, text=stamp, text_color="#9fb4ef", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=18, pady=(15, 5))
            box = ctk.CTkTextbox(card, height=max(58, min(120, 42 + len(text) // 85 * 22)), fg_color="#091425", text_color="#eaf0ff", corner_radius=10, font=("Segoe UI", 12), wrap="word")
            box.insert("1.0", text); box.configure(state="disabled"); box.pack(fill="x", padx=18)
            box.bind("<Button-1>", lambda _event, value=text: self.copy_history_text(value))
            actions = ctk.CTkFrame(card, fg_color="transparent")
            actions.pack(anchor="e", padx=18, pady=(10, 15))
            audio_name = item.get("audio")
            if audio_name and (RECORDINGS / audio_name).exists():
                ctk.CTkButton(actions, text="▶  Anhören", command=lambda name=audio_name: self.play_audio(name), width=108, height=32, corner_radius=9, fg_color="#1d315b", hover_color="#294577", font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 8))
            ctk.CTkButton(actions, text="Kopieren", command=lambda value=text: self.copy_history_text(value), width=92, height=32, corner_radius=9, fg_color="#496dff", hover_color="#6482ff", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.history_view = None

    def build_modern_dictionary_page(self):
        content = self.build_page_shell("dictionary", "Persönliches Wörterbuch", "Lege Schreibweisen fest, die Speech to Text dauerhaft übernehmen soll.")
        panel = ctk.CTkFrame(content, fg_color="#101c31", corner_radius=20, border_width=1, border_color="#1f3458")
        panel.grid(row=1, column=0, sticky="nsew")
        ctk.CTkLabel(panel, text="Neue Wortregel", text_color="#f6f8ff", font=("Segoe UI", 17, "bold")).pack(anchor="w", padx=26, pady=(24, 4))
        ctk.CTkLabel(panel, text="Gesprochenes Wort → gewünschte Schreibweise", text_color="#93a3c1", font=("Segoe UI", 11)).pack(anchor="w", padx=26)
        row = ctk.CTkFrame(panel, fg_color="transparent")
        row.pack(fill="x", padx=26, pady=(15, 24))
        self.spoken = ctk.CTkEntry(row, placeholder_text="z. B. Asai", height=40, corner_radius=11, fg_color="#091425", border_color="#2c477b", font=("Segoe UI", 12))
        self.spoken.pack(side="left", fill="x", expand=True)
        self.written = ctk.CTkEntry(row, placeholder_text="z. B. Acai", height=40, corner_radius=11, fg_color="#091425", border_color="#2c477b", font=("Segoe UI", 12))
        self.written.pack(side="left", fill="x", expand=True, padx=10)
        ctk.CTkButton(row, text="Hinzufügen", command=self.add_rule, width=115, height=40, corner_radius=11, fg_color="#496dff", hover_color="#6482ff", font=("Segoe UI", 11, "bold")).pack(side="left")
        ctk.CTkLabel(panel, text="Gespeicherte Regeln", text_color="#f6f8ff", font=("Segoe UI", 17, "bold")).pack(anchor="w", padx=26, pady=(0, 8))
        self.rules = tk.Listbox(panel, height=10, bg="#091425", fg="#eaf0ff", selectbackground="#496dff", selectforeground="white", relief="flat", highlightthickness=1, highlightbackground="#2c477b", font=("Segoe UI", 12), activestyle="none")
        self.rules.pack(fill="both", expand=True, padx=26, pady=(0, 14))
        self.rules.bind("<Double-Button-1>", self.delete_rule)
        self.refresh_rules()
        self.suggestion_box = ctk.CTkFrame(panel, fg_color="#1d397c", corner_radius=11)
        self.suggestion_label = ctk.CTkLabel(self.suggestion_box, text="", text_color="white", wraplength=430, justify="left", font=("Segoe UI", 11))
        self.suggestion_label.pack(side="left", fill="x", expand=True, padx=13, pady=9)
        ctk.CTkButton(self.suggestion_box, text="✓", command=self.accept_suggestion, width=30, height=30, corner_radius=8, fg_color="#496dff").pack(side="left", padx=3, pady=5)
        ctk.CTkButton(self.suggestion_box, text="×", command=self.reject_suggestion, width=30, height=30, corner_radius=8, fg_color="#324d91").pack(side="left", padx=(0, 7), pady=5)
        self.suggestion_box.pack(fill="x", padx=26, pady=(0, 20))
        self.suggestion_box.pack_forget()
        self.suggestion_window = None

    def build_dashboard(self):
        """Pixel-orientiertes Dashboard nach der bereitgestellten Referenz."""
        self.build_modern_dashboard()
        return
        canvas = tk.Canvas(self.root, width=1160, height=790, bg="#0a1434", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.dashboard = canvas

        def card(x1, y1, x2, y2, color, radius=22, outline=""):
            canvas.create_rectangle(x1 + radius, y1, x2 - radius, y2, fill=color, outline=outline)
            canvas.create_rectangle(x1, y1 + radius, x2, y2 - radius, fill=color, outline=outline)
            for x, y in ((x1 + radius, y1 + radius), (x2 - radius, y1 + radius), (x1 + radius, y2 - radius), (x2 - radius, y2 - radius)):
                canvas.create_oval(x - radius, y - radius, x + radius, y + radius, fill=color, outline=outline)

        # Hintergrund, Navigationsleiste und Dashboard-Rahmen
        canvas.create_rectangle(0, 0, 1160, 790, fill="#0a1434", outline="")
        card(38, 38, 1120, 754, "#101a3b", 28)
        card(38, 38, 218, 754, "#151c3c", 28)
        canvas.create_rectangle(190, 66, 218, 726, fill="#151c3c", outline="")
        canvas.create_text(74, 91, text="✦", fill="#4674ff", font=("Segoe UI", 28, "bold"))
        canvas.create_text(108, 91, text="STT", fill="#f5f7ff", font=("Segoe UI", 17, "bold"), anchor="w")
        canvas.create_text(64, 120, text="SPEECH TO TEXT", fill="#7186bb", font=("Segoe UI", 8, "bold"), anchor="w")
        nav = [("⌂", "Dashboard", "dashboard"), ("◉", "Aufnahme", "dashboard"), ("▤", "Wörterbuch", "dictionary"), ("▥", "Verlauf", "history"), ("⚙", "Einstellungen", "dashboard")]
        for i, (icon, label, page) in enumerate(nav):
            y = 175 + i * 49
            active = i == 1
            if active:
                card(55, y - 18, 193, y + 21, "#213874", 15)
            tag = f"nav_{page}_{i}"
            canvas.create_rectangle(52, y - 22, 197, y + 25, fill="", outline="", tags=tag)
            canvas.create_oval(65, y - 12, 89, y + 12, fill="#315ee8" if active else "#111832", outline="", tags=tag)
            canvas.create_text(77, y, text=icon, fill="white" if active else "#b3c0e2", font=("Segoe UI", 10, "bold"), tags=tag)
            canvas.create_text(100, y, text=label, fill="#f2f5ff" if active else "#a7b4d4", font=("Segoe UI", 10, "bold"), anchor="w", tags=tag)
            canvas.tag_bind(tag, "<Button-1>", lambda _event, target=page: self.show_page(target))
        canvas.create_text(64, 687, text="⌘  STRG + LEERTASTE", fill="#7f91bd", font=("Segoe UI", 8, "bold"), anchor="w")
        canvas.create_text(64, 706, text="Startet & stoppt Aufnahme", fill="#6175a6", font=("Segoe UI", 8), anchor="w")

        # Kopfleiste, Status-Karte und Arbeitsflächen
        canvas.create_text(246, 82, text="⌂  Dashboard    /    Speech to Text", fill="#8090bb", font=("Segoe UI", 9), anchor="w")
        canvas.create_text(246, 145, text="Make speaking simple.", fill="#f4f7ff", font=("Segoe UI", 27, "bold"), anchor="w")
        canvas.create_text(246, 173, text="Diktiere, korrigiere und lerne deine persönlichen Begriffe.", fill="#9cacca", font=("Segoe UI", 10), anchor="w")
        card(831, 105, 1088, 199, "#233d85", 20)
        canvas.create_text(850, 128, text="Live status", fill="#f6f8ff", font=("Segoe UI", 11, "bold"), anchor="w")
        self.state = tk.StringVar(value="Bereit · Strg + Leertaste")
        state_label = tk.Label(self.root, textvariable=self.state, bg="#233d85", fg="#cbd9ff", font=("Segoe UI", 9), anchor="w")
        canvas.create_window(850, 145, anchor="nw", width=210, height=22, window=state_label)
        self.stats_var = tk.StringVar(value=self.statistics_text())
        stats_label = tk.Label(self.root, textvariable=self.stats_var, bg="#233d85", fg="#9fb9ff", font=("Segoe UI", 8), anchor="w")
        canvas.create_window(850, 170, anchor="nw", width=220, height=18, window=stats_label)

        card(246, 220, 808, 482, "#17234c", 20)
        canvas.create_text(268, 248, text="Neue Aufnahme", fill="#f5f7ff", font=("Segoe UI", 14, "bold"), anchor="w")
        canvas.create_text(268, 269, text="Der Text wird nach Ende automatisch eingefügt.", fill="#899abb", font=("Segoe UI", 9), anchor="w")
        self.record_button = tk.Button(self.root, text="●  Aufnahme starten     Strg + Leertaste", command=self.toggle, bg="#3566ff", activebackground="#557dff", fg="white", activeforeground="white", relief="flat", bd=0, padx=16, pady=10, font=("Segoe UI", 10, "bold"), cursor="hand2")
        canvas.create_window(268, 295, anchor="nw", window=self.record_button)
        canvas.create_text(268, 344, text="LETZTE TRANSKRIPTION", fill="#7186bb", font=("Segoe UI", 8, "bold"), anchor="w")
        self.preview = tk.Text(self.root, height=5, wrap="word", font=("Segoe UI", 10), bg="#0d1736", fg="#edf2ff", insertbackground="white", relief="flat", padx=13, pady=11, highlightthickness=1, highlightbackground="#2a417b", highlightcolor="#5b86ff")
        canvas.create_window(268, 357, anchor="nw", width=516, height=103, window=self.preview)

        card(831, 220, 1088, 730, "#17234c", 20)
        canvas.create_text(851, 248, text="Einstellungen", fill="#f5f7ff", font=("Segoe UI", 14, "bold"), anchor="w")
        canvas.create_text(851, 277, text="Transkription", fill="#9bacce", font=("Segoe UI", 9), anchor="w")
        self.source_var = tk.StringVar(value=self.settings.get("transcription_source", "Groq (schnell & genau)"))
        if self.source_var.get() not in ("Lokal (Whisper)", "Groq (schnell & genau)"):
            self.source_var.set("Groq (schnell & genau)")
        source_box = ttk.Combobox(self.root, textvariable=self.source_var, values=("Groq (schnell & genau)", "Lokal (Whisper)"), state="readonly", width=24)
        canvas.create_window(851, 289, anchor="nw", window=source_box)
        canvas.create_text(851, 326, text="Groq API-Schlüssel (nur auf diesem PC)", fill="#9bacce", font=("Segoe UI", 9), anchor="w")
        self.groq_key_var = tk.StringVar(value=self.settings.get("groq_api_key", ""))
        api_key_entry = ttk.Entry(self.root, textvariable=self.groq_key_var, width=27, show="•")
        canvas.create_window(851, 338, anchor="nw", width=218, height=29, window=api_key_entry)
        save_key_button = tk.Button(self.root, text="✓  Schlüssel speichern", command=self.save_groq_key, bg="#315ee8", activebackground="#557dff", fg="white", activeforeground="white", relief="flat", bd=0, padx=9, pady=5, font=("Segoe UI", 9, "bold"), cursor="hand2")
        canvas.create_window(851, 374, anchor="nw", window=save_key_button)
        canvas.create_text(851, 408, text="Für privat direkt möglich · nicht weitergeben", fill="#7288c4", font=("Segoe UI", 8), anchor="w")
        canvas.create_text(851, 432, text="Whisper-Modell (nur lokal)", fill="#9bacce", font=("Segoe UI", 9), anchor="w")
        self.model_var = tk.StringVar(value=self.settings.get("model", "base"))
        model_box = ttk.Combobox(self.root, textvariable=self.model_var, values=LOCAL_MODELS, state="readonly", width=17)
        canvas.create_window(851, 444, anchor="nw", window=model_box)
        canvas.create_text(851, 481, text="Audio während Aufnahme", fill="#9bacce", font=("Segoe UI", 9), anchor="w")
        self.duck_var = tk.StringVar(value=self.settings.get("audio_duck", "Aus"))
        duck_box = ttk.Combobox(self.root, textvariable=self.duck_var, values=("Aus", "Leiser – 30 %", "Leiser – 20 %", "Stumm"), state="readonly", width=20)
        canvas.create_window(851, 493, anchor="nw", window=duck_box)
        self.learn_var = tk.BooleanVar(value=self.settings.get("learning_enabled", True))
        learn_check = tk.Checkbutton(self.root, text="Korrekturen beobachten", variable=self.learn_var, bg="#17234c", fg="#dce6ff", activebackground="#17234c", activeforeground="white", selectcolor="#3158c7", font=("Segoe UI", 9), bd=0)
        canvas.create_window(846, 541, anchor="nw", window=learn_check)
        self.commands_var = tk.BooleanVar(value=self.settings.get("voice_commands", True))
        commands_check = tk.Checkbutton(self.root, text="Sprachbefehle aktiv", variable=self.commands_var, bg="#17234c", fg="#dce6ff", activebackground="#17234c", activeforeground="white", selectcolor="#3158c7", font=("Segoe UI", 9), bd=0)
        canvas.create_window(846, 565, anchor="nw", window=commands_check)
        canvas.create_text(851, 596, text="Groq: large-v3-turbo · sehr schnell", fill="#7288c4", font=("Segoe UI", 8), anchor="w")
        canvas.create_text(851, 615, text="Lokaler Modus funktioniert auch offline.", fill="#7288c4", font=("Segoe UI", 8), anchor="w")
        source_box.bind("<<ComboboxSelected>>", lambda _event: self.save())
        api_key_entry.bind("<FocusOut>", lambda _event: self.save())

        card(246, 505, 808, 730, "#17234c", 20)
        canvas.create_text(268, 534, text="Wortregeln", fill="#f5f7ff", font=("Segoe UI", 14, "bold"), anchor="w")
        canvas.create_text(268, 556, text="Gesprochenes Wort → gewünschte Schreibweise", fill="#8da2d7", font=("Segoe UI", 9), anchor="w")
        canvas.create_text(268, 585, text="NEUE REGEL", fill="#8da2d7", font=("Segoe UI", 8, "bold"), anchor="w")
        self.spoken = ttk.Entry(self.root); self.written = ttk.Entry(self.root)
        canvas.create_window(268, 599, anchor="nw", width=200, height=29, window=self.spoken)
        canvas.create_window(476, 599, anchor="nw", width=200, height=29, window=self.written)
        add_button = tk.Button(self.root, text="+", command=self.add_rule, bg="#3566ff", activebackground="#557dff", fg="white", relief="flat", bd=0, font=("Segoe UI", 12, "bold"), cursor="hand2")
        canvas.create_window(685, 599, anchor="nw", width=31, height=29, window=add_button)
        self.rules = tk.Listbox(self.root, height=5, bg="#0d1736", fg="#dbe5ff", selectbackground="#3566ff", selectforeground="white", relief="flat", highlightthickness=1, highlightbackground="#2a417b", font=("Segoe UI", 9), activestyle="none")
        canvas.create_window(268, 641, anchor="nw", width=448, height=70, window=self.rules)
        self.rules.bind("<Double-Button-1>", self.delete_rule)
        self.history_view = None
        self.refresh_rules()
        self.suggestion_box = tk.Frame(self.root, bg="#28458f", highlightthickness=1, highlightbackground="#6087ff")
        self.suggestion_label = tk.Label(self.suggestion_box, text="", bg="#28458f", fg="white", font=("Segoe UI", 8), wraplength=180, justify="left")
        self.suggestion_label.pack(side="left", fill="x", expand=True, padx=7, pady=5)
        tk.Button(self.suggestion_box, text="✓", command=self.accept_suggestion, bg="#4e7fff", fg="white", relief="flat", bd=0).pack(side="left", padx=2)
        tk.Button(self.suggestion_box, text="×", command=self.reject_suggestion, bg="#334f9a", fg="white", relief="flat", bd=0).pack(side="left", padx=(0, 5))
        self.suggestion_window = canvas.create_window(742, 599, anchor="nw", width=329, window=self.suggestion_box, state="hidden")
        self.attach_responsive_layout(canvas)

    def show_page(self, page):
        if page == self.current_page:
            return
        self.dashboard.destroy()
        self.current_page = page
        if page == "history":
            self.build_history_page()
        elif page == "dictionary":
            self.build_dictionary_page()
        elif page == "settings":
            self.build_settings_page()
        else:
            self.build_dashboard()

    def attach_responsive_layout(self, canvas):
        """Skaliert die Canvas-Anordnung beim Maximieren proportional mit."""
        canvas._last_width, canvas._last_height = 1160, 790
        canvas.bind("<Configure>", self.resize_dashboard)

    def resize_dashboard(self, event):
        canvas = event.widget
        old_width, old_height = canvas._last_width, canvas._last_height
        if event.width < 300 or event.height < 300 or (event.width == old_width and event.height == old_height):
            return
        scale_x, scale_y = event.width / old_width, event.height / old_height
        canvas.scale("all", 0, 0, scale_x, scale_y)
        canvas._last_width, canvas._last_height = event.width, event.height

    def build_history_page(self):
        self.build_modern_history_page()
        return
        canvas = tk.Canvas(self.root, width=1160, height=790, bg="#0a1434", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.dashboard = canvas
        canvas.create_rectangle(0, 0, 1160, 790, fill="#0a1434", outline="")
        canvas.create_rectangle(38, 38, 218, 754, fill="#151c3c", outline="")
        canvas.create_text(74, 91, text="✦", fill="#4674ff", font=("Segoe UI", 28, "bold"))
        canvas.create_text(108, 91, text="STT", fill="#f5f7ff", font=("Segoe UI", 17, "bold"), anchor="w")
        canvas.create_text(64, 120, text="SPEECH TO TEXT", fill="#7186bb", font=("Segoe UI", 8, "bold"), anchor="w")
        nav = [("⌂", "Dashboard", "dashboard"), ("◉", "Aufnahme", "dashboard"), ("▤", "Wörterbuch", "dictionary"), ("▥", "Verlauf", "history"), ("⚙", "Einstellungen", "dashboard")]
        for i, (icon, label, page) in enumerate(nav):
            y = 175 + i * 49
            active = page == "history"
            if active:
                canvas.create_rectangle(55, y - 18, 193, y + 21, fill="#213874", outline="")
            tag = f"history_nav_{i}"
            canvas.create_rectangle(52, y - 22, 197, y + 25, fill="", outline="", tags=tag)
            canvas.create_oval(65, y - 12, 89, y + 12, fill="#315ee8" if active else "#111832", outline="", tags=tag)
            canvas.create_text(77, y, text=icon, fill="white" if active else "#b3c0e2", font=("Segoe UI", 10, "bold"), tags=tag)
            canvas.create_text(100, y, text=label, fill="#f2f5ff" if active else "#a7b4d4", font=("Segoe UI", 10, "bold"), anchor="w", tags=tag)
            canvas.tag_bind(tag, "<Button-1>", lambda _event, target=page: self.show_page(target))
        canvas.create_text(246, 82, text="⌂  Dashboard    /    Verlauf", fill="#8090bb", font=("Segoe UI", 9), anchor="w")
        canvas.create_text(246, 145, text="Transkriptionsverlauf", fill="#f4f7ff", font=("Segoe UI", 27, "bold"), anchor="w")
        canvas.create_text(246, 173, text="Klicke einen Text oder den Kopieren-Button, um ihn in die Zwischenablage zu legen.", fill="#9cacca", font=("Segoe UI", 10), anchor="w")
        clear = tk.Button(self.root, text="Verlauf löschen", command=self.clear_history, bg="#202e5d", activebackground="#2e4384", fg="#dce6ff", relief="flat", bd=0, padx=12, pady=7, font=("Segoe UI", 9, "bold"), cursor="hand2")
        canvas.create_window(950, 135, anchor="nw", window=clear)
        scroll = tk.Canvas(self.root, bg="#0a1434", highlightthickness=0)
        scrollbar = ttk.Scrollbar(self.root, orient="vertical", command=scroll.yview)
        scroll.configure(yscrollcommand=scrollbar.set)
        inner = tk.Frame(scroll, bg="#0a1434")
        inner_id = scroll.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _event: scroll.configure(scrollregion=scroll.bbox("all")))
        scroll.bind("<Configure>", lambda event: scroll.itemconfigure(inner_id, width=event.width))
        canvas.create_window(246, 207, anchor="nw", width=815, height=520, window=scroll)
        canvas.create_window(1066, 207, anchor="nw", height=520, window=scrollbar)
        entries = self.settings.get("history", [])
        if not entries:
            tk.Label(inner, text="Noch keine Transkriptionen.", bg="#17234c", fg="#9cacca", font=("Segoe UI", 11), padx=25, pady=22).pack(fill="x", pady=8)
        for item in entries:
            text = item.get("text", "")
            stamp = time.strftime("%d.%m.%Y · %H:%M Uhr", time.localtime(item.get("at", 0)))
            entry = tk.Frame(inner, bg="#17234c", highlightthickness=1, highlightbackground="#2b4175")
            entry.pack(fill="x", pady=7)
            tk.Label(entry, text=stamp, bg="#17234c", fg="#8fa8e6", font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=16, pady=(12, 5))
            box = tk.Text(entry, height=max(2, min(5, text.count("\n") + len(text) // 94 + 1)), wrap="word", bg="#0d1736", fg="#e8efff", relief="flat", font=("Segoe UI", 10), padx=12, pady=9, highlightthickness=1, highlightbackground="#29417a")
            box.insert("1.0", text); box.configure(state="disabled")
            box.pack(fill="x", padx=16)
            box.bind("<Button-1>", lambda _event, value=text: self.copy_history_text(value))
            actions = tk.Frame(entry, bg="#17234c"); actions.pack(anchor="e", padx=16, pady=(7, 13))
            audio_name = item.get("audio")
            if audio_name and (RECORDINGS / audio_name).exists():
                tk.Button(actions, text="▶ Anhören", command=lambda name=audio_name: self.play_audio(name), bg="#202e5d", activebackground="#2e4384", fg="#dce6ff", relief="flat", bd=0, padx=12, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2").pack(side="left", padx=(0, 7))
            tk.Button(actions, text="Kopieren", command=lambda value=text: self.copy_history_text(value), bg="#3566ff", activebackground="#557dff", fg="white", relief="flat", bd=0, padx=13, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2").pack(side="left")
        self.attach_responsive_layout(canvas)

    def copy_history_text(self, text):
        try:
            self.copy_only(text)
            self.set_indicator("done", "Transkription in die Zwischenablage kopiert")
        except Exception:
            logger.exception("Verlaufseintrag konnte nicht kopiert werden")

    def build_dictionary_page(self):
        self.build_modern_dictionary_page()
        return
        canvas = tk.Canvas(self.root, width=1160, height=790, bg="#0a1434", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.dashboard = canvas
        canvas.create_rectangle(0, 0, 1160, 790, fill="#0a1434", outline="")
        canvas.create_rectangle(38, 38, 218, 754, fill="#151c3c", outline="")
        canvas.create_text(74, 91, text="✦", fill="#4674ff", font=("Segoe UI", 28, "bold"))
        canvas.create_text(108, 91, text="STT", fill="#f5f7ff", font=("Segoe UI", 17, "bold"), anchor="w")
        canvas.create_text(64, 120, text="SPEECH TO TEXT", fill="#7186bb", font=("Segoe UI", 8, "bold"), anchor="w")
        nav = [("⌂", "Dashboard", "dashboard"), ("◉", "Aufnahme", "dashboard"), ("▤", "Wörterbuch", "dictionary"), ("▥", "Verlauf", "history"), ("⚙", "Einstellungen", "dashboard")]
        for i, (icon, label, page) in enumerate(nav):
            y = 175 + i * 49; active = page == "dictionary"; tag = f"dict_nav_{i}"
            if active: canvas.create_rectangle(55, y - 18, 193, y + 21, fill="#213874", outline="")
            canvas.create_rectangle(52, y - 22, 197, y + 25, fill="", outline="", tags=tag)
            canvas.create_oval(65, y - 12, 89, y + 12, fill="#315ee8" if active else "#111832", outline="", tags=tag)
            canvas.create_text(77, y, text=icon, fill="white" if active else "#b3c0e2", font=("Segoe UI", 10, "bold"), tags=tag)
            canvas.create_text(100, y, text=label, fill="#f2f5ff" if active else "#a7b4d4", font=("Segoe UI", 10, "bold"), anchor="w", tags=tag)
            canvas.tag_bind(tag, "<Button-1>", lambda _event, target=page: self.show_page(target))
        canvas.create_text(246, 82, text="⌂  Dashboard    /    Persönliches Wörterbuch", fill="#8090bb", font=("Segoe UI", 9), anchor="w")
        canvas.create_text(246, 145, text="Persönliches Wörterbuch", fill="#f4f7ff", font=("Segoe UI", 27, "bold"), anchor="w")
        canvas.create_text(246, 173, text="Korrigiere Eigennamen, Marken und Begriffe dauerhaft. Doppelklick löscht eine Regel.", fill="#9cacca", font=("Segoe UI", 10), anchor="w")
        canvas.create_rectangle(246, 210, 1088, 730, fill="#17234c", outline="#2b4175")
        canvas.create_text(274, 246, text="Neue Wortregel", fill="#f5f7ff", font=("Segoe UI", 14, "bold"), anchor="w")
        canvas.create_text(274, 273, text="Gesprochenes Wort", fill="#9bacce", font=("Segoe UI", 9), anchor="w")
        canvas.create_text(566, 273, text="So schreiben", fill="#9bacce", font=("Segoe UI", 9), anchor="w")
        self.spoken = ttk.Entry(self.root); self.written = ttk.Entry(self.root)
        canvas.create_window(274, 287, anchor="nw", width=270, height=32, window=self.spoken)
        canvas.create_window(566, 287, anchor="nw", width=270, height=32, window=self.written)
        add_rule_button = tk.Button(self.root, text="Regel hinzufügen", command=self.add_rule, bg="#3566ff", activebackground="#557dff", fg="white", relief="flat", bd=0, padx=15, pady=8, font=("Segoe UI", 9, "bold"), cursor="hand2")
        canvas.create_window(858, 284, anchor="nw", window=add_rule_button)
        canvas.create_text(274, 360, text="Gespeicherte Regeln", fill="#f5f7ff", font=("Segoe UI", 14, "bold"), anchor="w")
        self.rules = tk.Listbox(self.root, bg="#0d1736", fg="#dbe5ff", selectbackground="#3566ff", selectforeground="white", relief="flat", highlightthickness=1, highlightbackground="#2a417b", font=("Segoe UI", 10), activestyle="none")
        canvas.create_window(274, 380, anchor="nw", width=770, height=300, window=self.rules)
        self.rules.bind("<Double-Button-1>", self.delete_rule)
        self.refresh_rules()
        self.suggestion_box = tk.Frame(self.root, bg="#28458f", highlightthickness=1, highlightbackground="#6087ff")
        self.suggestion_label = tk.Label(self.suggestion_box, text="", bg="#28458f", fg="white", font=("Segoe UI", 9), wraplength=380, justify="left")
        self.suggestion_label.pack(side="left", fill="x", expand=True, padx=10, pady=7)
        tk.Button(self.suggestion_box, text="✓", command=self.accept_suggestion, bg="#4e7fff", fg="white", relief="flat", bd=0).pack(side="left", padx=2)
        tk.Button(self.suggestion_box, text="×", command=self.reject_suggestion, bg="#334f9a", fg="white", relief="flat", bd=0).pack(side="left", padx=(0, 6))
        self.suggestion_window = canvas.create_window(274, 691, anchor="nw", width=770, window=self.suggestion_box, state="hidden")
        self.attach_responsive_layout(canvas)

    def build_ui(self):
        shell = tk.Frame(self.root, bg="#091128")
        shell.pack(fill="both", expand=True)
        sidebar = tk.Frame(shell, bg="#0d1731", width=190)
        sidebar.pack(side="left", fill="y"); sidebar.pack_propagate(False)
        tk.Label(sidebar, text="✦  STT", bg="#0d1731", fg="#f4f7ff", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=25, pady=(34, 4))
        tk.Label(sidebar, text="SPEECH TO TEXT", bg="#0d1731", fg="#7891cc", font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=28)
        nav = [("◉", "  Aufnahme"), ("◌", "  Verlauf"), ("⌁", "  Wortregeln")]
        for icon, label in nav:
            row = tk.Frame(sidebar, bg="#0d1731")
            row.pack(fill="x", padx=18, pady=7)
            tk.Label(row, text=icon + label, bg="#17275a" if label.strip() == "Aufnahme" else "#0d1731", fg="#f2f5ff" if label.strip() == "Aufnahme" else "#aebcdd", font=("Segoe UI", 10, "bold"), padx=12, pady=10, anchor="w").pack(fill="x")
        tk.Label(sidebar, text="STRG + LEERTASTE\nstartet & beendet die Aufnahme", bg="#0d1731", fg="#667ba9", justify="left", font=("Segoe UI", 9)).pack(anchor="w", padx=28, side="bottom", pady=34)

        content = tk.Frame(shell, bg="#091128")
        content.pack(side="left", fill="both", expand=True, padx=30, pady=26)
        header = tk.Frame(content, bg="#091128"); header.pack(fill="x", pady=(0, 20))
        tk.Label(header, text="Speech to Text", bg="#091128", fg="#f5f7ff", font=("Segoe UI", 25, "bold")).pack(anchor="w")
        tk.Label(header, text="Sprich natürlich. STT übernimmt den Rest.", bg="#091128", fg="#91a2c7", font=("Segoe UI", 10)).pack(anchor="w", pady=(2, 0))

        top = tk.Frame(content, bg="#091128"); top.pack(fill="both", expand=True)
        left = tk.Frame(top, bg="#111b38", highlightthickness=1, highlightbackground="#243968")
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))
        right = tk.Frame(top, bg="#111b38", highlightthickness=1, highlightbackground="#243968", width=345)
        right.pack(side="left", fill="both"); right.pack_propagate(False)
        tk.Label(left, text="  Aufnahme", bg="#111b38", fg="#f5f7ff", font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=19, pady=(18, 3))
        self.state = tk.StringVar(value="Bereit. Dein Text wird automatisch eingefügt.")
        tk.Label(left, textvariable=self.state, bg="#111b38", fg="#8fa9ff", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=22, pady=(0, 13))
        self.record_button = ttk.Button(left, text="●  Aufnahme starten    Strg + Leertaste", command=self.toggle, style="Accent.TButton")
        self.record_button.pack(anchor="w", padx=22, pady=(0, 17))
        tk.Label(left, text="LETZTE TRANSKRIPTION", bg="#111b38", fg="#7185b7", font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=22)
        self.preview = tk.Text(left, height=10, wrap="word", font=("Segoe UI", 11), bg="#0b132b", fg="#f4f7ff", insertbackground="white", relief="flat", padx=15, pady=13, highlightthickness=1, highlightbackground="#263b6c", highlightcolor="#5d87ff")
        self.preview.pack(fill="both", expand=True, padx=22, pady=(6, 21))

        tk.Label(right, text="  Einstellungen", bg="#111b38", fg="#f5f7ff", font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=16, pady=(18, 11))
        setting = tk.Frame(right, bg="#111b38"); setting.pack(fill="x", padx=19)
        tk.Label(setting, text="Whisper-Modell", bg="#111b38", fg="#aebcdd", font=("Segoe UI", 9)).pack(anchor="w")
        self.model_var = tk.StringVar(value=self.settings.get("model", "base"))
        ttk.Combobox(setting, textvariable=self.model_var, values=LOCAL_MODELS, state="readonly", width=15).pack(anchor="w", pady=(4, 4))
        tk.Label(setting, text="base = schnell · small = genauer", bg="#111b38", fg="#7185b7", font=("Segoe UI", 8)).pack(anchor="w")
        tk.Frame(right, bg="#243968", height=1).pack(fill="x", padx=19, pady=15)
        tk.Label(right, text="Audio während Aufnahme", bg="#111b38", fg="#aebcdd", font=("Segoe UI", 9)).pack(anchor="w", padx=19)
        self.duck_var = tk.StringVar(value=self.settings.get("audio_duck", "Aus"))
        if self.duck_var.get() not in ("Aus", "Leiser – 30 %", "Leiser – 20 %", "Stumm"):
            self.duck_var.set("Aus")
        ttk.Combobox(right, textvariable=self.duck_var, values=("Aus", "Leiser – 30 %", "Leiser – 20 %", "Stumm"), state="readonly", width=23).pack(anchor="w", padx=19, pady=(4, 3))
        tk.Label(right, text="Stellt die vorherige Lautstärke beim Stoppen wieder her.", bg="#111b38", fg="#7185b7", font=("Segoe UI", 8), wraplength=280, justify="left").pack(anchor="w", padx=19)
        self.learn_var = tk.BooleanVar(value=self.settings.get("learning_enabled", True))
        tk.Checkbutton(right, text="Korrekturen im aktiven Textfeld beobachten", variable=self.learn_var, bg="#111b38", fg="#d8e1ff", activebackground="#111b38", activeforeground="#f4f7ff", selectcolor="#17275a", font=("Segoe UI", 9), anchor="w").pack(anchor="w", padx=16, pady=(9, 0))
        tk.Frame(right, bg="#243968", height=1).pack(fill="x", padx=19, pady=16)
        tk.Label(right, text="  Wortregeln", bg="#111b38", fg="#f5f7ff", font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=16)
        tk.Label(right, text="Gesprochen → gewünschte Schreibweise", bg="#111b38", fg="#7185b7", font=("Segoe UI", 8)).pack(anchor="w", padx=19, pady=(2, 8))
        rule_headers = tk.Frame(right, bg="#111b38"); rule_headers.pack(fill="x", padx=19)
        ttk.Label(rule_headers, text="Gesprochenes Wort", foreground="#bd9dec").pack(side="left", fill="x", expand=True)
        ttk.Label(rule_headers, text="Gewünschte Schreibweise", foreground="#bd9dec").pack(side="left", fill="x", expand=True, padx=(7, 78))
        rule_line = tk.Frame(right, bg="#111b38"); rule_line.pack(fill="x", padx=19, pady=(5, 4))
        self.spoken = ttk.Entry(rule_line); self.spoken.pack(side="left", fill="x", expand=True)
        self.written = ttk.Entry(rule_line); self.written.pack(side="left", fill="x", expand=True, padx=7)
        ttk.Button(rule_line, text="Hinzufügen", command=self.add_rule).pack(side="left")
        self.rules = tk.Listbox(right, height=4, bg="#0b132b", fg="#d8e1ff", selectbackground="#365fc8", selectforeground="white", relief="flat", highlightthickness=1, highlightbackground="#263b6c", font=("Segoe UI", 9), activestyle="none")
        self.rules.pack(fill="x", padx=19, pady=(5, 8))
        self.rules.bind("<Double-Button-1>", self.delete_rule)
        self.refresh_rules()
        self.suggestion_box = tk.Frame(right, bg="#17275a", highlightthickness=1, highlightbackground="#4778ee")
        self.suggestion_label = tk.Label(self.suggestion_box, text="", bg="#17275a", fg="#eff4ff", font=("Segoe UI", 9), wraplength=220, justify="left")
        self.suggestion_label.pack(side="left", fill="x", expand=True, padx=(10, 3), pady=8)
        ttk.Button(self.suggestion_box, text="✓", command=self.accept_suggestion).pack(side="left", padx=2, pady=6)
        ttk.Button(self.suggestion_box, text="×", command=self.reject_suggestion).pack(side="left", padx=(2, 7), pady=6)
        history_card = tk.Frame(content, bg="#111b38", highlightthickness=1, highlightbackground="#243968")
        history_card.pack(fill="both", expand=True, pady=(14, 0))
        history_top = tk.Frame(history_card, bg="#111b38"); history_top.pack(fill="x", padx=18, pady=(14, 0))
        tk.Label(history_top, text="Verlauf", bg="#111b38", fg="#f5f7ff", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(history_top, text="Verlauf löschen", command=self.clear_history).pack(side="right")
        tk.Label(history_card, text="Die letzten 30 Transkriptionen dieser App.", bg="#111b38", fg="#7185b7", font=("Segoe UI", 9)).pack(anchor="w", padx=19, pady=(1, 5))
        self.history_view = tk.Text(history_card, height=6, wrap="word", font=("Segoe UI", 10), bg="#0b132b", fg="#d8e1ff", relief="flat", padx=14, pady=10, highlightthickness=1, highlightbackground="#263b6c", state="disabled")
        self.history_view.pack(fill="both", expand=True, padx=19, pady=(0, 17))
        self.refresh_history()

    def build_indicator(self):
        """Kleines rundes Audio-Symbol rechts unten – ohne Textleiste."""
        self.indicator = tk.Toplevel(self.root)
        if APP_ICON.exists():
            self.indicator.iconbitmap(str(APP_ICON))
        self.indicator.overrideredirect(True)
        self.indicator.attributes("-topmost", True)
        transparent = "#f000ff"
        self.indicator.configure(bg=transparent)
        try:
            self.indicator.attributes("-transparentcolor", transparent)
        except tk.TclError:
            # Fallback für seltene Windows-Konfigurationen ohne transparente
            # Fensterfarbe: der dunkle Hintergrund bleibt unauffällig.
            transparent = "#101827"
            self.indicator.configure(bg=transparent)
        width, height, margin = 58, 58, 22
        x = self.root.winfo_screenwidth() - width - margin
        y = self.root.winfo_screenheight() - height - 68
        self.indicator.geometry(f"{width}x{height}+{x}+{y}")
        self.indicator_canvas = tk.Canvas(self.indicator, width=58, height=58, bg=transparent, highlightthickness=0, bd=0)
        self.indicator_canvas.pack(fill="both", expand=True)
        for widget in (self.indicator, self.indicator_canvas):
            widget.bind("<Button-1>", self.show_main)
            widget.configure(cursor="hand2")
        self.indicator.bind("<Button-3>", self.indicator_menu)
        self.indicator_mode = "ready"
        self.animation_tick = 0
        self.animate_indicator()

    def set_indicator(self, mode, message):
        self.indicator_mode = mode

    def show_main(self, _event=None):
        self.root.deiconify()
        self.root.state("zoomed")
        self.root.lift()
        self.root.focus_force()

    def hide_main(self):
        self.root.withdraw()
        self.indicator.deiconify()
        self.indicator.lift()

    def indicator_menu(self, event):
        menu = tk.Menu(self.indicator, tearoff=0, bg="#111b38", fg="#f4f7ff", activebackground="#3566ff", activeforeground="white")
        menu.add_command(label="STT öffnen", command=self.show_main)
        menu.add_command(label="Im Hintergrund lassen", command=self.hide_main)
        menu.add_separator()
        menu.add_command(label="STT beenden", command=self.quit)
        menu.tk_popup(event.x_root, event.y_root)

    def animate_indicator(self):
        canvas = self.indicator_canvas
        canvas.delete("all")
        self.animation_tick += 1
        if self.indicator_mode == "recording":
            canvas.create_oval(3, 3, 55, 55, fill="#ef495a", outline="#ff8390", width=2)
            # Der Pegel folgt der Mikrofonlautstärke.
            level = min(1, self.recorder.level * 18)
            for index in range(4):
                pulse = (np.sin(self.animation_tick * .42 + index * 1.1) + 1) / 2
                bar = 7 + int((level * 21 + pulse * 7))
                x = 18 + index * 7
                canvas.create_line(x, 29 - bar / 2, x, 29 + bar / 2, fill="white", width=3, capstyle="round")
        elif self.indicator_mode == "working":
            canvas.create_oval(3, 3, 55, 55, fill="#315fdb", outline="#7094ff", width=2)
            start = (self.animation_tick * 18) % 360
            canvas.create_arc(17, 17, 41, 41, start=start, extent=255, style="arc", outline="white", width=3)
        elif self.indicator_mode == "error":
            canvas.create_oval(3, 3, 55, 55, fill="#c8475b", outline="#f37e8d", width=2)
            canvas.create_text(29, 28, text="!", fill="white", font=("Segoe UI", 16, "bold"))
        else:
            canvas.create_oval(3, 3, 55, 55, fill="#20b978", outline="#63e5ae", width=2)
            # Mikrofon-Symbol für den Bereitschaftsmodus.
            canvas.create_oval(24, 14, 34, 31, fill="white", outline="")
            canvas.create_arc(19, 21, 39, 38, start=180, extent=180, style="arc", outline="white", width=2)
            canvas.create_line(29, 38, 29, 43, fill="white", width=2, capstyle="round")
            canvas.create_line(23, 43, 35, 43, fill="white", width=2, capstyle="round")
        self.root.after(70, self.animate_indicator)

    @staticmethod
    def click_sound(high=False):
        # Sehr kurzer, tiefer Klick statt eines aufdringlichen Systemsignals.
        threading.Thread(target=lambda: winsound.Beep(470 if high else 360, 42), daemon=True).start()

    def save(self):
        self.settings["model"] = self.model_var.get()
        self.settings["transcription_source"] = self.source_var.get()
        self.settings["groq_api_key"] = self.groq_key_var.get().strip()
        self.settings["audio_duck"] = self.duck_var.get()
        self.settings["learning_enabled"] = self.learn_var.get()
        self.settings["voice_commands"] = self.commands_var.get()
        CONFIG.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")

    def save_groq_key(self):
        """Speichert bewusst auf Klick, damit der Status für den Nutzer eindeutig ist."""
        self.save()
        if self.groq_key_var.get().strip():
            self.state.set("✓ Groq-Schlüssel wurde auf diesem PC gespeichert.")
        else:
            self.state.set("Kein Schlüssel eingegeben – lokaler Whisper-Modus bleibt verfügbar.")

    def add_rule(self):
        said, written = self.spoken.get().strip(), self.written.get().strip()
        if said and written:
            self.settings["replacements"][said] = written
            self.spoken.delete(0, "end"); self.written.delete(0, "end")
            self.save(); self.refresh_rules()

    def delete_rule(self, _event=None):
        selected = self.rules.curselection()
        if selected:
            key = list(self.settings["replacements"])[selected[0]]
            del self.settings["replacements"][key]
            self.save(); self.refresh_rules()

    def refresh_rules(self):
        self.rules.delete(0, "end")
        for said, written in self.settings["replacements"].items():
            self.rules.insert("end", f"{said}  →  {written}   (Doppelklick zum Löschen)")

    def show_suggestion(self, spoken, written):
        if spoken.lower() == written.lower() or spoken in self.settings["replacements"]:
            return
        if self.current_page != "dictionary":
            self.show_page("dictionary")
        self.suggestion = (spoken, written)
        self.suggestion_label.configure(text=f"Vorschlag: „{spoken}" + "“ → „" + f"{written}“")
        if self.suggestion_window is None:
            self.suggestion_box.pack(fill="x", padx=26, pady=(0, 20))
        else:
            self.dashboard.itemconfigure(self.suggestion_window, state="normal")
        self.set_indicator("done", "Korrekturvorschlag bereit · im STT-Fenster prüfen")

    def accept_suggestion(self):
        if not self.suggestion:
            return
        spoken, written = self.suggestion
        self.settings["replacements"][spoken] = written
        self.save()
        self.refresh_rules()
        self.reject_suggestion()

    def reject_suggestion(self):
        self.suggestion = None
        if self.suggestion_window is None:
            self.suggestion_box.pack_forget()
        else:
            self.dashboard.itemconfigure(self.suggestion_window, state="hidden")

    @staticmethod
    def focused_text():
        """Liest nur den Inhalt des aktuell fokussierten, zugänglichen Textfelds."""
        import uiautomation as auto
        control = auto.GetFocusedControl()
        value_pattern = control.GetPattern(auto.PatternId.ValuePattern)
        if value_pattern:
            return value_pattern.Value
        text_pattern = control.GetPattern(auto.PatternId.TextPattern)
        if text_pattern:
            return text_pattern.DocumentRange.GetText(-1)
        return None

    @staticmethod
    def find_correction(before, after, transcript):
        start = before.find(transcript)
        if start < 0:
            return None
        end = start + len(transcript)
        matcher = SequenceMatcher(None, before, after, autojunk=False)
        for tag, a1, a2, b1, b2 in matcher.get_opcodes():
            if tag != "replace" or a2 <= start or a1 >= end:
                continue
            old = before[a1:a2].strip(" \t\r\n.,;:!?\"'“”")
            new = after[b1:b2].strip(" \t\r\n.,;:!?\"'“”")
            if old and new and len(old) <= 50 and len(new) <= 50:
                return old, new
        return None

    def watch_for_correction(self, transcript, token):
        """Kurzzeitiges, ressourcenschonendes Beobachten nach einem Diktat."""
        try:
            time.sleep(.7)
            baseline = self.focused_text()
            if not baseline or transcript not in baseline:
                logger.info("Lernmodus: aktives Textfeld unterstützt kein Auslesen")
                return
            changed, changed_at = None, 0.0
            deadline = time.time() + 90
            while token == self.correction_token and time.time() < deadline:
                time.sleep(.75)
                current = self.focused_text()
                if not current or current == baseline:
                    continue
                if current != changed:
                    changed, changed_at = current, time.time()
                    continue
                if time.time() - changed_at >= 1.2:
                    correction = self.find_correction(baseline, current, transcript)
                    if correction:
                        self.root.after(0, lambda: self.show_suggestion(*correction))
                    return
        except Exception:
            logger.exception("Lernmodus konnte das aktive Textfeld nicht lesen")

    def start_correction_watch(self, transcript):
        self.correction_token += 1
        if not self.learn_var.get():
            return
        token = self.correction_token
        threading.Thread(target=self.watch_for_correction, args=(transcript, token), daemon=True).start()

    def refresh_history(self):
        if not self.history_view:
            return
        self.history_view.configure(state="normal")
        self.history_view.delete("1.0", "end")
        entries = self.settings.get("history", [])
        if not entries:
            self.history_view.insert("end", "Noch keine Transkriptionen.")
        for index, item in enumerate(entries):
            timestamp = time.strftime("%d.%m. · %H:%M", time.localtime(item.get("at", 0)))
            self.history_view.insert("end", f"{timestamp}\n{item.get('text', '')}\n")
            if index < len(entries) - 1:
                self.history_view.insert("end", "─" * 58 + "\n")
        self.history_view.configure(state="disabled")

    def statistics_text(self):
        entries = self.settings.get("history", [])
        words_total = sum(len(item.get("text", "").split()) for item in entries)
        today = time.strftime("%Y-%m-%d")
        words_today = sum(len(item.get("text", "").split()) for item in entries if time.strftime("%Y-%m-%d", time.localtime(item.get("at", 0))) == today)
        return f"Heute {words_today} Wörter  ·  Gesamt {words_total} Wörter"

    def refresh_statistics(self):
        if hasattr(self, "stats_var"):
            self.stats_var.set(self.statistics_text())

    def clear_history(self):
        self.settings["history"] = []
        self.save()
        if self.current_page == "history":
            self.dashboard.destroy()
            self.build_history_page()
        else:
            self.refresh_history()

    def set_record_button(self, text):
        try:
            if self.record_button.winfo_exists():
                self.record_button.configure(text=text)
        except tk.TclError:
            pass

    def hotkey_loop(self):
        user32 = ctypes.windll.user32
        MOD_CONTROL, VK_SPACE, WM_HOTKEY = 0x0002, 0x20, 0x0312
        user32.RegisterHotKey(None, 1, MOD_CONTROL, VK_SPACE)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                self.root.after(0, self.toggle)
        user32.UnregisterHotKey(None, 1)

    def toggle(self):
        if self.recording:
            self.recording = False
            paste_target = foreground_paste_target() or self.paste_target
            try:
                self.audio_ducker.restore()
            except Exception:
                logger.exception("Systemlautstärke konnte nicht wiederhergestellt werden")
            self.set_record_button("●  Aufnahme starten    Strg + Leertaste")
            self.state.set("Wird transkribiert …")
            self.set_indicator("working", "Text wird verarbeitet …")
            self.click_sound(high=True)
            self.voice_commands_active = self.commands_var.get()
            threading.Thread(target=self.transcribe, args=(paste_target,), daemon=True).start()
            return
        try:
            self.paste_target = foreground_paste_target()
            # Die vorherige STT-Ausgabe wird bereits beim Beginn des nächsten
            # Diktats gelöscht; die Zwischenablage enthält damit nie zwei Texte.
            self.clear_clipboard()
            self.recorder.start()
            self.audio_ducker.apply(self.duck_var.get())
            self.recording = True
            self.set_record_button("■  Aufnahme stoppen    Strg + Leertaste")
            self.state.set("● Aufnahme läuft – sprich einfach los.")
            self.set_indicator("recording", "Aufnahme läuft · Strg + Leertaste")
            self.click_sound()
        except Exception as error:
            try:
                self.audio_ducker.restore()
            except Exception:
                logger.exception("Systemlautstärke konnte nach Fehler nicht wiederhergestellt werden")
            logger.exception("Mikrofonstart fehlgeschlagen")
            self.state.set(f"Mikrofon konnte nicht gestartet werden: {error}")
            self.set_indicator("error", "Mikrofon konnte nicht gestartet werden")

    def transcribe(self, paste_target):
        try:
            audio_file = self.recorder.stop_to_file()
            if self.source_var.get() == "Groq (schnell & genau)":
                self.root.after(0, lambda: self.state.set("Groq verarbeitet dein Diktat …"))
                raw_text = self.transcribe_with_groq(audio_file)
            else:
                choice = self.model_var.get()
                if self.model_name != choice:
                    self.root.after(0, lambda: self.state.set(f"Aktiviere {choice} im Arbeitsspeicher … (einmal pro Programmstart)"))
                    self.model = load_whisper_model(choice, download_root=str(CACHE))
                    self.model_name = choice
                # `verbose=False` würde einen tqdm-Fortschrittsbalken aktivieren.
                # Bei pythonw existiert kein Terminal und tqdm bricht dann mit
                # "NoneType ... write" ab. `None` deaktiviert die Ausgabe sauber.
                result = self.model.transcribe(str(audio_file), language="de", fp16=False, temperature=0, verbose=None)
                raw_text = result["text"]
            output = self.clean(raw_text)
            if getattr(self, "voice_commands_active", True):
                output = self.apply_voice_commands(output)
            pasted = self.copy_and_paste(output, target=paste_target)
            audio_archive = self.archive_audio(audio_file)
            # Texte bleiben vollständig erhalten. Nur die Audiodateien werden
            # separat auf die letzten zehn Aufnahmen begrenzt.
            self.settings["history"] = [{"at": time.time(), "text": output, "audio": audio_archive, "duration": self.recorder.duration}] + self.settings["history"]
            self.save()
            self.root.after(0, lambda: self.finish_and_watch(output, pasted))
        except Exception as error:
            # Exception-Variablen werden nach dem except entfernt; die Nachricht
            # vorher sichern, damit der UI-Callback den eigentlichen Fehler zeigt.
            message = str(error)
            logger.exception("Transkription oder Einfügen fehlgeschlagen")
            self.root.after(0, lambda: self.show_error(message))

    def transcribe_with_groq(self, audio_file: Path) -> str:
        """Sendet eine Aufnahme direkt an Groq, ohne Schlüssel zu protokollieren.

        Groq blockiert auf diesem PC die Python-HTTP-Signatur per Cloudflare.
        Der Windows-Standardclient curl funktioniert dagegen zuverlässig. Der
        Schlüssel wird per Standard-Eingabe übergeben und steht nie in der
        sichtbaren Prozesszeile.
        """
        api_key = self.groq_key_var.get().strip()
        if not api_key:
            raise RuntimeError("Groq API-Schlüssel fehlt. Füge ihn rechts unter Einstellungen ein oder wähle Lokal (Whisper).")
        curl = shutil.which("curl.exe")
        if not curl:
            raise RuntimeError("Windows curl wurde nicht gefunden. Wähle vorübergehend Lokal (Whisper).")
        terms = [written for _spoken, written in self.settings.get("replacements", {}).items()]
        prompt = "Deutsch. Wichtige Schreibweisen: " + ", ".join(terms[:40]) if terms else "Deutsch."
        model = self.settings.get("groq_model")
        if model not in GROQ_MODELS:
            model = GROQ_DEFAULT_MODEL
        curl_config = f'header = "Authorization: Bearer {api_key}"\nheader = "Accept: application/json"\n'
        command = [
            curl, "--config", "-", "--silent", "--show-error", "--fail-with-body", "--max-time", "60",
            "--form", f"model={model}", "--form", "language=de",
            "--form", "temperature=0", "--form", f"prompt={prompt}",
            "--form", f"file=@{audio_file};type=audio/wav",
            "https://api.groq.com/openai/v1/audio/transcriptions",
        ]
        completed = subprocess.run(
            command, input=curl_config, text=True, capture_output=True,
            encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if completed.returncode != 0:
            detail = (completed.stdout or completed.stderr).strip()[:300]
            logger.warning("Groq curl-Fehler (%s): %s", completed.returncode, detail)
            raise RuntimeError("Groq konnte die Aufnahme nicht verarbeiten. Prüfe Internet und API-Schlüssel.")
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            logger.warning("Groq lieferte keine gültige Antwort: %s", completed.stdout[:300])
            raise RuntimeError("Groq hat eine ungültige Antwort zurückgegeben.") from error
        text = payload.get("text", "")
        if not text:
            raise RuntimeError("Groq hat keinen Text zurückgegeben.")
        return text

    def clean(self, text):
        for pattern in FILLERS:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)
        for said, written in sorted(self.settings["replacements"].items(), key=lambda item: len(item[0]), reverse=True):
            text = re.sub(r"\b" + re.escape(said) + r"\b", written, text, flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def apply_voice_commands(text):
        """Einfache, klar benannte Befehle innerhalb des aktuellen Diktats."""
        replacements = {
            r"\bneuer absatz\b": "\n\n",
            r"\bneue zeile\b": "\n",
            r"\bkomma\b": ",",
            r"\bpunkt\b": ".",
            r"\bfragezeichen\b": "?",
            r"\bausrufezeichen\b": "!",
            r"\bdoppelpunkt\b": ":",
            r"\bstrichpunkt\b": ";",
            r"\bbindestrich\b": "-",
        }
        for phrase, replacement in replacements.items():
            text = re.sub(phrase, replacement, text, flags=re.IGNORECASE)
        # "lösche letztes Wort" entfernt das Wort unmittelbar davor.
        text = re.sub(r"\b\S+\s+lösche letztes wort\b", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s+([,.!?;:])", r"\1", text)
        return re.sub(r" *\n *", "\n", text).strip()

    @staticmethod
    def archive_audio(path, retention_days=DEFAULT_AUDIO_RETENTION_DAYS):
        try:
            RECORDINGS.mkdir(exist_ok=True)
            name = f"stt-{int(time.time() * 1000)}.wav"
            shutil.copy2(path, RECORDINGS / name)
            DesktopApp.prune_audio_archive(retention_days)
            return name
        except Exception:
            logger.exception("Aufnahme konnte nicht für den Verlauf gesichert werden")
            return None

    @staticmethod
    def prune_audio_archive(days=DEFAULT_AUDIO_RETENTION_DAYS):
        """Löscht abgelaufene App-Aufnahmen einschließlich der letzten Arbeitskopie."""
        cutoff = time.time() - days * 86_400
        files = [DATA_ROOT / "last_recording.wav"]
        files.extend(path for path in RECORDINGS.glob("stt-*.wav") if re.fullmatch(r"stt-\d+\.wav", path.name))
        removed = False
        for path in files:
            try:
                if not path.is_symlink() and path.is_file() and path.stat().st_mtime <= cutoff:
                    path.unlink()
                    removed = True
            except FileNotFoundError:
                pass
            except OSError:
                logger.warning("Abgelaufene Audioaufnahme konnte nicht entfernt werden: %s", path.name)
        return removed

    def play_audio(self, filename):
        if not filename:
            return
        path = RECORDINGS / filename
        if path.exists():
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)

    @staticmethod
    def open_clipboard():
        """Die Zwischenablage kann kurz von einer anderen App gesperrt sein."""
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        user32.OpenClipboard.argtypes = (ctypes.c_void_p,)
        for _ in range(12):
            if user32.OpenClipboard(None):
                return user32, kernel32
            time.sleep(.05)
        raise RuntimeError("Zwischenablage ist gerade durch ein anderes Programm belegt")

    @staticmethod
    def clear_clipboard():
        if sys.platform == "darwin":
            return
        try:
            from winrt.windows.applicationmodel.datatransfer import Clipboard
            Clipboard.clear()
            logger.info("Vorherige STT-Ausgabe aus Zwischenablage gelöscht")
        except Exception:
            # Eine blockierte Zwischenablage soll die Aufnahme nie verhindern.
            logger.exception("Zwischenablage konnte vor Aufnahme nicht geleert werden")

    @staticmethod
    def copy_and_paste(text, *, target=None):
        # Offizielle Windows-API: aktueller Text ist einfügbar, wird aber nicht
        # in der Win+V-Historie abgelegt und auch nicht an andere Geräte gesendet.
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError("Whisper hat keinen Text erkannt")
        DesktopApp.copy_only(text)
        if sys.platform == "darwin":
            try:
                from ApplicationServices import AXIsProcessTrusted
                if not AXIsProcessTrusted():
                    return False
                import Quartz
                time.sleep(.18)
                for pressed in (True, False):
                    event = Quartz.CGEventCreateKeyboardEvent(None, 9, pressed)  # macOS virtual key for V
                    if event is None:
                        return False
                    Quartz.CGEventSetFlags(event, Quartz.kCGEventFlagMaskCommand)
                    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
                return True
            except Exception:
                logger.exception("Automatisches Einfügen auf macOS fehlgeschlagen; Text bleibt kopiert")
                return False
        if target:
            time.sleep(.18)
        return send_paste_shortcut(target)

    @staticmethod
    def copy_only(text):
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError("Kein Text zum Kopieren vorhanden")
        if sys.platform == "darwin":
            subprocess.run(["/usr/bin/pbcopy"], input=text.encode("utf-8"), check=True)
            return
        from winrt.windows.applicationmodel.datatransfer import Clipboard, ClipboardContentOptions, DataPackage
        package = DataPackage()
        package.set_text(text)
        options = ClipboardContentOptions()
        options.is_allowed_in_history = False
        options.is_roamable = False
        for attempt in range(15):
            try:
                if not Clipboard.set_content_with_options(package, options):
                    raise RuntimeError("Zwischenablage konnte nicht geöffnet werden")
                Clipboard.flush()
                break
            except Exception:
                if attempt == 14:
                    raise
                time.sleep(.1)
        logger.info("Text in Zwischenablage gespeichert, ohne Win+V-Historie")

    def finish(self, output, pasted):
        try:
            if self.preview.winfo_exists():
                self.preview.delete("1.0", "end"); self.preview.insert("1.0", output)
        except tk.TclError:
            pass
        message = "Fertig · Einfügen ausgelöst" if pasted else "Text kopiert · mit Strg+V einfügen"
        self.state.set(message)
        self.set_indicator("done", message)
        self.refresh_history()
        self.refresh_statistics()

    def finish_and_watch(self, output, pasted):
        self.finish(output, pasted)
        if pasted:
            self.start_correction_watch(output)

    def show_error(self, message):
        self.state.set(f"Fehler bei der Transkription: {message}")
        self.set_indicator("error", "Fehler bei der Transkription")

    def quit(self):
        if self.recording:
            self.recorder.stream.close()
        try:
            self.audio_ducker.restore()
        except Exception:
            logger.exception("Systemlautstärke konnte beim Beenden nicht wiederhergestellt werden")
        try:
            self.indicator.destroy()
        except (AttributeError, tk.TclError):
            pass
        self.instance_active = False
        try:
            self.instance_socket.close()
        except (AttributeError, OSError):
            pass
        self.root.destroy()

    def run(self):
        if self.is_secondary_instance:
            return
        self.root.mainloop()


if __name__ == "__main__":
    # Der frühere Tkinter-Start ist nicht mehr eigenständig erreichbar.
    # Die Datei liefert weiterhin die gemeinsame Audio-/Transkriptionslogik
    # für die neue Qt-Oberfläche.
    from stt_qt import main
    raise SystemExit(main())


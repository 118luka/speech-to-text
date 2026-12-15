
"""Verarbeitet abgeschlossene Sprachabschnitte, während die Aufnahme weiterläuft."""

from pathlib import Path
import tempfile
from threading import Event, Thread
import wave

import numpy as np

from speech_detection import PADDING_SAMPLES, SAMPLE_RATE, SpeechRanges


TARGET_SPEECH_FRAMES = 18 * SAMPLE_RATE


class LiveDictation:
    def __init__(self, frames, transcribe):
        self._frames = frames
        self._transcribe = transcribe
        self._stopped = Event()
        self._cancelled = Event()
        self._texts = []
        self._error = None
        self._worker = Thread(target=self._run, name="stt-live-groq", daemon=True)
        self._worker.start()

    @classmethod
    def from_recording(cls, recording, transcribe):
        with wave.open(str(recording), "rb") as source:
            if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, SAMPLE_RATE):
                raise ValueError("Für die Fortsetzung wird 16-kHz-Mono-PCM benötigt.")
            return cls([source.readframes(source.getnframes())], transcribe)

    def cancel(self):
        self._cancelled.set()
        self._stopped.set()

    def finish(self):
        """Erst aufrufen, nachdem der Mikrofonstream beendet wurde."""
        self._stopped.set()
        self._worker.join()
        if self._error is not None and not self._cancelled.is_set():
            raise self._error
        return "" if self._cancelled.is_set() else " ".join(self._texts)

    def _run(self):
        try:
            self._process()
        except Exception as error:
            self._error = error

    def _process(self):
        detector = SpeechRanges()
        cursor = 0
        buffer = bytearray()
        buffer_start = 0
        ranges = []
        speech_frames = 0
        with tempfile.TemporaryDirectory(prefix="stt-live-") as folder:
            audio = Path(folder) / "speech.wav"
            while not self._cancelled.is_set():
                final = self._stopped.is_set()
                frames = self._frames[cursor:]
                cursor += len(frames)
                pcm = b""
                if frames:
                    if isinstance(frames[0], bytes):
                        pcm = b"".join(frames)
                    else:
                        samples = np.concatenate(frames)
                        pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
                    buffer.extend(pcm)
                for start, end in detector.feed(pcm, final=final):
                    if self._cancelled.is_set():
                        return
                    ranges.append((start, end))
                    speech_frames += end - start
                    if speech_frames >= TARGET_SPEECH_FRAMES:
                        self._send(audio, buffer, buffer_start, ranges)
                        del buffer[:(end - buffer_start) * 2]
                        buffer_start = end
                        ranges.clear()
                        speech_frames = 0
                if not ranges:
                    # Preserve the beginning of an active utterance and its
                    # padding; older silence cannot be included in a result.
                    anchor = detector.start if detector.start is not None else detector.offset
                    keep_from = max(buffer_start, anchor - PADDING_SAMPLES)
                    del buffer[:(keep_from - buffer_start) * 2]
                    buffer_start = keep_from
                if final:
                    if ranges:
                        self._send(audio, buffer, buffer_start, ranges)
                    return
                self._stopped.wait(0.10)

    def _send(self, audio, buffer, offset, ranges):
        if self._cancelled.is_set():
            return
        with wave.open(str(audio), "wb") as target:
            target.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            for start, end in ranges:
                target.writeframesraw(buffer[(start - offset) * 2:(end - offset) * 2])
        previous = self._texts[-1] if self._texts else ""
        if self._cancelled.is_set():
            return
        text = self._transcribe(audio, previous, self._cancelled.is_set).strip()
        if text and not self._cancelled.is_set():
            self._texts.append(text)


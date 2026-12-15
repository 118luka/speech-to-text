"""Silero-Spracherkennung für die 16-kHz-Mono-Aufnahmen der Desktop-App."""

from functools import lru_cache
from pathlib import Path
from threading import Lock
import wave

import numpy as np


SAMPLE_RATE = 16_000
FRAME_SIZE = 512
SILENCE_FRAMES = 10
MIN_SPEECH_FRAMES = 3
PADDING_SAMPLES = 1_920
MODEL = Path(__file__).with_name("models") / "silero_vad_16k.onnx"
_session_lock = Lock()


def speech_detector():
    with _session_lock:
        return _load_detector()


@lru_cache(maxsize=1)
def _load_detector():
    from onnxruntime import InferenceSession, SessionOptions

    options = SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    return InferenceSession(str(MODEL), sess_options=options, providers=["CPUExecutionProvider"])


class SpeechRanges:
    """Liefert gepolsterte Sprachbereiche nach einer erkannten Pause."""

    def __init__(self):
        self.session = speech_detector()
        self.sample_rate = np.array(SAMPLE_RATE, dtype=np.int64)
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.frame = np.zeros((1, 64 + FRAME_SIZE), dtype=np.float32)
        self.pending = b""
        self.offset = 0
        self.start = None
        self.last_speech = 0
        self.speech_frames = 0

    def feed(self, pcm, *, final=False):
        pcm = self.pending + pcm
        frame_bytes = FRAME_SIZE * 2
        complete = len(pcm) if final else len(pcm) // frame_bytes * frame_bytes
        self.pending = pcm[complete:]
        for position in range(0, complete, frame_bytes):
            block = np.frombuffer(pcm[position:min(complete, position + frame_bytes)], dtype="<i2")
            self.frame[0, :64] = self.frame[0, -64:]
            self.frame[0, 64:64 + len(block)] = block.astype(np.float32) / 32768
            self.frame[0, 64 + len(block):] = 0
            probability, self.state = self.session.run(
                None, {"input": self.frame, "state": self.state, "sr": self.sample_rate},
            )
            offset = self.offset
            self.offset += len(block)
            if probability.item() >= (0.35 if self.start is not None else 0.5):
                if self.start is None:
                    self.start = offset
                self.last_speech = self.offset
                self.speech_frames += 1
            elif self.start is not None and self.offset - self.last_speech >= SILENCE_FRAMES * FRAME_SIZE:
                yield from self._close_range()
        if final and self.start is not None:
            yield from self._close_range()

    def _close_range(self):
        if self.speech_frames >= MIN_SPEECH_FRAMES:
            yield max(0, self.start - PADDING_SAMPLES), min(self.offset, self.last_speech + PADDING_SAMPLES)
        self.start = None
        self.speech_frames = 0


def _speech_ranges(pcm):
    yield from SpeechRanges().feed(pcm, final=True)


def prepare_speech(source: Path, destination: Path) -> Path | None:
    """Kürzt nur die Transkriptionskopie. None steht für fehlende Sprache."""
    with wave.open(str(source), "rb") as recording:
        params = recording.getparams()
        if (params.nchannels, params.sampwidth, params.framerate) != (1, 2, SAMPLE_RATE):
            raise ValueError("Für die Spracherkennung wird 16-kHz-Mono-PCM benötigt.")
        pcm = recording.readframes(params.nframes)
    if pcm.count(b"\0") == len(pcm):
        return None

    ranges = list(_speech_ranges(pcm))
    if not ranges:
        return None
    if ranges == [(0, params.nframes)]:
        return source
    with wave.open(str(destination), "wb") as target:
        target.setparams(params)
        for start, end in ranges:
            target.writeframesraw(pcm[start * 2:end * 2])
    return destination

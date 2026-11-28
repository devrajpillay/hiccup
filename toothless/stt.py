"""TOOTHLESS ears — local Whisper (faster-whisper, int8 CPU) fed by sounddevice.

Modes
  push   : hold/click the mic (or menu-bar "Listen") → capture → transcribe
  wake   : always listening; only utterances starting with a wake word are sent
  always : always listening; every utterance is sent
"""
from __future__ import annotations

import re
import threading
import time
from typing import Callable

import numpy as np

from . import config

Emit = Callable[[str, dict], None]
OnText = Callable[[str], None]

SR = 16000
BLOCK = 1024
_HALLUCINATIONS = {"you", "thank you", "thanks for watching", "bye", "the end", "so", "oh", "uh", "hmm", "mm"}


class Listener:
    def __init__(self, emit: Emit, on_text: OnText):
        self.emit = emit
        self.on_text = on_text
        self.mode = config.LISTEN_MODE
        self.model = None
        self.ready = False
        self._stream = None
        self._frames: list[np.ndarray] = []
        self._capturing = False          # push-to-talk capture in progress
        self._voice_since: float | None = None
        self._last_voice = 0.0
        self._lock = threading.Lock()
        self._last_level_emit = 0.0
        self.muted = False
        self.paused = False              # set while TOOTHLESS speaks (avoid hearing itself)
        threading.Thread(target=self._load, daemon=True, name="stt-load").start()

    # ---- model --------------------------------------------------------------
    def _load(self) -> None:
        try:
            from faster_whisper import WhisperModel
            self.model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
            self.ready = True
            self.emit("stt", {"ready": True, "model": config.WHISPER_MODEL})
            self.start_stream()
        except Exception as e:
            self.emit("stt", {"ready": False, "error": str(e)[:200]})

    # ---- audio stream -------------------------------------------------------
    def start_stream(self) -> None:
        if self._stream is not None:
            return
        try:
            import sounddevice as sd
            self._stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=BLOCK,
                                          callback=self._cb)
            self._stream.start()
            self.emit("mic", {"on": True})
        except Exception as e:
            self._stream = None
            self.emit("mic", {"on": False, "error": str(e)[:200]})

    def _cb(self, indata, frames, t, status) -> None:  # runs on PortAudio thread
        mono = indata[:, 0].copy()
        level = float(np.sqrt(np.mean(mono ** 2)))
        now = time.time()
        if now - self._last_level_emit > 0.07:
            self._last_level_emit = now
            self.emit("level", {"v": min(1.0, level * 12)})
        if self.muted or self.paused:
            return
        if self._capturing:
            self._frames.append(mono)
            if len(self._frames) * BLOCK / SR > config.MAX_UTTERANCE_SECS:
                threading.Thread(target=self.ptt_stop, daemon=True).start()
            return
        if self.mode in ("wake", "always"):
            self._vad(mono, level, now)

    # ---- energy VAD for hands-free modes -----------------------------------
    def _vad(self, mono: np.ndarray, level: float, now: float) -> None:
        speaking = level > config.MIC_THRESHOLD
        if speaking:
            if self._voice_since is None:
                self._voice_since = now
                self._frames = []
                self.emit("listening", {"on": True})
            self._last_voice = now
            self._frames.append(mono)
        elif self._voice_since is not None:
            self._frames.append(mono)
            dur = now - self._voice_since
            if now - self._last_voice > config.SILENCE_SECS or dur > config.MAX_UTTERANCE_SECS:
                frames, self._frames = self._frames, []
                self._voice_since = None
                self.emit("listening", {"on": False})
                if dur >= 0.45:
                    threading.Thread(target=self._finish, args=(frames, True), daemon=True).start()

    # ---- push to talk -------------------------------------------------------
    def ptt_start(self) -> None:
        if not self.ready:
            self.emit("error", {"text": "ears still warming up"})
            return
        self.start_stream()
        with self._lock:
            self._frames = []
            self._capturing = True
        self.emit("listening", {"on": True})

    def ptt_stop(self) -> None:
        with self._lock:
            if not self._capturing:
                return
            self._capturing = False
            frames, self._frames = self._frames, []
        self.emit("listening", {"on": False})
        self._finish(frames, False)

    # ---- transcribe ---------------------------------------------------------
    def _finish(self, frames: list[np.ndarray], gated: bool) -> None:
        if not frames or self.model is None:
            return
        audio = np.concatenate(frames).astype(np.float32)
        if len(audio) < SR * 0.4:
            return
        self.emit("status", {"text": "transcribing"})
        try:
            segs, _ = self.model.transcribe(audio, beam_size=1, language="en", vad_filter=False,
                                            condition_on_previous_text=False)
            text = " ".join(s.text.strip() for s in segs).strip()
        except Exception as e:
            self.emit("error", {"text": f"stt: {e}"})
            return
        norm = re.sub(r"[^a-z ]", "", text.lower()).strip()
        if not norm or norm in _HALLUCINATIONS or len(norm) < 3:
            self.emit("status", {"text": "idle"})
            return
        if gated and self.mode == "wake":
            hit = None
            for w in sorted(config.WAKE_WORDS, key=len, reverse=True):
                if norm.startswith(w):
                    hit = w
                    break
            if hit is None:
                self.emit("status", {"text": "idle"})
                return
            text = text[len(hit):].lstrip(" ,.!?") if len(norm) > len(hit) else "Yes?"
            if not text.strip():
                text = "Yes?"
        self.emit("heard", {"text": text})
        self.on_text(text)

    def set_mode(self, mode: str) -> str:
        if mode in ("push", "wake", "always"):
            self.mode = mode
            self._voice_since = None
            self._frames = []
        return self.mode

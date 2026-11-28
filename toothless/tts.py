"""TOOTHLESS voice — sentence-streamed speech.

Default: macOS `say` (Moira = Irish, FRIDAY-style). If ELEVENLABS_API_KEY is set
in .env, ElevenLabs is used instead (played with afplay). Text streams in as
tokens; whole sentences are queued so TOOTHLESS starts talking while the brain
is still writing."""
from __future__ import annotations

import os
import queue
import re
import subprocess
import tempfile
import threading
from typing import Callable

import requests

from . import config

Emit = Callable[[str, dict], None]

_MD = [
    (re.compile(r"```.*?```", re.S), " code block "),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"\*\*|__|~~|\*|_(?=\w)"), ""),
    (re.compile(r"^#{1,6}\s*", re.M), ""),
    (re.compile(r"^\s*[-•*]\s+", re.M), ""),
    (re.compile(r"\[([^\]]+)\]\([^)]+\)"), r"\1"),
    (re.compile(r"https?://\S+"), "link"),
    (re.compile(r"[\U0001F300-\U0001FAFF☀-➿]"), ""),
]
_SENT_END = re.compile(r"(?<=[.!?])\s+|(?<=[.!?])$|\n+")


def clean_for_speech(text: str) -> str:
    for rx, rep in _MD:
        text = rx.sub(rep, text)
    return re.sub(r"\s+", " ", text).strip()


class Speaker:
    def __init__(self, emit: Emit):
        self.emit = emit
        self.q: queue.Queue[str | None] = queue.Queue()
        self.enabled = config.SPEAK_REPLIES
        self._proc: subprocess.Popen | None = None
        self._buf = ""
        self._gen = 0                       # generation — bump to drop stale queue items
        self._speaking = False
        self._lock = threading.Lock()
        self._eleven = config.has_key("ELEVENLABS_API_KEY")
        threading.Thread(target=self._loop, daemon=True, name="tts").start()

    # ---- streaming input ----------------------------------------------------
    def feed(self, token: str) -> None:
        """Feed streamed text; complete sentences get queued immediately."""
        self._buf += token
        parts = _SENT_END.split(self._buf)
        if len(parts) > 1:
            for s in parts[:-1]:
                self._enqueue(s)
            self._buf = parts[-1]

    def flush(self) -> None:
        if self._buf.strip():
            self._enqueue(self._buf)
        self._buf = ""

    def say(self, text: str) -> None:
        self.stop()
        for s in _SENT_END.split(text):
            self._enqueue(s)

    def _enqueue(self, s: str) -> None:
        s = clean_for_speech(s)
        if s and self.enabled:
            self.q.put(f"{self._gen}\x00{s}")

    # ---- control ------------------------------------------------------------
    def stop(self) -> None:
        self._gen += 1
        self._buf = ""
        with self.q.mutex:
            self.q.queue.clear()
        self._kill()

    def toggle(self) -> bool:
        self.enabled = not self.enabled
        if not self.enabled:
            self.stop()
        return self.enabled

    @property
    def speaking(self) -> bool:
        return self._speaking

    def _kill(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
            self._proc = None

    # ---- worker -------------------------------------------------------------
    def _loop(self) -> None:
        while True:
            item = self.q.get()
            if item is None:
                continue
            gen, _, text = item.partition("\x00")
            if int(gen) != self._gen:
                continue
            self._speaking = True
            self.emit("speaking", {"on": True, "text": text})
            try:
                if self._eleven:
                    self._eleven_say(text)
                else:
                    self._mac_say(text)
            except Exception as e:
                self.emit("error", {"text": f"tts: {e}"})
            finally:
                self._speaking = False
                if self.q.empty():
                    self.emit("speaking", {"on": False})

    def _mac_say(self, text: str) -> None:
        with self._lock:
            self._proc = subprocess.Popen(["say", "-v", config.VOICE, "-r", str(config.VOICE_RATE), text],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p = self._proc
        p.wait()

    def _eleven_say(self, text: str) -> None:
        key = os.getenv("ELEVENLABS_API_KEY", "")
        voice = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
        r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                          headers={"xi-api-key": key, "accept": "audio/mpeg"},
                          json={"text": text, "model_id": "eleven_turbo_v2_5"}, timeout=30)
        if r.status_code != 200:
            return self._mac_say(text)
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            f.write(r.content)
            path = f.name
        with self._lock:
            self._proc = subprocess.Popen(["afplay", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p = self._proc
        p.wait()
        try:
            os.unlink(path)
        except OSError:
            pass

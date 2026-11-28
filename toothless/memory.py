"""Tiny persistent key/value memory + conversation history (JSON on disk)."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from . import config


class _JsonStore:
    def __init__(self, path: Path, default: Any):
        self.path = path
        self._lock = threading.Lock()
        self._data = default
        if path.exists():
            try:
                self._data = json.loads(path.read_text("utf-8"))
            except Exception:
                self._data = default

    def _flush(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)


class Memory(_JsonStore):
    def __init__(self):
        super().__init__(config.MEMORY_FILE, {})

    def remember(self, key: str, value: str) -> None:
        with self._lock:
            self._data[key.strip()] = value.strip()
            self._flush()

    def forget(self, key: str) -> bool:
        with self._lock:
            ok = self._data.pop(key.strip(), None) is not None
            self._flush()
            return ok

    def all(self) -> dict[str, str]:
        with self._lock:
            return dict(self._data)


class History(_JsonStore):
    """Rolling conversation log used for the HUD + brain context."""

    def __init__(self, keep: int = 40):
        super().__init__(config.HISTORY_FILE, [])
        self.keep = keep

    def add(self, role: str, text: str) -> None:
        with self._lock:
            self._data.append({"role": role, "text": text})
            self._data = self._data[-self.keep :]
            self._flush()

    def recent(self, n: int = 12) -> list[dict]:
        with self._lock:
            return list(self._data[-n:])

    def clear(self) -> None:
        with self._lock:
            self._data = []
            self._flush()

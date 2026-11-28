"""Agent pool — fan heavy tasks out to MIN..MAX parallel TOOTHLESS agents."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from . import config

Worker = Callable[[str], str]
Emit = Callable[[str, dict], None]


class AgentPool:
    def __init__(self, worker: Worker, emit: Emit):
        self.worker = worker
        self.emit = emit
        self._active = 0
        self._lock = threading.Lock()

    @property
    def active(self) -> int:
        return self._active

    def _tick(self, delta: int, total: int):
        with self._lock:
            self._active += delta
            self.emit("agents", {"active": self._active, "total": total})

    def run(self, tasks: list[str]) -> str:
        tasks = [t for t in (tasks or []) if isinstance(t, str) and t.strip()]
        if not tasks:
            return "no tasks given"
        tasks = tasks[: config.MAX_AGENTS * 3]
        workers = max(config.MIN_AGENTS, min(config.MAX_AGENTS, len(tasks)))
        results: dict[int, str] = {}

        def go(i: int, task: str) -> tuple[int, str]:
            self._tick(+1, len(tasks))
            try:
                return i, self.worker(task)
            except Exception as e:
                return i, f"agent failed: {e}"
            finally:
                self._tick(-1, len(tasks))

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="agent") as pool:
            futs = [pool.submit(go, i, t) for i, t in enumerate(tasks)]
            for f in as_completed(futs):
                i, out = f.result()
                results[i] = out
        self.emit("agents", {"active": 0, "total": 0})
        return "\n\n".join(f"### Agent {i+1}: {tasks[i][:70]}\n{results.get(i, '')}" for i in range(len(tasks)))

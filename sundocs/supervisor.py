from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class ProcessSpec:
    name: str
    argv: list[str]
    cwd: Path
    env: dict[str, str] = field(default_factory=dict)


@dataclass
class _Entry:
    spec: ProcessSpec
    proc: object | None = None
    started_at: float = 0.0
    restart_at: float | None = None
    backoff: float = 2.0
    restarts: int = 0
    last_exit: int | None = None
    error: str = ""


def kill_tree(pid: int) -> None:
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )


class Supervisor:
    def __init__(
        self,
        specs: list[ProcessSpec],
        log_dir: Path,
        popen: Callable = subprocess.Popen,
        clock: Callable[[], float] = time.monotonic,
        killer: Callable[[int], None] = kill_tree,
    ):
        self._entries = {spec.name: _Entry(spec) for spec in specs}
        self._log_dir = Path(log_dir)
        self._popen = popen
        self._clock = clock
        self._killer = killer
        self._lock = threading.Lock()
        self._stopping = False

    def _log_path(self, name: str) -> Path:
        return self._log_dir / f"{name}.log"

    def _spawn(self, entry: _Entry) -> None:
        self._log_dir.mkdir(parents=True, exist_ok=True)
        Path(entry.spec.cwd).mkdir(parents=True, exist_ok=True)
        with open(self._log_path(entry.spec.name), "ab") as log:
            entry.proc = self._popen(
                entry.spec.argv,
                cwd=str(entry.spec.cwd),
                env={**os.environ, **entry.spec.env},
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        entry.started_at = self._clock()
        entry.restart_at = None
        entry.error = ""

    def _schedule_restart(self, entry: _Entry, now: float) -> None:
        entry.restart_at = now + entry.backoff
        entry.backoff = min(entry.backoff * 2, 60.0)

    def start_all(self) -> None:
        with self._lock:
            if self._stopping:
                return
            for entry in self._entries.values():
                self._spawn(entry)

    def poll_once(self) -> None:
        with self._lock:
            if self._stopping:
                return
            now = self._clock()
            for entry in self._entries.values():
                if entry.proc is None:
                    if entry.restart_at is not None and now >= entry.restart_at:
                        entry.restarts += 1
                        try:
                            self._spawn(entry)
                        except OSError as exc:
                            entry.error = f"启动失败：{exc}"
                            self._schedule_restart(entry, now)
                    continue
                code = entry.proc.poll()
                if code is None:
                    if now - entry.started_at > 60:
                        entry.backoff = 2.0
                    continue
                entry.proc = None
                entry.last_exit = code
                self._schedule_restart(entry, now)

    def restart(self, name: str, delay: float = 1.0) -> None:
        """结束子进程，delay 秒后由 poll_once 重新拉起（留出时间释放端口）；不计入崩溃退避。"""
        with self._lock:
            entry = self._entries.get(name)
            if entry is None or self._stopping:
                return
            if entry.proc is not None and entry.proc.poll() is None:
                self._killer(entry.proc.pid)
            entry.proc = None
            entry.restart_at = self._clock() + delay

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.wait(1.0):
            self.poll_once()

    def stop_all(self) -> None:
        with self._lock:
            self._stopping = True
            for entry in self._entries.values():
                if entry.proc is not None and entry.proc.poll() is None:
                    self._killer(entry.proc.pid)

    def _tail(self, name: str, size: int = 2000) -> str:
        path = self._log_path(name)
        if not path.exists():
            return ""
        with open(path, "rb") as log:
            log.seek(0, os.SEEK_END)
            log.seek(max(0, log.tell() - size))
            data = log.read()
        return data.decode("utf-8", "replace")

    def status(self) -> dict:
        with self._lock:
            return {
                name: {
                    "running": entry.proc is not None and entry.proc.poll() is None,
                    "pid": getattr(entry.proc, "pid", None),
                    "restarts": entry.restarts,
                    "last_exit": entry.last_exit,
                    "log_tail": self._tail(name) if entry.last_exit is not None else "",
                    "error": entry.error,
                }
                for name, entry in self._entries.items()
            }

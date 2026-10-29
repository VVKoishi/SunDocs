from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HEARTBEAT_SECONDS = 30.0
CTRL_EVENT_NAMES = {0: "CTRL_C_EVENT", 1: "CTRL_BREAK_EVENT", 2: "CTRL_CLOSE_EVENT", 5: "CTRL_LOGOFF_EVENT", 6: "CTRL_SHUTDOWN_EVENT"}
# 后台运行时被忽略的控制台事件：Ctrl+C 和 Ctrl+Break。关闭控制台、注销、关机仍然正常退出。
IGNORED_IN_BACKGROUND = (0, 1)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def sample_processes() -> dict:
    """记录当前正在运行的进程名，供事后对照是不是某个程序把服务结束了。"""
    if sys.platform != "win32":
        return {}
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
        if not snapshot or snapshot == wintypes.HANDLE(-1).value:
            return {}
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
                return {}
            names: set[str] = set()
            while True:
                name = entry.szExeFile.strip()
                if name:
                    names.add(name)
                entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
        finally:
            kernel32.CloseHandle(snapshot)
        return {"names": sorted(names, key=str.casefold)}
    except Exception:
        return {}


def format_processes(sample: dict) -> str:
    names = sample.get("names") if isinstance(sample, dict) else None
    if not isinstance(names, list) or not names:
        return ""
    return "，".join(str(name) for name in names)


class Lifecycle:
    """记录 sundocs 的启动、退出和被打断的原因：lifecycle.log（可读的时间线）和 heartbeat.json（最后一次存活的证据）。"""

    def __init__(self, log_dir: Path):
        self.log_file = Path(log_dir) / "lifecycle.log"
        self.heartbeat_file = Path(log_dir) / "heartbeat.json"
        self._lock = threading.Lock()

    def event(self, message: str) -> None:
        line = f"{_now()} {message}\n"
        with self._lock:
            try:
                self.log_file.parent.mkdir(parents=True, exist_ok=True)
                with open(self.log_file, "a", encoding="utf-8") as handle:
                    handle.write(line)
            except OSError:
                pass

    def write_heartbeat(
        self,
        state: str,
        reason: str = "",
        pid: int | None = None,
        processes: dict | None = None,
    ) -> None:
        payload = {"pid": pid or os.getpid(), "time": time.time(), "state": state, "reason": reason}
        if processes:
            payload["processes"] = processes
        with self._lock:
            try:
                self.heartbeat_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.heartbeat_file.with_suffix(".tmp")
                tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self.heartbeat_file)
            except OSError:
                pass

    def read_heartbeat(self) -> dict | None:
        try:
            data = json.loads(self.heartbeat_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def describe_previous_run(self, now: float | None = None) -> str:
        """根据心跳文件说明上一次运行是怎么结束的。"""
        beat = self.read_heartbeat()
        if beat is None:
            return "没有找到上一次运行的记录（首次启动，或记录被删除）"
        pid = beat.get("pid")
        seen = datetime.fromtimestamp(float(beat.get("time", 0))).strftime("%H:%M:%S")
        if beat.get("state") == "exited":
            return f"上一次运行（PID {pid}）自行退出于 {seen}：{beat.get('reason') or '原因未记录'}"
        age = (now if now is not None else time.time()) - float(beat.get("time", 0))
        return (
            f"上一次运行（PID {pid}）最后一次心跳在 {seen}（{age / 60:.1f} 分钟前），之后没有任何退出记录："
            "进程是被外部强制结束的（任务管理器、taskkill、或所属的父进程/作业被关闭时连带结束），自己没有机会写日志"
        )

    def previous_processes_note(self) -> str | None:
        """上一次是被强制结束时，把最后一次心跳里的进程名快照写出来。正常退出没有这份快照。"""
        beat = self.read_heartbeat()
        if beat is None or beat.get("state") == "exited":
            return None
        sample = beat.get("processes")
        names = sample.get("names") if isinstance(sample, dict) else None
        if not isinstance(names, list) or not names:
            return None
        return "结束前正在运行的进程：" + "，".join(str(name) for name in names)

    def start_heartbeat(self, stop: threading.Event, interval: float = HEARTBEAT_SECONDS) -> threading.Thread:
        self.write_heartbeat("running", processes=sample_processes())

        def beat() -> None:
            while not stop.wait(interval):
                self.write_heartbeat("running", processes=sample_processes())

        thread = threading.Thread(target=beat, name="heartbeat", daemon=True)
        thread.start()
        return thread

    def record_exit(self, reason: str) -> None:
        self.write_heartbeat("exited", reason)
        self.event(f"退出（PID {os.getpid()}）：{reason}")


class ConsoleGuard:
    """后台运行时忽略 Ctrl+C / Ctrl+Break，并把每次收到的控制台事件记下来。

    观察到 sundocs 在后台常被"^C"结束（外部往它所在的控制台发了 Ctrl+C，时间点和对话里新消息到达吻合），
    这是单纯的中断信号，不是要它退出；前台运行（自己在终端里按 Ctrl+C 想停）不安装，行为不变。
    """

    def __init__(self, lifecycle: Lifecycle, background: bool):
        self._lifecycle = lifecycle
        self._background = background
        self.last_event: str | None = None
        self._callback = None  # 保持引用，避免被回收

    def handle(self, event: int) -> bool:
        name = CTRL_EVENT_NAMES.get(event, f"事件 {event}")
        self.last_event = name
        ignored = self._background and event in IGNORED_IN_BACKGROUND
        self._lifecycle.event(f"收到控制台事件 {name}：{'已忽略（后台运行）' if ignored else '按默认方式处理，进程将退出'}")
        return ignored

    def install(self) -> bool:
        if sys.platform != "win32":
            return False
        handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
        self._callback = handler_type(lambda event: 1 if self.handle(int(event)) else 0)
        return bool(ctypes.windll.kernel32.SetConsoleCtrlHandler(self._callback, 1))


def describe_context() -> str:
    """启动时记录进程环境：谁启动的、是否在作业对象里，供以后分析被结束的原因。"""
    parts = [f"PID {os.getpid()}", f"父进程 PID {os.getppid()}", f"解释器 {Path(sys.executable).name}"]
    if sys.platform == "win32":
        try:
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.IsProcessInJob.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))
            in_job = wintypes.BOOL(0)
            if kernel32.IsProcessInJob(kernel32.GetCurrentProcess(), None, ctypes.byref(in_job)):
                parts.append(f"在作业对象中={bool(in_job.value)}")
            sharing = kernel32.GetConsoleProcessList((ctypes.c_uint * 16)(), 16)
            parts.append(f"共用控制台的进程数={sharing}")
        except Exception as exc:  # 只是诊断信息
            parts.append(f"环境探测失败：{exc}")
    return "，".join(parts)


def background_streams(log_dir: Path) -> tuple[object, object]:
    """后台运行时把标准输出/错误写到日志文件，行缓冲；没有控制台也不会因写不出而报错。"""
    log_dir.mkdir(parents=True, exist_ok=True)
    out = open(log_dir / "console.out", "a", encoding="utf-8", buffering=1, errors="replace")
    err = open(log_dir / "console.err", "a", encoding="utf-8", buffering=1, errors="replace")
    return out, err


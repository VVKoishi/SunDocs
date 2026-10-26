from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HEARTBEAT_SECONDS = 30.0
# 可用物理内存低于这个值，或使用率达到这个百分比，就在时间线里记一条，避免心跳文件被覆盖后看不出过程。
LOW_AVAIL_MB = 1024
HIGH_LOAD = 90
MEMORY_WARN_INTERVAL = 600.0
CREATE_NO_WINDOW = 0x08000000
CTRL_EVENT_NAMES = {0: "CTRL_C_EVENT", 1: "CTRL_BREAK_EVENT", 2: "CTRL_CLOSE_EVENT", 5: "CTRL_LOGOFF_EVENT", 6: "CTRL_SHUTDOWN_EVENT"}
# 后台运行时被忽略的控制台事件：Ctrl+C 和 Ctrl+Break。关闭控制台、注销、关机仍然正常退出。
IGNORED_IN_BACKGROUND = (0, 1)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sample_memory() -> dict:
    """本进程工作集和整机物理内存。探测失败时返回空，心跳照常写。"""
    if sys.platform != "win32":
        return {}
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
        kernel32.GlobalMemoryStatusEx.restype = ctypes.c_int
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), ctypes.c_ulong]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        status = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {}
        counters = PROCESS_MEMORY_COUNTERS(cb=ctypes.sizeof(PROCESS_MEMORY_COUNTERS))
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return {}
        return {
            "process_mb": counters.WorkingSetSize // (1024 * 1024),
            "avail_mb": status.ullAvailPhys // (1024 * 1024),
            "total_mb": status.ullTotalPhys // (1024 * 1024),
            "load": int(status.dwMemoryLoad),
        }
    except Exception:
        return {}


def format_memory(sample: dict) -> str:
    return (
        f"本进程 {sample.get('process_mb')}MB，系统可用 {sample.get('avail_mb')}MB"
        f" / 共 {sample.get('total_mb')}MB（已用 {sample.get('load')}%）"
    )


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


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


def _working_set_mb(kernel32, psapi, pid: int) -> int:
    if pid <= 0:
        return 0
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return 0
    try:
        counters = PROCESS_MEMORY_COUNTERS(cb=ctypes.sizeof(PROCESS_MEMORY_COUNTERS))
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return 0
        return int(counters.WorkingSetSize // (1024 * 1024))
    finally:
        kernel32.CloseHandle(handle)


def sample_processes(limit: int = 15) -> dict:
    """当前正在运行的进程。top 是占用物理内存最高的若干个；names 是全部进程名，方便对上体积不大的结束者。"""
    if sys.platform != "win32":
        return {}
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
        if not snapshot or snapshot == wintypes.HANDLE(-1).value:
            return {}
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
                return {}
            found: list[tuple[int, str, int]] = []
            while True:
                name = entry.szExeFile.strip()
                pid = int(entry.th32ProcessID)
                if name:
                    found.append((_working_set_mb(kernel32, psapi, pid), name, pid))
                entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
        finally:
            kernel32.CloseHandle(snapshot)
        found.sort(key=lambda item: (-item[0], item[1].casefold()))
        names = sorted({name for _, name, _ in found}, key=str.casefold)
        top = [{"name": name, "pid": pid, "mb": mb} for mb, name, pid in found[:limit]]
        return {"top": top, "names": names}
    except Exception:
        return {}


def format_processes(sample: dict) -> str:
    top = sample.get("top") if isinstance(sample, dict) else None
    if not isinstance(top, list) or not top:
        return ""
    parts = [
        f"{item.get('name')} {item.get('mb')}MB（PID {item.get('pid')}）"
        for item in top
        if isinstance(item, dict)
    ]
    return "，".join(parts)


def memory_is_tight(sample: dict) -> bool:
    load, avail = sample.get("load"), sample.get("avail_mb")
    return (isinstance(load, int) and load >= HIGH_LOAD) or (isinstance(avail, int) and avail < LOW_AVAIL_MB)


def query_memory_events(since: float) -> list[str]:
    """被结束前后，系统有没有记下内存耗尽。查不到就返回空，不耽误启动。"""
    if sys.platform != "win32":
        return []
    start = datetime.fromtimestamp(max(0.0, since - 120)).strftime("%Y-%m-%dT%H:%M:%S")
    script = (
        f"$start = [datetime]::Parse('{start}'); "
        "$logs = @('System', 'Microsoft-Windows-Resource-Exhaustion-Detector/Operational'); "
        "$lines = foreach ($log in $logs) { "
        "  Get-WinEvent -FilterHashtable @{LogName=$log; StartTime=$start} -MaxEvents 5 -ErrorAction SilentlyContinue | "
        "  Where-Object { $_.Id -in 2004,1001 -or $_.ProviderName -match 'Resource-Exhaustion' } | "
        "  ForEach-Object { '{0:HH:mm:ss} {1}' -f $_.TimeCreated, (($_.Message -replace '\\s+',' ').Substring(0, [Math]::Min(160, $_.Message.Length))) } "
        "}; $lines | Select-Object -First 3"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15, creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


class Lifecycle:
    """记录 sundocs 的启动、退出和被打断的原因：lifecycle.log（可读的时间线）和 heartbeat.json（最后一次存活的证据）。"""

    def __init__(self, log_dir: Path):
        self.log_file = Path(log_dir) / "lifecycle.log"
        self.heartbeat_file = Path(log_dir) / "heartbeat.json"
        self._lock = threading.Lock()
        self._last_memory_warn = 0.0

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
        memory: dict | None = None,
        processes: dict | None = None,
    ) -> None:
        payload = {"pid": pid or os.getpid(), "time": time.time(), "state": state, "reason": reason}
        if memory:
            payload["memory"] = memory
            self.note_memory(memory)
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
        text = (
            f"上一次运行（PID {pid}）最后一次心跳在 {seen}（{age / 60:.1f} 分钟前），之后没有任何退出记录："
            "进程是被外部强制结束的（任务管理器、taskkill、或所属的父进程/作业被关闭时连带结束），自己没有机会写日志"
        )
        memory = beat.get("memory")
        if isinstance(memory, dict) and memory:
            text += "。最后一次心跳时" + format_memory(memory)
            if memory_is_tight(memory):
                text += "。当时内存已经很紧，有可能是内存不足被系统结束"
        return text

    def previous_processes_note(self) -> str | None:
        """上一次是被强制结束时，把最后一次心跳里的进程快照写出来。正常退出没有这份快照。"""
        beat = self.read_heartbeat()
        if beat is None or beat.get("state") == "exited":
            return None
        sample = beat.get("processes")
        if not isinstance(sample, dict):
            return None
        top = format_processes(sample)
        names = sample.get("names")
        lines = []
        if top:
            lines.append("结束前占用内存较高的进程：" + top)
        if isinstance(names, list) and names:
            lines.append("结束前正在运行的进程：" + "，".join(str(name) for name in names))
        return "\n".join(lines) if lines else None

    def note_memory(self, sample: dict) -> None:
        if not memory_is_tight(sample):
            return
        now = time.time()
        if now - self._last_memory_warn < MEMORY_WARN_INTERVAL:
            return
        self._last_memory_warn = now
        self.event("内存紧张：" + format_memory(sample))

    def explain_external_kill(self) -> str | None:
        """上一次是被强制结束时，补一句系统日志里有没有内存耗尽记录。"""
        beat = self.read_heartbeat()
        if beat is None or beat.get("state") == "exited":
            return None
        events = query_memory_events(float(beat.get("time", 0)))
        if not events:
            return "被结束前后的系统日志里没有内存耗尽记录（System 2004 / Resource-Exhaustion）"
        return "被结束前后的系统日志：" + " | ".join(events)

    def start_heartbeat(self, stop: threading.Event, interval: float = HEARTBEAT_SECONDS) -> threading.Thread:
        self.write_heartbeat("running", memory=sample_memory(), processes=sample_processes())

        def beat() -> None:
            while not stop.wait(interval):
                self.write_heartbeat("running", memory=sample_memory(), processes=sample_processes())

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


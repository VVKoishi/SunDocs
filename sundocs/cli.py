from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import uvicorn

from sundocs import __version__
from sundocs.caddy import render_caddyfile
from sundocs.config import ConfigError, Settings, load_settings
from sundocs.engine import Engine
from sundocs.feishu.check import self_check
from sundocs.feishu.client import FeishuClient
from sundocs.filesource import FileSource
from sundocs.index import Index
from sundocs.lifecycle import ConsoleGuard, Lifecycle, background_streams, describe_context
from sundocs.llm import LLMClient
from sundocs.mcp_server import build_mcp
from sundocs.processes import build_specs, caddy_exe, mint_cmd, node_dir
from sundocs.scheduler import Scheduler
from sundocs.share import LinkStore
from sundocs.state import StateStore
from sundocs.supervisor import Supervisor, kill_tree
from sundocs.web import create_app

log = logging.getLogger("sundocs.cli")


@dataclass
class Runtime:
    source: FileSource
    store: StateStore
    index: Index
    chat: LLMClient | None
    feishu: FeishuClient | None
    engine: Engine
    scheduler: Scheduler
    mcp: object
    links: LinkStore


def build_runtime(settings: Settings) -> Runtime:
    source = FileSource(settings.repo_path)
    store = StateStore(settings.state_file)
    embedder = (
        LLMClient(settings.embedding_api_base, settings.embedding_api_key, embedding_blocks=settings.embedding_blocks)
        if settings.embedding_configured
        else None
    )
    reranker = LLMClient(settings.rerank_api_base, settings.rerank_api_key) if settings.rerank_configured else None
    chat = LLMClient(settings.llm_api_base, settings.llm_api_key) if settings.chat_configured else None
    index = Index(settings.index_file, embedder, settings.embedding_model, reranker, settings.rerank_model)
    feishu = (
        FeishuClient(settings.feishu_base_url, settings.feishu_app_id, settings.feishu_app_secret)
        if settings.feishu_enabled
        else None
    )
    engine = Engine(settings, source, store, index, feishu)
    scheduler = Scheduler(engine, settings.poll_interval)
    links = LinkStore(settings.data_dir / "links.sqlite")
    return Runtime(
        source, store, index, chat, feishu, engine, scheduler,
        build_mcp(settings.snapshot_dir, store, index), links,
    )


def _pid_file(settings: Settings) -> Path:
    return settings.data_dir / "sundocs.pid"


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259


def _process_created(pid: int) -> int | None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(ctypes.c_ulonglong)] * 4)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != STILL_ACTIVE:
            return None
        created, exited, kernel, user = (ctypes.c_ulonglong() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None
        return created.value
    finally:
        kernel32.CloseHandle(handle)


def _read_pid_record(pid_file: Path) -> dict | None:
    try:
        record = json.loads(pid_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _is_our_process(record: dict | None) -> bool:
    if not isinstance(record, dict):
        return False
    pid, created = record.get("pid"), record.get("created")
    if not isinstance(pid, int) or isinstance(pid, bool) or not isinstance(created, int):
        return False
    return _process_created(pid) == created


def _release_pid_file(pid_file: Path) -> None:
    record = _read_pid_record(pid_file)
    if record is not None and record.get("pid") == os.getpid():
        pid_file.unlink(missing_ok=True)


def start(settings: Settings, background: bool = False) -> int:
    pid_file = _pid_file(settings)
    record = _read_pid_record(pid_file) if pid_file.exists() else None
    if _is_our_process(record):
        print(f"sundocs 已在运行（PID {record['pid']}）")
        return 1
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    if background:
        sys.stdout, sys.stderr = background_streams(settings.log_dir)
    lifecycle = Lifecycle(settings.log_dir)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(settings.log_dir / "sundocs.log", encoding="utf-8")],
    )
    lifecycle.event(f"启动（{'后台' if background else '前台'}）：{describe_context()}")
    lifecycle.event(f"上一次运行：{lifecycle.describe_previous_run()}")
    process_note = lifecycle.previous_processes_note()
    if process_note:
        for line in process_note.splitlines():
            lifecycle.event(line)
    runtime = build_runtime(settings)
    if not runtime.engine.prepare_for_serve():
        print(f"错误：文档目录不存在：{settings.repo_path}")
        lifecycle.record_exit("文档目录不存在")
        return 1
    (settings.data_dir / "Caddyfile").write_text(render_caddyfile(settings), encoding="utf-8")
    pid_file.write_text(
        json.dumps({"pid": os.getpid(), "created": _process_created(os.getpid())}), encoding="utf-8"
    )

    _kill_orphans(settings)  # 上一次被强制结束时留下的 Caddy / mint 会占着端口，先清掉
    supervisor = Supervisor(build_specs(settings), settings.log_dir)
    stop = threading.Event()
    try:
        supervisor.start_all()
    except OSError as exc:
        supervisor.stop_all()
        _release_pid_file(pid_file)
        print(f"错误：无法启动 Caddy 或 mint 子进程（{exc}），请先运行 sundocs check 检查 bin 目录")
        lifecycle.record_exit(f"无法启动子进程：{exc}")
        return 1
    runtime.engine.on_structure_change = lambda: supervisor.restart("mint")
    supervisor_thread = threading.Thread(target=supervisor.run_forever, args=(stop,), daemon=True)
    supervisor_thread.start()
    threading.Thread(target=runtime.scheduler.run_forever, args=(stop,), daemon=True).start()

    site = f"http://{settings.lan_host}:{settings.site_port}"
    print(f"文档站（本机）：http://localhost:{settings.site_port}")
    print(f"文档站（局域网）：{site}")
    print(f"问答：{site}/sun/chat")
    print(f"MCP：{site}/mcp")
    app = create_app(
        settings, runtime.store, runtime.index, runtime.scheduler, runtime.mcp, runtime.chat, supervisor, runtime.links
    )
    guard = ConsoleGuard(lifecycle, background)
    guard.install()
    lifecycle.start_heartbeat(stop)
    reason = "服务正常返回（收到停止请求）"
    try:
        uvicorn.run(app, host="127.0.0.1", port=settings.internal_port, log_level="info")
        if guard.last_event:
            reason = f"服务返回，最近收到的控制台事件：{guard.last_event}"
    except BaseException as exc:
        reason = f"异常退出：{type(exc).__name__}: {exc}"
        raise
    finally:
        stop.set()
        supervisor_thread.join(timeout=5)
        supervisor.stop_all()
        _release_pid_file(pid_file)
        lifecycle.record_exit(reason)
    return 0


def stop(settings: Settings) -> int:
    pid_file = _pid_file(settings)
    if not pid_file.exists():
        print("sundocs 没有在运行")
        return 0
    record = _read_pid_record(pid_file)
    if not _is_our_process(record):
        pid_file.unlink(missing_ok=True)
        print("sundocs 没有在运行（已清理过期的 pid 文件）")
        return 0
    kill_tree(record["pid"])
    pid_file.unlink(missing_ok=True)
    print("已停止 sundocs 及其子进程")
    return 0


def restart(settings: Settings) -> int:
    """停掉正在运行的实例，再用后台方式拉起。命令会返回，不占用当前终端。"""
    stop(settings)
    _kill_orphans(settings)
    if _spawn_background(settings):
        print("已在后台重新启动 sundocs")
        return 0
    print("重新启动失败：无法创建 sundocs 进程")
    return 1


TASK_NAME = "SunDocsWatchdog"
FROZEN_AFTER_SECONDS = 120
# sundocs sync 等同步接口返回的上限（接口本身等 120 秒，这里留点余量）。
SYNC_TIMEOUT = 150.0
CREATE_NO_WINDOW = 0x08000000


def _is_healthy(settings: Settings) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{settings.internal_port}/sun/health", timeout=3) as response:
            return response.status == 200
    except OSError:
        return False


def _powershell(script: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, **(env or {})}, creationflags=CREATE_NO_WINDOW, timeout=60,
    )


# 服务进程的可执行文件副本名。pythonw.exe 这个名字容易被安全软件或“清理内存”工具当成脚本宿主结束，
# 换成项目自己的名字，任务管理器里也一眼看得出是什么。副本放在 venv 的 Scripts 下（pythonw 就在那儿，
# 同目录能正确继承虚拟环境），不能放 bin/，否则会被 _kill_orphans 当成孤儿进程清掉。
SERVICE_EXE_NAME = "sundocs-service.exe"


def service_exe() -> Path:
    """服务用的可执行文件：优先 venv 里的改名副本，没有就退回 pythonw。"""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    alias = pythonw.with_name(SERVICE_EXE_NAME)
    if alias.exists():
        return alias
    return pythonw if pythonw.exists() else Path(sys.executable)


def ensure_service_exe() -> Path:
    """确保改名副本存在。复制失败时退回原来的解释器，不阻断启动。

    不能复制 venv 里的 pythonw.exe：那只是个 263KB 的启动器，运行时会把自己换成真正的
    pythonw.exe，进程名又变回去。真正能保持名字的是 base 解释器的 pythonw.exe（约 100KB），
    放在 venv 的 Scripts 下时靠上一级的 pyvenv.cfg 仍能识别出虚拟环境。
    """
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    alias = pythonw.with_name(SERVICE_EXE_NAME)
    if alias.exists():
        return alias
    for source in (Path(sys.base_prefix) / "pythonw.exe", pythonw):
        if not source.exists():
            continue
        try:
            shutil.copyfile(source, alias)
        except OSError:
            continue
        return alias
    log.warning("复制 %s 失败，服务仍以 pythonw 运行", alias, exc_info=True)
    return pythonw if pythonw.exists() else Path(sys.executable)


def _spawn_background(settings: Settings) -> bool:
    """通过 WMI 创建进程：新进程不属于计划任务（或任何调用者）的进程树和作业，调用者结束时不会被连带结束。"""
    # 改名副本没有控制台，加上 ShowWindow=0：整个后台进程树不会出现任何窗口
    interpreter = ensure_service_exe()
    command = f'"{interpreter}" -m sundocs.cli --project-dir "{settings.project_dir}" start --background'
    result = _powershell(
        "$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
        "(Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
        "-Arguments @{CommandLine=$env:SUNDOCS_CMD; CurrentDirectory=$env:SUNDOCS_DIR; ProcessStartupInformation=$si}).ReturnValue",
        {"SUNDOCS_CMD": command, "SUNDOCS_DIR": str(settings.project_dir)},
    )
    return result.returncode == 0 and result.stdout.strip() == "0"


def _kill_orphans(settings: Settings) -> None:
    """sundocs 被强制结束后，它拉起的 Caddy / mint 会变成孤儿并占着端口：按可执行文件路径清掉。"""
    if not (settings.project_dir / "bin").is_dir():
        return
    _powershell(
        "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like ($env:SUNDOCS_BIN + '\\*') } "
        "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }",
        {"SUNDOCS_BIN": str(settings.project_dir / "bin")},
    )


def ensure(
    settings: Settings,
    is_healthy=_is_healthy,
    spawn=_spawn_background,
    kill_orphans=_kill_orphans,
    killer=kill_tree,
) -> int:
    """没有在运行（或卡死）就拉起来，并把上一次是怎么结束的记进 lifecycle.log。供计划任务定期调用。"""
    lifecycle = Lifecycle(settings.log_dir)
    pid_file = _pid_file(settings)
    record = _read_pid_record(pid_file) if pid_file.exists() else None
    if _is_our_process(record):
        if is_healthy(settings):
            return 0
        beat = lifecycle.read_heartbeat()
        if beat is not None and time.time() - float(beat.get("time", 0)) < FROZEN_AFTER_SECONDS:
            return 0  # 刚启动或暂时忙，别打扰
        lifecycle.event(f"检查发现 sundocs（PID {record['pid']}）还在但没有响应、心跳也停了，强制结束后重新启动")
        killer(record["pid"])
        pid_file.unlink(missing_ok=True)
    else:
        lifecycle.event(f"检查发现 sundocs 没有在运行。{lifecycle.describe_previous_run()}")
        pid_file.unlink(missing_ok=True)
    kill_orphans(settings)
    if spawn(settings):
        lifecycle.event("已重新启动 sundocs（后台运行）")
        return 0
    lifecycle.event("启动失败：无法创建 sundocs 进程")
    return 1


def task_xml(interpreter: Path, project_dir: Path) -> str:
    """计划任务只跑 ensure，不自己当服务进程。

    服务若直接作为任务进程，就活在任务的作业里。任务实例一旦结束（离开空闲、任务被更新），
    作业会把进程硬结束，来不及写退出日志，看起来像被外部杀掉。ensure 用 WMI 另起进程，
    新进程不属于这次任务的作业，任务自己几秒后退出也不影响服务。
    """
    arguments = f'-m sundocs.cli --project-dir "{project_dir}" ensure'
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>SunDocs 文档站：每 5 分钟和登录时检查，没在运行就启动（已在运行时忽略）</Description></RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled></LogonTrigger>
    <TimeTrigger>
      <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>false</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <ExecutionTimeLimit>PT2M</ExecutionTimeLimit>
    <Priority>7</Priority>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(interpreter))}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(str(project_dir))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def install_task(settings: Settings, runner=subprocess.run) -> int:
    interpreter = ensure_service_exe()
    definition = settings.data_dir / "SunDocsTask.xml"
    definition.parent.mkdir(parents=True, exist_ok=True)
    definition.write_bytes(task_xml(interpreter, settings.project_dir).encode("utf-16"))
    create = runner(
        ["schtasks", "/Create", "/TN", TASK_NAME, "/XML", str(definition), "/F"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if create.returncode != 0:
        print(f"创建计划任务失败：{(create.stderr or create.stdout).strip()}")
        return 1
    runner(["schtasks", "/Run", "/TN", TASK_NAME], capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(f"已创建计划任务 {TASK_NAME}：每 5 分钟和登录时检查，没在运行就另起一个不受任务作业约束的进程；原因记录在 {settings.log_dir / 'lifecycle.log'}")
    return 0


def uninstall_task(settings: Settings, runner=subprocess.run) -> int:
    result = runner(
        ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        print(f"删除计划任务失败：{(result.stderr or result.stdout).strip()}")
        return 1
    print(f"已删除计划任务 {TASK_NAME}")
    return 0


def _sync_request(settings: Settings) -> tuple[dict | None, str | None]:
    """调用本机同步接口。返回 (结果, 错误说明)。"""
    url = f"http://127.0.0.1:{settings.internal_port}/sun/sync"
    request = urllib.request.Request(url, data=b"", method="POST")
    with urllib.request.urlopen(request, timeout=SYNC_TIMEOUT) as response:
        payload = response.read()
    try:
        return json.loads(payload or b"{}"), None
    except ValueError:
        return None, f"同步接口返回的内容无法解析：{payload[:200]!r}"


def _wait_until_up(settings: Settings, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if _is_healthy(settings):
            return True
        time.sleep(0.5)
    return False


def describe_sync(result: dict) -> list[str]:
    """把一次同步的结果整理成给人看的几行。"""
    lines: list[str] = []
    index = result.get("index") or {}
    indexed = index.get("indexed") or []
    removed = index.get("removed") or []
    failed = index.get("failed") or {}

    if indexed:
        lines.append(f"更新了 {len(indexed)} 篇：")
        lines += [f"  + {path}" for path in indexed]
    if removed:
        lines.append(f"删除了 {len(removed)} 篇：")
        lines += [f"  - {path}" for path in removed]
    if not indexed and not removed:
        lines.append("文档没有变化")

    if failed:
        lines.append(f"{len(failed)} 篇没能建索引：")
        lines += [f"  ! {path}：{reason}" for path, reason in failed.items()]

    feishu = result.get("feishu") or {}
    if feishu:
        created = feishu.get("created") or []
        updated = feishu.get("updated") or []
        archived = feishu.get("archived") or []
        feishu_failed = feishu.get("failed") or {}
        if created or updated or archived:
            lines.append(
                f"飞书：新建 {len(created)}、更新 {len(updated)}、归档 {len(archived)}"
            )
        if feishu_failed:
            lines.append(f"飞书：{len(feishu_failed)} 篇失败")

    if result.get("error"):
        lines.append(f"同步失败：{result['error']}")
    revision = result.get("revision") or ""
    if revision:
        lines.append(f"版本：{revision[:10]}")
    return lines


def sync(settings: Settings) -> int:
    try:
        result, error = _sync_request(settings)
    except OSError as exc:
        # 服务没在跑（最常见：被系统或任务管理器结束）。先拉起再同步，省得手动多跑一步。
        print(f"服务当前没有响应（{exc.strerror or exc}），正在启动…")
        if not _start_background_and_wait(settings):
            print("启动失败，请手动运行 sundocs start 后重试，或运行 sundocs check 检查环境。")
            return 1
        print("已启动，接着同步文档…")
        try:
            result, error = _sync_request(settings)
        except OSError as retry_exc:
            print(f"触发更新失败：{retry_exc}")
            return 1
    if error is not None:
        print(error)
        return 1
    if result is None:
        print("触发更新失败：没有拿到同步结果")
        return 1
    if result.get("pending"):
        print("同步仍在进行（文档较多），稍后用 sundocs status 查看结果")
        return 0

    for line in describe_sync(result):
        print(line)
    return 0 if result.get("ok") else 1


def _start_background_and_wait(settings: Settings, seconds: float = 60.0) -> bool:
    if not _spawn_background(settings):
        return False
    return _wait_until_up(settings, seconds)


def check(settings: Settings) -> int:
    problems: list[str] = []
    if not settings.repo_path.is_dir():
        problems.append(f"文档目录不存在：{settings.repo_path}")
    if not caddy_exe(settings).exists():
        problems.append(f"缺少 {caddy_exe(settings)}，请按 README 下载 caddy.exe")
    if not (node_dir(settings) / "node.exe").exists():
        problems.append(f"缺少 {node_dir(settings) / 'node.exe'}，请按 README 放置 Node 22 便携版")
    if not mint_cmd(settings).exists():
        problems.append(f"缺少 {mint_cmd(settings)}，请按 README 安装 mint")
    if not settings.chat_configured:
        print("提示：未完整配置 LLM_API_BASE / LLM_API_KEY / LLM_MODEL，问答不可用")
    if not settings.embedding_configured:
        print("提示：未配置 EMBEDDING_MODEL，检索只用关键词")
    if settings.rerank_enabled and not settings.rerank_configured:
        print("提示：RERANK_ENABLED=true 但缺少 RERANK_MODEL 或接口地址，重排不生效")
    if settings.feishu_enabled:
        result = self_check(
            FeishuClient(settings.feishu_base_url, settings.feishu_app_id, settings.feishu_app_secret),
            settings.feishu_root_node_token,
        )
        if result.ok:
            print("飞书自检通过")
        else:
            problems.append(f"飞书自检失败（{result.stage}）：{result.reason}")
    for problem in problems:
        print(f"错误：{problem}")
    if not problems:
        print("检查通过")
    return 1 if problems else 0


def discover_project_dir(explicit: str | None = None) -> Path | None:
    """找 sundocs.env 所在的目录：显式指定 > 当前目录及上层 > 之前用 `sundocs use` 记住的目录。"""
    if explicit:
        return Path(explicit).expanduser().resolve()
    for candidate in (Path.cwd(), *Path.cwd().parents):
        if (candidate / "sundocs.env").is_file():
            return candidate
    remembered = read_remembered_project()
    if remembered is not None:
        return remembered
    return None


def remember_file() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home()) / ".sundocs" / "project"


def read_remembered_project() -> Path | None:
    try:
        text = remember_file().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text:
        return None
    path = Path(text)
    return path if (path / "sundocs.env").is_file() else None


def use(project_dir: Path | None) -> int:
    """记住项目目录，之后在任意目录都能直接跑 sundocs。"""
    if project_dir is None or not (project_dir / "sundocs.env").is_file():
        print("用法：sundocs use <项目目录>（目录里要有 sundocs.env）")
        return 2
    target = remember_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(project_dir), encoding="utf-8")
    except OSError as exc:
        print(f"写入 {target} 失败：{exc}")
        return 1
    print(f"已记住项目目录：{project_dir}")
    print("之后可以在任意目录直接运行 sundocs start / sundocs sync 等命令。")
    return 0


def status(settings: Settings) -> int:
    url = f"http://127.0.0.1:{settings.internal_port}/sun/health"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
    except OSError:
        print("sundocs 没有在运行（或健康检查接口不可用）")
        print(f"项目目录：{settings.project_dir}")
        return 1
    except ValueError as exc:
        print(f"健康检查返回的内容无法解析：{exc}")
        return 1
    index = data.get("index") or {}
    last = data.get("last_run") or {}
    print(f"项目目录：{settings.project_dir}")
    print(f"文档目录：{data.get('document_dir')}")
    print(f"站点地址：http://{settings.lan_host}:{settings.site_port}/")
    print(f"索引：{index.get('documents', 0)} 篇文档 / {index.get('chunks', 0)} 个片段（{index.get('index_mode') or data.get('index_mode')}）")
    if last:
        print(f"最近一次同步：{'成功' if last.get('ok') else '失败'}{'，' + str(last.get('error')) if last.get('error') else ''}")
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="sundocs",
        description="把文档目录发布成局域网文档站，并带上检索与问答。",
        epilog="在项目目录（含 sundocs.env）里直接运行；在其他目录先用 sundocs use <项目目录> 记住它。",
    )
    parser.add_argument("--project-dir", help="项目目录，默认当前目录及上层里含 sundocs.env 的目录")
    parser.add_argument("--version", action="store_true", help="显示版本")
    sub = parser.add_subparsers(dest="command")
    start_parser = sub.add_parser("start", help="前台启动，Ctrl+C 停止")
    start_parser.add_argument(
        "--background", action="store_true", help="后台运行：忽略 Ctrl+C / Ctrl+Break，输出写到 data\\logs\\console.*"
    )
    sub.add_parser("stop", help="停止正在运行的实例")
    sub.add_parser("restart", help="停掉再在后台重新启动")
    sub.add_parser("sync", help="立刻让正在运行的服务重新读取文档目录")
    sub.add_parser("status", help="显示运行状态、站点地址和索引概况")
    sub.add_parser("check", help="检查配置、文档目录和依赖是否齐全")
    sub.add_parser("ensure", help="没在运行就拉起来（供计划任务调用）")
    sub.add_parser("install-task", help="创建计划任务，定时检查并自动恢复")
    sub.add_parser("uninstall-task", help="删除计划任务")
    use_parser = sub.add_parser("use", help="记住项目目录，之后在任意目录都能直接运行")
    use_parser.add_argument("directory", nargs="?", help="含 sundocs.env 的项目目录")
    sub.add_parser("version", help="显示版本")
    args = parser.parse_args(argv)
    if args.version and not args.command:
        args.command = "version"
    if not args.command:
        parser.print_help()
        raise SystemExit(2)
    if args.command == "use" and not args.project_dir:
        args.project_dir = args.directory
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.command == "version":
        print(f"sundocs {__version__}")
        return 0
    project_dir = discover_project_dir(args.project_dir)
    if args.command == "use":
        return use(project_dir)
    if project_dir is None:
        print("找不到 SunDocs 项目目录：当前目录及上层都没有 sundocs.env。")
        print("请在项目目录里运行，或用 sundocs use <项目目录> 记住它，也可以加 --project-dir <项目目录>。")
        return 2
    try:
        settings = load_settings(project_dir)
    except ConfigError as exc:
        print(f"配置错误：{exc}")
        return 2
    if args.command == "start":
        return start(settings, background=args.background)
    commands = {
        "stop": stop,
        "restart": restart,
        "sync": sync,
        "status": status,
        "check": check,
        "ensure": ensure,
        "install-task": install_task,
        "uninstall-task": uninstall_task,
    }
    return commands[args.command](settings)


if __name__ == "__main__":
    sys.exit(main())

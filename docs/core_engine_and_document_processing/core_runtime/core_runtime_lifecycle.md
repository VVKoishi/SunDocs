# core_runtime_lifecycle 模块

`core_runtime_lifecycle` 是 SunDocs 运行时的"存证与守卫"层，对应源码文件 `sundocs/lifecycle.py`。它不参与文档同步、索引构建或站点渲染，只回答一个运维上极其关键的问题：**这个服务是什么时候启动的、什么时候消失的、消失的原因是自己退出还是被外部强制结束**。

为此该模块提供三类能力：

- **时间线记录**：把启动上下文、上一次运行的结束方式、控制台事件、退出原因顺序写入 `lifecycle.log`（人类可读）。
- **心跳存证**：周期性把 `pid`、时间戳、状态写入 `heartbeat.json`（机器可读）。正常退出会改写为 `exited` 状态；若进程被强制结束，心跳会停留在最后一次 `running`，从而让下一次启动能够推断出"被外部杀掉"。
- **控制台守卫**：后台运行时安装 Windows 控制台控制处理器，忽略 `Ctrl+C` / `Ctrl+Break`，并把每个控制台事件记入日志，避免服务被误发的 `^C` 静默终止。

此外，模块还提供几个围绕同一目标的小工具：进程名快照（`sample_processes` / `format_processes` / `PROCESSENTRY32W`）、启动环境探测（`describe_context`）以及后台运行时标准流重定向（`background_streams`）。

## 组件总览

| 组件 | 类型 | 职责 |
| --- | --- | --- |
| `Lifecycle` | 类 | 生命周期日志与心跳文件的读写、上一次运行结束方式的推断、心跳线程的启停 |
| `ConsoleGuard` | 类 | 在 Windows 上注册 `SetConsoleCtrlHandler`，记录控制台事件并按前台/后台策略决定是否忽略 |
| `PROCESSENTRY32W` | `ctypes.Structure` | Toolhelp32 进程快照的条目结构，用于枚举当前运行的进程名 |
| `sample_processes` | 函数 | 采集当前进程名集合，随心跳一起落盘，供事后分析"是谁结束了服务" |
| `format_processes` | 函数 | 把进程快照格式化为一行中文描述（供日志/报告使用） |
| `describe_context` | 函数 | 生成启动时环境描述：PID、父进程 PID、解释器名、是否在作业对象中、共用控制台的进程数 |
| `background_streams` | 函数 | 后台模式下把 `stdout`/`stderr` 重定向到按行缓冲的日志文件 |
| `HEARTBEAT_SECONDS` / `CTRL_EVENT_NAMES` / `IGNORED_IN_BACKGROUND` | 常量 | 心跳间隔（30 秒）、控制台事件编号到名称的映射、后台模式下被忽略的事件集合 |

## 架构与集成位置

本模块被 CLI 启动流程（`Runtime` 所在的 `sundocs/cli.py`）直接装配：`start()` 创建 `Lifecycle`、安装 `ConsoleGuard`、启动心跳线程，并在 `finally` 中调用 `record_exit`。计划任务调用的 `ensure()` 也只依赖本模块来判定"上次是否被强制结束"。

```mermaid
flowchart TD
    subgraph CLI["sundocs.cli 启动流程"]
        START["start(settings, background)"]
        ENSURE["ensure(settings)"]
        STOP["stop / restart"]
    end

    subgraph LC["core_runtime_lifecycle"]
        LIFE["Lifecycle"]
        GUARD["ConsoleGuard"]
        SAMPLE["sample_processes / PROCESSENTRY32W"]
        CTX["describe_context"]
        STREAMS["background_streams"]
    end

    subgraph FS["logs 目录产物"]
        LOG["lifecycle.log"]
        BEAT["heartbeat.json"]
        OUT["console.out"]
        ERR["console.err"]
    end

    subgraph OTHER["运行时其它子系统"]
        ENG["Engine / Scheduler"]
        SUP["Supervisor / 子进程"]
        CFG["Settings.log_dir"]
    end

    CFG --> LIFE
    START --> STREAMS
    START --> LIFE
    START --> GUARD
    START --> CTX
    LIFE --> SAMPLE
    LIFE --> LOG
    LIFE --> BEAT
    STREAMS --> OUT
    STREAMS --> ERR
    ENSURE --> LIFE
    STOP --> LIFE
    GUARD --> LOG
    ENG --> SUP
    START --> ENG
    START --> SUP
```

要点：

- `Lifecycle` 的目录来自 `Settings.log_dir`（`data/logs`），具体路径计算见 [core_runtime_configuration.md](core_runtime_configuration.md)。
- 本模块与子进程的拉起/回收**没有直接代码依赖**：`Supervisor` 负责 Caddy / mint 的存活（见 [core_runtime_process_supervision.md](core_runtime_process_supervision.md)），本模块只记录"父进程 sundocs 自己"的存亡证据。
- 心跳时间戳同时被 `ensure()` 用作"卡死判定"的输入，形成与外部守护的弱耦合契约（见下文的"与外部守护的契约"）。

## 文件产物与数据模型

| 文件 | 写入者 | 内容与格式 |
| --- | --- | --- |
| `lifecycle.log` | `Lifecycle.event` / `Lifecycle.record_exit` | 追加写，每行 `YYYY-MM-DD HH:MM:SS <消息>`，UTF-8 |
| `heartbeat.json` | `Lifecycle.write_heartbeat` | JSON 对象：`pid`、`time`（`time.time()` 浮点）、`state`（`running` / `exited`）、`reason`、可选 `processes`（`sample_processes` 的返回值） |
| `console.out` | `background_streams` | 后台模式下的标准输出，追加写、行缓冲 |
| `console.err` | `background_streams` | 后台模式下的标准错误，追加写、行缓冲 |

心跳写入采用"临时文件 + `os.replace`"的原子替换策略（临时文件为 `heartbeat.tmp`），因此读端不会看到半截 JSON；读取端在文件缺失或 JSON 解析失败时统一返回 `None`。

```mermaid
stateDiagram-v2
    [*] --> Running: start_heartbeat 首次写入 state=running
    Running --> Running: 每 30 秒覆写心跳（含进程快照）
    Running --> Exited: record_exit → state=exited，带 reason
    Running --> Vanished: 进程被强制结束，心跳停留在 running
    Exited --> [*]
    Vanished --> [*]
```

`Vanished` 状态并不是磁盘上的真实取值，而是 `describe_previous_run` 对"`state` 不是 `exited` 且心跳时间已过时"这一情形的语义化解释——这正是判定"外部强制结束"的依据。

## 核心时序：一次完整的启动—运行—退出

```mermaid
sequenceDiagram
    participant CLI as cli.start
    participant LC as Lifecycle
    participant CG as ConsoleGuard
    participant HB as 心跳线程
    participant FS as logs 目录
    participant UV as uvicorn

    CLI->>LC: event("启动（后台/前台）：" + describe_context())
    LC->>FS: 追加 lifecycle.log
    CLI->>LC: describe_previous_run() / previous_processes_note()
    LC->>FS: 读取 heartbeat.json
    CLI->>LC: start_heartbeat(stop)
    LC->>FS: 写 heartbeat.json（state=running, 进程快照）
    HB->>FS: 每 30 秒覆写心跳
    CLI->>CG: install()
    CG-->>CG: SetConsoleCtrlHandler 注册回调
    CLI->>UV: uvicorn.run(app, 127.0.0.1, internal_port)
    Note over CG,FS: 收到控制台事件时 handle() 记录到 lifecycle.log<br/>后台模式下 Ctrl+C / Ctrl+Break 返回"已忽略"
    UV-->>CLI: 服务返回或抛异常
    CLI->>LC: record_exit(reason)
    LC->>FS: 写 heartbeat.json（state=exited, reason）
    LC->>FS: 追加 lifecycle.log 退出行
```

退出原因 `reason` 的取值路径：

1. 正常返回：`服务正常返回（收到停止请求）`；若守卫记录过控制台事件，则升级为 `服务返回，最近收到的控制台事件：<事件名>`。
2. 异常：`异常退出：<异常类名>: <异常信息>`（随后异常继续向上抛出）。
3. 启动早期失败：`文档目录不存在`、`无法启动子进程：<错误>`（由 `cli.start` 提供文案）。

## Lifecycle 类详解

### 构造与线程安全

```python
Lifecycle(log_dir: Path)
```

仅保存两个路径（`log_dir / "lifecycle.log"`、`log_dir / "heartbeat.json"`）并创建一个 `threading.Lock`。所有写操作都在锁内完成，因此心跳线程（`heartbeat`）与主线程（`record_exit`）可以并发写入而不互相破坏文件内容。

### 方法职责

| 方法 | 行为 | 失败策略 |
| --- | --- | --- |
| `event(message)` | 追加一行 `时间 + 消息` 到 `lifecycle.log`，自动创建父目录 | 吞掉 `OSError`（可观测性组件不能成为故障源） |
| `write_heartbeat(state, reason="", pid=None, processes=None)` | 组装 payload 并原子写 `heartbeat.json`；`pid` 缺省为 `os.getpid()`，`processes` 为空时省略该键 | 吞掉 `OSError` |
| `read_heartbeat() -> dict \| None` | 读取并解析 JSON，非字典内容视为无效 | 返回 `None` |
| `describe_previous_run(now=None)` | 生成"上一次运行如何结束"的中文描述 | 心跳缺失时返回固定提示 |
| `previous_processes_note() -> str \| None` | 若上次疑似强制结束，输出最后一次心跳中的进程名清单 | 无快照时返回 `None` |
| `start_heartbeat(stop, interval=HEARTBEAT_SECONDS) -> Thread` | 立即写一次 `running` 心跳，然后启动守护线程，用 `stop.wait(interval)` 循环续命 | 首次写入失败不影响线程启动 |
| `record_exit(reason)` | 写 `state=exited` 心跳 + 追加退出日志行，一次调用同时闭合两条证据链 | 吞掉 `OSError` |

`describe_previous_run` 的两个分支是本模块的诊断核心：

- `state == "exited"`：输出 `上一次运行（PID <pid>）自行退出于 HH:MM:SS：<reason 或 "原因未记录">`。
- 其它（心跳仍在 `running`）：计算心跳距今的分钟数，并给出结论性判断——**进程是被外部强制结束的**（任务管理器、`taskkill`、或父进程/作业被关闭时连带结束），因此"自己没有机会写日志"。

```mermaid
flowchart TD
    A["describe_previous_run()"] --> B{"heartbeat.json 存在且可解析？"}
    B -- 否 --> C["没有找到上一次运行的记录（首次启动，或记录被删除）"]
    B -- 是 --> D{"state == exited ？"}
    D -- 是 --> E["上一次运行自行退出于 HH:MM:SS：reason"]
    D -- 否 --> F["读取 time 计算距今分钟数"]
    F --> G["判定为被外部强制结束：最后一次心跳之后没有任何退出记录"]
    G --> H{"心跳里带 processes 快照？"}
    H -- 是 --> I["previous_processes_note() 输出结束前的进程名清单"]
    H -- 否 --> J["仅输出时间推断"]
```

## ConsoleGuard 类详解

Windows 上控制台控制事件通过 `SetConsoleCtrlHandler` 注册回调；`handle(event) -> bool` 的返回值表达"是否已处理（即忽略）"：

| 事件编号 | 名称 | 后台模式下的处理 |
| --- | --- | --- |
| 0 | `CTRL_C_EVENT` | **忽略**（仅记日志） |
| 1 | `CTRL_BREAK_EVENT` | **忽略**（仅记日志） |
| 2 | `CTRL_CLOSE_EVENT` | 按默认方式处理，进程退出 |
| 5 | `CTRL_LOGOFF_EVENT` | 按默认方式处理，进程退出 |
| 6 | `CTRL_SHUTDOWN_EVENT` | 按默认方式处理，进程退出 |
| 其它 | `事件 <n>` | 按默认方式处理 |

设计意图很明确：后台常驻服务被外部注入的 `^C` 打断属于"噪声信号"，不应导致停机；而控制台关闭、注销、关机是真实的终止意图，必须放行。**前台运行**时 `background=False`，所有事件都按默认方式处理——用户在终端里按 `Ctrl+C` 期望立刻停下，行为保持不变。

`install()` 的行为：

- 非 Windows 平台直接返回 `False`，不注册任何处理器（模块在 Linux/macOS 上退化为"仅日志 + 心跳"）。
- 使用 `ctypes.WINFUNCTYPE` 创建回调并保存在 `self._callback` 上，防止回调对象被垃圾回收导致原生代码持有悬空指针。
- 返回 `SetConsoleCtrlHandler` 的布尔结果，调用方（`cli.start`）通常忽略该返回值。
- `last_event` 记录最近一次收到的事件名，`cli.start` 在 uvicorn 返回后读取它，用于解释"为什么服务结束了"。

注意事件处理函数在**独立的控制台控制线程**上执行，因此 `handle` 只做"更新 `last_event` + 写日志"这类轻量操作，不与运行时状态发生交互。

## 进程快照：PROCESSENTRY32W 与 sample_processes

`sample_processes()` 通过 Toolhelp32 快照枚举全部进程，返回 `{"names": [按大小写不敏感排序去重后的进程名]}`；非 Windows 平台或任何异常时返回 `{}`。其价值在于：当服务被"清理内存""安全软件"之类的外部工具结束时，最后一次心跳里已经留下了当时的进程名清单，事后可对照排查。

实现细节（维护时需注意）：

- `PROCESSENTRY32W` 字段与 Windows SDK 的 `PROCESSENTRY32W` 一一对应，尾部 `szExeFile` 为 260 字符的宽字符数组。
- 调用 `Process32FirstW` / `Process32NextW` 之前都重新设置 `entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)`；Windows 会校验该字段，循环中遗漏会直接导致枚举失败。
- 快照句柄用 `try/finally` 保证 `CloseHandle`；`snapshot` 为 0 或 `INVALID_HANDLE_VALUE` 时视为失败。
- 常量为字面值 `0x00000002`（`TH32CS_SNAPALL` 中"枚举进程"的标志位），避免额外依赖 `wintypes` 常量名。
- 进程名装入 `set` 去重后 `sorted(key=str.casefold)`，保证同名多进程只出现一次且输出稳定。

`format_processes(sample)` 把该结构渲染为一行中文（以中文顿号分隔）；`previous_processes_note()` 内部则直接用逗号拼接，两种呈现互不依赖。

## 环境探测与流重定向

- `describe_context()` 生成启动行内容：`PID`、`父进程 PID`、解释器文件名；Windows 上额外追加 `在作业对象中=<bool>`（`IsProcessInJob`）与 `共用控制台的进程数=<n>`（`GetConsoleProcessList`）。这些字段直接解释了"为什么进程会莫名消失"的常见成因：处于某个作业对象中，作业关闭时会连带硬结束成员进程。探测失败时追加 `环境探测失败：<异常>` 而不中断启动。
- `background_streams(log_dir)` 以行缓冲方式打开 `console.out` / `console.err` 并返回 `(out, err)`，由 `cli.start` 赋给 `sys.stdout` / `sys.stderr`。这样后台进程即使没有控制台、或父窗口已关闭，写标准流也不会抛错退出，输出仍然可事后查阅。

## 与外部守护的契约

本模块与计划任务（`SunDocsWatchdog`，每 5 分钟执行 `sundocs ensure`）之间通过 `heartbeat.json` 形成一份隐式契约：

```mermaid
flowchart LR
    A["ensure() 检查 pid 文件"] --> B{"进程存活？"}
    B -- 否 --> C["lifecycle.event(describe_previous_run())"]
    C --> D["清理孤儿进程并后台拉起"]
    B -- 是 --> E{"健康检查通过？"}
    E -- 是 --> F["直接返回，不打扰"]
    E -- 否 --> G{"心跳距今 < FROZEN_AFTER_SECONDS(120s)？"}
    G -- 是 --> H["视为刚启动或暂忙，返回"]
    G -- 否 --> I["判定卡死：kill_tree → 后台重启"]
```

因此 `HEARTBEAT_SECONDS = 30.0` 与 `FROZEN_AFTER_SECONDS = 120` 必须保持"心跳间隔显著小于冻结阈值"的关系；调整心跳间隔时需同步评估守护侧的判定窗口。`ensure` 的完整流程见 [core_runtime_process_supervision.md](core_runtime_process_supervision.md) 与 [core_runtime_configuration.md](core_runtime_configuration.md)。

## 设计与容错原则

1. **永不阻断主流程**：所有文件操作都包在 `try/except OSError` 中；日志目录不可写时模块静默降级，服务照常启动。
2. **跨平台退化**：`PROCESSENTRY32W`、`sample_processes`、`ConsoleGuard.install` 在非 Windows 上分别返回空字典与 `False`；`Lifecycle` 与 `describe_context` 的主体逻辑与平台无关。
3. **证据优先于猜测**：`lifecycle.log` 记录"用户可读的时间线"，`heartbeat.json` 记录"可被程序判定的状态"，二者互补；强制结束时前者可能缺行，后者提供时间推断。
4. **原子可见性**：心跳写入采用临时文件替换，避免读到部分内容而误判。
5. **职责边界清晰**：本模块不负责拉起/终止任何子进程（那属于 `Supervisor`），也不负责文档同步（见 [core_runtime_sync_engine.md](core_runtime_sync_engine.md)），只做记录与信号处理。

## 相关页面

- 上层运行时总览：[core_runtime.md](../core_runtime.md)
- 配置与目录布局（`Settings.log_dir` / `data_dir`）：[core_runtime_configuration.md](core_runtime_configuration.md)
- 子进程与守护（`Supervisor`、`build_specs`、`kill_tree`）：[core_runtime_process_supervision.md](core_runtime_process_supervision.md)
- 同步引擎与调度（`Engine`、`Scheduler`）：[core_runtime_sync_engine.md](core_runtime_sync_engine.md)
- 文档处理总览：[../docs_processing.md](../docs_processing.md)
- 站点发布与 Web 服务：[../../external_interfaces_and_integrations/web_publishing.md](../../external_interfaces_and_integrations/web_publishing.md)

# 核心运行时（core_runtime）

`core_runtime` 是 SunDocs 的“进程骨架”层：它把一个文档目录变成一台持续在线的局域网文档站，负责装载配置、装配各个运行时对象、按计划或按需触发文档同步、拉起并监管外部子进程（Caddy、mint），并把自身进程的启停与被打断的原因记录下来，便于事后排查。

这一层本身不解析 Markdown、不建索引、不调用大模型，它只做**编排**：

- 从 `sundocs.env` 与环境变量得到一份不可变的配置（`Settings`）；
- 依据配置构造唯一的运行时对象图（`Runtime`：文件源、状态库、索引、LLM 客户端、飞书客户端、同步引擎、调度器、MCP 端点、短链库）；
- 把同步引擎（`Engine`）与调度器（`Scheduler`）串成“检测变更 → 发布 → 建索引 → 同步飞书”的流水线；
- 用 `Supervisor` 托管 Caddy 与 mint 两个外部进程，并在页面结构变化时重启 mint；
- 用 `Lifecycle` / `ConsoleGuard` 以及 pid 文件、`ensure`、计划任务保证“服务在跑”，并解释“上次为什么没了”。

被编排的具体能力分别由同级模块提供，请配合阅读：

- 文档读取、发布目录整理、索引、导航与品牌：[docs_processing](docs_processing.md)
- HTTP 接口、MCP、AI 问答、分享短链、飞书集成：[external_interfaces_and_integrations](../external_interfaces_and_integrations.md)
- 上层模块总览：[core_engine_and_document_processing](../core_engine_and_document_processing.md)

## 架构总览

```mermaid
flowchart TD
    U["用户 / 计划任务 schtasks"] --> CLI["sundocs.cli:main<br/>命令分发"]
    CLI --> CFG["config.Settings<br/>sundocs.env + 环境变量"]
    CLI --> RT["cli.build_runtime -> cli.Runtime<br/>运行时对象图"]
    RT --> ENG["engine.Engine<br/>同步 / 发布编排"]
    RT --> SCH["scheduler.Scheduler<br/>触发与退避重试"]
    RT --> WEB["web.create_app<br/>ASGI 应用（uvicorn 承载）"]
    CLI --> SUP["supervisor.Supervisor<br/>子进程监管"]
    CLI --> LC["lifecycle.Lifecycle + ConsoleGuard<br/>lifecycle.log / heartbeat.json"]
    SUP --> SPEC["processes.build_specs<br/>caddy + mint 启动参数"]
    ENG --> DOC["文档处理：FileSource / DocSet / publish / Index<br/>见 docs_processing"]
    ENG --> FSY["飞书同步 sync_feishu<br/>见 feishu_integration"]
    WEB --> IFACE["HTTP / MCP / AI / 短链<br/>见 external_interfaces_and_integrations"]
    SUP --> CADDY["caddy.exe（对外 80）"]
    SUP --> MINT["mint dev（内部 19732）"]
```

### 代码组成与职责

| 文件 | 核心组件 | 职责 |
| --- | --- | --- |
| `sundocs/config.py` | `ConfigError`、`Settings` | 解析 `sundocs.env` 与环境变量，做取值校验，给出 `data/` 下各路径与 `chat_configured` 之类的可用性判定 |
| `sundocs/cli.py` | `Runtime` | 命令行入口与装配：`start` / `stop` / `restart` / `sync` / `status` / `check` / `ensure` / `install-task` / `use`；`build_runtime` 按配置构造对象图 |
| `sundocs/engine.py` | `Engine`、`RunResult` | 一次同步的编排：扫描快照、发布到 `publish/`、建索引、同步飞书，并汇总为可序列化的结果 |
| `sundocs/scheduler.py` | `Scheduler` | 变更检测（对比 revision）、手动触发、失败指数退避、每天 0 点或固定间隔的循环 |
| `sundocs/supervisor.py` | `ProcessSpec`、`Supervisor`、`_Entry` | 启动 / 巡检 / 重启 / 停止外部子进程，记录重启次数、退出码与日志尾部 |
| `sundocs/processes.py` | `build_specs` | 把配置翻译成 Caddy 与 mint 的两条 `ProcessSpec` |
| `sundocs/lifecycle.py` | `Lifecycle`、`ConsoleGuard`、`PROCESSENTRY32W` | 写启动/退出时间线与心跳、采样进程名快照、后台模式下忽略 Ctrl+C，并记录控制台事件 |
| `sundocs/__init__.py` | `__version__` | 包版本（安装包缺失时回退为 `0.1.0`） |

## 启动与关闭流程

`sundocs start` 把以下步骤串成一次完整的生命周期（`cli.start`）：

```mermaid
sequenceDiagram
    participant U as 用户或计划任务
    participant CLI as sundocs.cli
    participant LC as Lifecycle / ConsoleGuard
    participant RT as Runtime
    participant ENG as Engine
    participant SUP as Supervisor
    participant APP as create_app + uvicorn
    U->>CLI: sundocs start [--background]
    CLI->>CLI: load_settings(project_dir)
    CLI->>LC: 记录启动事件、上一次运行原因、进程快照
    CLI->>RT: build_runtime(settings)
    CLI->>ENG: prepare_for_serve()
    ENG-->>CLI: 文档目录是否存在
    CLI->>CLI: 写 data/Caddyfile、data/sundocs.pid
    CLI->>CLI: _kill_orphans() 清理上次遗留的 caddy / mint
    CLI->>SUP: start_all() 拉起 caddy 与 mint
    CLI->>APP: uvicorn.run(127.0.0.1:internal_port)
    APP->>APP: 线程 scheduler.run_forever 与 supervisor.run_forever
    U->>CLI: sundocs stop
    CLI->>SUP: kill_tree(pid) 结束整棵进程树
    CLI->>LC: record_exit(reason) 写退出原因
```

关键行为：

- **单实例保护**：`data/sundocs.pid` 保存 `pid` 与进程创建时间（`_process_created` 取自 `GetProcessTimes`），只有两者都对得上才认为是“自己还在跑”，从而避免 PID 复用导致误判。
- **端口分工**：uvicorn 只监听 `127.0.0.1:internal_port`（默认 19731），局域网访问由 Caddy 在 `site_port`（默认 80）上反代；mint 固定在 `mint_port`（默认 19732），不对局域网开放。
- **孤儿清理**：`_kill_orphans` 按可执行文件路径（`<project>/bin/*`）结束上次被强制结束时残留的 Caddy / mint，避免端口被占。
- **首次发布**：`Engine.prepare_for_serve()` 在 Web 服务起来之前，把文档目录同步到发布目录并整理站点文件，保证第一个请求打到的是完整站点。
- **结构变化重启 mint**：`Engine.on_structure_change` 被挂成 `lambda: supervisor.restart("mint")`，只在“页面被新增 / 删除 / 重命名”这种结构性变化时触发（mint 在 Windows 上对此类热更新会写出反斜杠路径）。
- **异常也要留痕**：`try/finally` 中无论正常返回还是抛异常，都会置位 `stop`、等待监管线程、`stop_all()`、删除 pid 文件并调用 `record_exit` 写入原因。

### 命令行命令面

| 命令 | 行为要点 |
| --- | --- |
| `start [--background]` | 前台启动；`--background` 时把 stdout/stderr 重定向到 `data/logs/console.out`、`console.err`，并安装 `ConsoleGuard` 忽略 Ctrl+C / Ctrl+Break |
| `stop` | 校验 pid 记录后 `kill_tree` 结束整棵进程树，删除 pid 文件 |
| `restart` | 先 `stop`，清理孤儿，再用 WMI 起一个后台实例（`_spawn_background`），命令本身立即返回 |
| `sync` | `POST /sun/sync`（仅本机），等待这一轮跑完并打印增删改与失败清单；服务未响应时自动拉起后再试 |
| `status` | 读取 `/sun/health`，打印项目目录、文档目录、站点地址、索引篇数/片段数和最近一次同步结果 |
| `check` | 检查文档目录、`bin/caddy.exe`、`bin/node22/node.exe`、`bin/mint/mint.cmd`、LLM/向量/重排配置与飞书自检 |
| `ensure` | 供计划任务调用：没在跑（或“进程在但心跳停了”）就拉起，并把上次结束原因写进 `lifecycle.log` |
| `install-task` / `uninstall-task` | 生成并注册计划任务 `SunDocsWatchdog`，每 5 分钟与登录时各检查一次 |
| `use <目录>` | 记住项目目录（写入 `%USERPROFILE%\.sundocs\project`），之后可在任意目录运行 |

`discover_project_dir` 的查找顺序是：`--project-dir` 显式指定 → 当前目录及其上层含 `sundocs.env` 的目录 → `sundocs use` 记住的目录。

## 同步流水线（Engine + Scheduler）

调度器每秒巡检一次“变更指纹”，只有指纹变化、被显式触发、或退避重试到期时才真正跑一轮同步。

```mermaid
flowchart LR
    TICK["Scheduler.tick()"] --> HEAD["Engine.head()<br/>FileSource.scan() 得到 revision"]
    HEAD -->|"与上次相同且未被强制、无重试"| SKIP["本轮跳过"]
    HEAD -->|"指纹变化 / 触发 / 重试到期"| RUN["Engine.run()"]
    RUN --> SNAP["Snapshot：文件摘要 + revision"]
    RUN --> PUB["_publish：同步 snapshot/ 与 publish/ + prepare_publish"]
    PUB -->|"页面集合发生变化"| CB["on_structure_change -> restart mint"]
    RUN --> IDX["Index.sync(DocSet.prefixed(slug))"]
    IDX -->|"成功全部建索引"| STATE["StateStore：synced_revision"]
    RUN --> FEI["self_check + sync_feishu（已启用时）"]
    RUN --> RES["RunResult：ok / revision / index / feishu / error"]
    RES --> REC["Scheduler._record()"]
    REC -->|"ok"| RESET["清零失败计数与退避"]
    REC -->|"not ok"| BACKOFF["base_delay * 2^(n-1)，上限 max_delay"]
```

要点：

- **发布幂等性**：`_publish` 只有当 `state.published_revision`、`snapshot.rev` 文件、目录存在性或 URL 前缀（`read_prefix_slug`）任一不一致时才重发，避免每次心跳都改写文件；内容没变但仍是旧的无前缀布局时也会重发，以支持升级迁移。
- **观察者回调**：`on_structure_change` 异常只会被记录，不影响发布结果。
- **结果对象**：`RunResult.ok` 是 `error`、`index.ok`、`feishu_check.ok`、`feishu.ok` 的合取；`summary()` 用 `asdict` 输出纯字典，直接给 `/sun/health`、`/sun/sync` 和 `sundocs sync` 使用。
- **触发语义**：`Scheduler.trigger()` 返回“这次请求对应第几轮完成”的编号，正在跑的那一轮会被跳过（它可能没看到最新改动），`wait_for_run(target, timeout)` 让 HTTP 接口能同步等待结果；超时返回 `None` 表示同步仍在后台继续。
- **调度周期**：`poll_interval` 有值就按固定秒数；否则用 `seconds_until_local_midnight` 每天本机 0 点同步一次。重试间隔与计划间隔取较小者，`run_forever` 用 `Event.wait` 实现可被触发唤醒的睡眠。
- **线程安全**：调度线程里的任何异常都被 `tick` / `run_forever` 捕获并计入失败，调度线程只允许通过 `stop` 事件退出。

## 子进程监管（Supervisor + processes）

`build_specs` 生成两条规格：

| 名称 | 命令要点 | 工作目录 | 额外环境 |
| --- | --- | --- | --- |
| `caddy` | `bin/caddy.exe run --config data/Caddyfile --adapter caddyfile` | `data/` | `XDG_DATA_HOME=data/` |
| `mint` | `bin/mint/mint.cmd dev --no-open --port <mint_port> --telemetry=false` | `data/publish/` | `PATH` 前置 `bin/node22` |

`Supervisor` 的行为：

- **拉起**：以 `CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW` 启动，输出追加到 `data/logs/<name>.log`，保证后台运行不出现任何窗口。
- **巡检**：`poll_once()` 每约 1 秒检查一次；进程退出后按指数退避（2s 起、上限 60s）重启并累加 `restarts`、记录 `last_exit`；稳定运行超过 60 秒后把退避重置为 2 秒。
- **定向重启**：`restart(name, delay)` 先 `kill_tree` 再延迟重启（留出端口释放时间），不计入崩溃退避——这正是页面结构变化时重启 mint 的通道。
- **可观测**：`status()` 返回每个子进程的 `running` / `pid` / `restarts` / `last_exit` / `log_tail` / `error`，供健康检查接口展示。
- **退出**：`stop_all()` 置位内部 `_stopping` 后杀掉仍在运行的子进程，之后所有巡检与重启都被忽略，避免关闭过程中“复活”。

## 生命周期与“上次为什么没了”

`Lifecycle` 在 `data/logs/` 下维护两份证据：

- `lifecycle.log`：可读时间线（启动、退出、收到的控制台事件、`ensure` 的检查结论）。
- `heartbeat.json`：每 30 秒原子写入一次（`pid`、`time`、`state`、`reason`、可选的进程名快照）。

据此可以区分三种结束方式：

| 心跳状态 | 判定 | 说明 |
| --- | --- | --- |
| `state = exited` 且有 `reason` | 自行退出 | 正常停止、异常或收到关闭事件，原因已写在时间线里 |
| `state = running` 且心跳很旧 | 被外部强制结束 | 任务管理器、`taskkill`、或父进程/作业关闭连带结束，来不及写日志；下次启动会把进程名快照写进时间线 |
| 没有心跳文件 | 首次启动或记录被删 | 无法推断上一次运行 |

`ensure` 与计划任务的配合：

- 计划任务只运行 `ensure`，而 `ensure` 通过 WMI（`Invoke-CimMethod Win32_Process Create`）另起一个**不属于任务作业**的进程，因此任务实例结束不会连带杀掉服务；任务定义用 `MultipleInstancesPolicy=IgnoreNew`、`ExecutionTimeLimit=PT2M`。
- 服务进程优先使用 `pythonw.exe` 的改名副本 `sundocs-service.exe`（`ensure_service_exe`），避免被安全软件当成脚本宿主结束，同时任务管理器里名字可辨；副本必须放在 venv 的 `Scripts` 目录，不能放 `bin/`，否则会被 `_kill_orphans` 当成孤儿清掉。
- “进程在但不健康”时，只有心跳也超过 `FROZEN_AFTER_SECONDS`（120 秒）才强制重启，避免刚启动或暂时繁忙时被误杀。
- 后台进程树全程无窗口：`ShowWindow=0`、`CREATE_NO_WINDOW`，并且 `ConsoleGuard` 在后台模式忽略 `CTRL_C_EVENT` / `CTRL_BREAK_EVENT`（关闭控制台、注销、关机仍正常退出）。

## 运行时目录与端口

```mermaid
flowchart TD
    P["项目目录（含 sundocs.env）"] --> BIN["bin/：caddy.exe、node22/、mint/"]
    P --> DATA["data/"]
    DATA --> PUB["publish/：待发布的站点副本（mint 的工作目录）"]
    DATA --> SNAP["snapshot/ + snapshot.rev：发布基线"]
    DATA --> JSON["state.json：published_revision / synced_revision / 飞书节点映射"]
    DATA --> DB["index.sqlite、links.sqlite"]
    DATA --> LOGS["logs/：sundocs.log、lifecycle.log、heartbeat.json、console.*、caddy.log、mint.log"]
    DATA --> RUN["Caddyfile、sundocs.pid、SunDocsTask.xml"]
```

| 端口 / 路径 | 用途 |
| --- | --- |
| `SUNDOCS_SITE_PORT`（默认 80） | Caddy 对外（局域网）端口 |
| `SUNDOCS_INTERNAL_PORT`（默认 19731） | uvicorn / Web 与 MCP，仅本机；`/sun/health`、`/sun/sync` 也在这里 |
| `SUNDOCS_MINT_PORT`（默认 19732） | mint 内部端口，由 Caddy 反代，不要对外放行 |
| `SUNDOCS_POLL_INTERVAL_SECONDS` | 不设则每天本地 0 点同步；设置后按固定间隔轮询 |
| `SUNDOCS_LAN_HOST` | 未设置时用 UDP 探测（`detect_lan_ip`）得到本机局域网地址，用于打印站点 URL |

## 子模块文档

| 子模块 | 覆盖的代码 | 内容 |
| --- | --- | --- |
| [core_runtime_configuration](core_runtime/core_runtime_configuration.md) | `config.ConfigError`、`config.Settings`、`cli.Runtime` | 配置项与校验规则、`data/` 路径派生、`build_runtime` 装配出的运行时对象图及各对象之间的依赖 |
| [core_runtime_sync_engine](core_runtime/core_runtime_sync_engine.md) | `engine.Engine`、`engine.RunResult`、`scheduler.Scheduler` | 一次同步的编排细节（扫描、发布、索引、飞书）、结果对象、变更检测与退避重试、同步等待机制 |
| [core_runtime_process_supervision](core_runtime/core_runtime_process_supervision.md) | `processes.build_specs`、`supervisor.ProcessSpec`、`supervisor.Supervisor`、`supervisor._Entry` | Caddy / mint 的启动规格、巡检与指数退避重启、定向重启（结构变化后重启 mint）、状态汇报与停止语义 |
| [core_runtime_lifecycle](core_runtime/core_runtime_lifecycle.md) | `lifecycle.Lifecycle`、`lifecycle.ConsoleGuard`、`lifecycle.PROCESSENTRY32W` | `lifecycle.log` / `heartbeat.json` 的写入与解读、进程名快照采样、后台模式下的控制台事件处理 |

## 设计约束与排障提示

- **同步是串行的**：`Engine.run()` 由单个调度线程驱动，`Index`、`StateStore` 各自加锁；HTTP 侧只通过 `Scheduler.trigger` / `wait_for_run` 参与，不直接调用 `Engine`。
- **发布副作用可重复**：`prepare_publish` 的每一步都设计成幂等，因此重复同步、升级后重发都不会破坏站点。
- **失败只影响本轮**：无论扫描、发布、索引还是飞书出错，都收敛为 `RunResult`（`error` 或子报告），调度器退避后重试，进程不退出。
- **文件被占用**：`StateStore.save` 对 `os.replace` 的 `PermissionError` 做最多 20 次、每次 50ms 的重试，Windows 上杀毒/索引服务短暂占用也不会直接失败。
- **`sundocs check` 是首选自检**：缺 `bin/caddy.exe`、`bin/node22/node.exe`、`bin/mint/mint.cmd`，或 LLM / 向量 / 重排 / 飞书配置不完整，都会在启动前给出明确提示。

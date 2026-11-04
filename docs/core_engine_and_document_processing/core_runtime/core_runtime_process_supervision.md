# 子进程监督（core_runtime_process_supervision）

本模块负责 SunDocs 运行时中**两个外部长驻子进程**的规格定义、启动、存活检测、崩溃自愈和状态上报：

- `caddy`：反向代理与站点入口（`caddy.exe run --config data/Caddyfile`）
- `mint`：Mintlify 文档渲染进程（`mint dev --no-open --port <mint_port>`）

它是一个纯 Windows 取向的轻量进程管理器：不依赖任何第三方进程库，只用 `subprocess` + 一个后台轮询线程，即可保证「文档站入口」和「渲染进程」跟主进程同生共死、崩溃后自动拉起、并能通过健康检查接口把每个子进程的状态汇报出去。

本页覆盖 `sundocs/processes.py`（`build_specs`）与 `sundocs/supervisor.py`（`ProcessSpec`、`Supervisor`、`_Entry`）。主进程自身的心跳、退出原因记录不在此模块，见 [core_runtime_lifecycle](core_runtime_lifecycle.md)。

---

## 一、模块职责与边界

| 关注点 | 是否由本模块负责 | 说明 |
| --- | --- | --- |
| 子进程的命令行、工作目录、环境变量 | ✅ | `build_specs()` 依据 `Settings` 生成 |
| 拉起 / 杀掉子进程 | ✅ | `Supervisor.start_all()`、`Supervisor.stop_all()`、`kill_tree()` |
| 崩溃检测与退避重启 | ✅ | `Supervisor.poll_once()` + `_Entry.backoff` |
| 子进程日志落盘 | ✅ | 追加写入 `data/logs/<name>.log`，stdout 与 stderr 合并 |
| 状态上报 | ✅ | `Supervisor.status()` 由 `/sun/health` 的 `processes` 字段消费 |
| 端口分配、Caddyfile 内容 | ❌ | 属于配置与站点发布，见 [core_runtime_configuration](core_runtime_configuration.md) |
| 孤儿进程清理（上一次被强杀留下的 caddy/mint） | ❌ | 在 `sundocs/cli.py::_kill_orphans` 中，启动 `Supervisor` 之前执行 |
| 何时重启 mint | ❌ | 由 [core_runtime_sync_engine](core_runtime_sync_engine.md) 的 `Engine.on_structure_change` 回调触发 |
| 主进程心跳、退出原因时间线 | ❌ | 见 [core_runtime_lifecycle](core_runtime_lifecycle.md) |

---

## 二、代码地图

| 文件 | 核心符号 | 职责 |
| --- | --- | --- |
| `sundocs/processes.py` | `build_specs` | 把 `Settings` 翻译成两条 `ProcessSpec`，并给出 `caddy_exe` / `node_dir` / `mint_cmd` 三个路径辅助函数 |
| `sundocs/supervisor.py` | `ProcessSpec` | 单个子进程的静态描述（名称、argv、cwd、env），不可变语义的纯数据 |
| `sundocs/supervisor.py` | `_Entry` | 单个子进程的运行时状态（Popen 句柄、启动时间、重启排期、退避、退出码、错误） |
| `sundocs/supervisor.py` | `Supervisor` | 监督器：加锁遍历所有 `_Entry`，负责 spawn、poll、restart、stop、status |
| `sundocs/supervisor.py` | `kill_tree` | 模块级函数，`taskkill /PID <pid> /T /F` 杀掉整棵进程树（同时被 `cli.stop` / `cli.ensure` 复用） |
| `sundocs/__init__.py` | `__file__` / `__version__` | 包级元信息；`__version__` 优先取 `importlib.metadata`，源码目录直接运行时回退 `"0.1.0"`，供 `sundocs --version` 输出 |

---

## 三、架构与依赖

`Supervisor` 处在一个很窄的位置：上游只有 CLI 会构造它，下游只有两个可执行文件，横向只有健康检查接口读取它。

```mermaid
flowchart LR
    CLI["cli.start"] --> KILLORPHAN["_kill_orphans（清理孤儿进程）"]
    KILLORPHAN --> SPECS["processes.build_specs"]
    SPECS --> PS["ProcessSpec × 2"]
    PS --> SUP["Supervisor"]
    CLI --> SUP
    SUP -->|"Popen"| CADDY["caddy.exe run --config data/Caddyfile"]
    SUP -->|"Popen"| MINT["mint dev --no-open --port mint_port"]
    CADDY -->|"reverse_proxy /sun/* /mcp* /s/*"| APP["uvicorn 127.0.0.1:internal_port"]
    CADDY -->|"handle 兜底转发"| MINT
    ENGINE["engine.Engine.on_structure_change"] -->|"restart('mint')"| SUP
    WEB["web.create_app"] -->|"supervisor.status()"| SUP
    SUP --> LOGS["data/logs/caddy.log、data/logs/mint.log"]
```

依赖方向说明：

- **被谁创建**：`sundocs/cli.py::start` 在 `_kill_orphans()` 之后创建 `Supervisor(build_specs(settings), settings.log_dir)`，并把 `supervisor.status` 注入 Web 应用、把 `supervisor.restart` 挂到引擎回调上。
- **依赖什么**：仅标准库（`subprocess`、`threading`、`os`、`time`、`dataclasses`）与 `Settings` 上的若干路径/端口属性（`data_dir`、`publish_dir`、`log_dir`、`mint_port`）。
- **不依赖业务**：`supervisor.py` 不 import 任何 `sundocs` 业务模块，只 import 自己的 `ProcessSpec`；这让它可以脱离整个应用单独测试。

---

## 四、核心组件

### 4.1 `ProcessSpec`：子进程静态规格

```python
@dataclass
class ProcessSpec:
    name: str                       # 唯一标识，同时是日志文件名与 status() 的键
    argv: list[str]                 # 完整命令行（第一个元素是可执行文件）
    cwd: Path                       # 工作目录，spawn 前会被 mkdir
    env: dict[str, str] = field(default_factory=dict)   # 叠加在 os.environ 之上的增量环境变量
```

`env` 是**增量**而不是替换：`_spawn` 使用 `{**os.environ, **entry.spec.env}`，因此 `PATH`、`USERPROFILE` 等系统变量仍会传给子进程。

### 4.2 `build_specs`：把配置翻译成两个进程

| 字段 | `caddy` | `mint` |
| --- | --- | --- |
| `argv` | `<project_dir>/bin/caddy.exe run --config <data_dir>/Caddyfile --adapter caddyfile` | `<project_dir>/bin/mint/mint.cmd dev --no-open --port <mint_port> --telemetry=false` |
| `cwd` | `Settings.data_dir`（`data/`） | `Settings.publish_dir`（`data/publish/`） |
| `env` | `XDG_DATA_HOME=<data_dir>`，让 Caddy 的证书/状态文件落在项目内 | `PATH=<project_dir>/bin/node22` + `os.pathsep` + 原 `PATH`，强制使用仓库自带的 Node 22 |

路径来源（均由 `project_dir` 派生，可在 `sundocs check` 中被预先校验）：

- `caddy_exe(settings)` → `project_dir/bin/caddy.exe`
- `node_dir(settings)` → `project_dir/bin/node22`
- `mint_cmd(settings)` → `project_dir/bin/mint/mint.cmd`

设计要点：

1. **Mintlify 必须用便携版 Node 22**（不兼容更高版本），因此 `mint` 的 `PATH` 前缀是硬编码的，而不是依赖系统 Node。
2. `mint` 的 `cwd` 是**发布目录**而不是源文档目录，渲染的对象是 SunDocs 生成的站点内容（见 [docs_processing](../docs_processing.md)）。
3. `--telemetry=false` 与 `--no-open` 保证后台运行时不联网上报、不弹浏览器。
4. `mint` 绑定的端口来自 `Settings.mint_port`，Caddyfile 里以 `[::1]:<mint_port>` 反向代理；两者必须一致，否则页面 502。

### 4.3 `_Entry`：子进程运行时状态

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `spec` | `ProcessSpec` | 对应的静态规格 |
| `proc` | `object \| None` | Popen 句柄；`None` 表示当前没有活着的进程 |
| `started_at` | `float` | 最近一次成功 spawn 的时刻（`clock()` 单调时钟） |
| `restart_at` | `float \| None` | 计划重启的时刻；`None` 表示不在等待重启 |
| `backoff` | `float`（初值 `2.0`） | 崩溃退避秒数，指数增长，上限 60 |
| `restarts` | `int` | 被重新拉起的累计次数 |
| `last_exit` | `int \| None` | 最近一次 `poll()` 得到的退出码 |
| `error` | `str` | 最近一次启动失败的原因（如 `启动失败：<OSError>`） |

`_Entry` 没有方法，所有状态迁移都由 `Supervisor` 在持锁状态下推进，这样可以避免「句柄在别处被查/被杀」的竞态。

### 4.4 `Supervisor` 接口

| 方法 | 加锁 | 行为 |
| --- | --- | --- |
| `__init__(specs, log_dir, popen, clock, killer)` | — | 为每个 spec 建立 `_Entry`；`popen` / `clock` / `killer` 均为可注入依赖，默认 `subprocess.Popen` / `time.monotonic` / `kill_tree` |
| `start_all()` | ✅ | `_stopping` 为真则直接返回；否则对**所有** entry 调 `_spawn`（启动期失败会向上抛 `OSError`，由 CLI 处理） |
| `poll_once()` | ✅ | 一轮健康巡检：`proc is None` 且重启到期 → 计数并 `_spawn`（`OSError` 被吞掉并记入 `error`）；`proc` 存活 → 运行满 60 秒则把 `backoff` 重置为 2.0；`proc` 已退出 → 清句柄、记 `last_exit`、排期重启 |
| `restart(name, delay=1.0)` | ✅ | 主动重启：`kill_tree(pid)` 后立刻把 `proc` 置空，并在 `delay` 秒后由 `poll_once` 拉起。**不参与崩溃退避**，只为留出端口释放时间（供结构变更后重启 mint 使用） |
| `run_forever(stop)` | — | `while not stop.wait(1.0): poll_once()`，即 1 秒一轮，由 CLI 放入 daemon 线程 |
| `stop_all()` | ✅ | 置 `_stopping = True` 并对所有存活进程 `killer(pid)`；此后 `start_all` / `poll_once` 都不再动作 |
| `status()` | ✅ | 返回 `{name: {running, pid, restarts, last_exit, log_tail, error}}`，逐项快照 |

内部辅助：

- `_spawn(entry)`：`mkdir` 日志目录与 `cwd` → 以 `"ab"` 追加方式打开 `<log_dir>/<name>.log` → `Popen(argv, cwd, env, stdout=log, stderr=STDOUT, creationflags=CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW)` → 记录 `started_at`、清空 `restart_at` 与 `error`。日志句柄只在这一处持有，`Popen` 结束后随 `with` 块关闭。
- `_schedule_restart(entry, now)`：`restart_at = now + backoff`，随后 `backoff = min(backoff * 2, 60.0)`。
- `_tail(name, size=2000)`：从日志尾部读取最近 2000 字节，按 UTF-8 宽松解码，读不到返回空串。
- `kill_tree(pid)`：`taskkill /PID <pid> /T /F`，带 `CREATE_NO_WINDOW`，输出被丢弃。

---

## 五、进程状态机

每个 `_Entry` 在「运行中 / 已退出 / 等待重启 / 启动失败 / 已停止」之间迁移：

```mermaid
flowchart TD
    IDLE["未运行：proc=None, restart_at=None"] -->|"start_all()"| RUN["运行中：proc 非空"]
    RUN -->|"poll() 返回 None"| RUN
    RUN -->|"poll() 返回退出码"| EXIT["已退出：last_exit=code"]
    EXIT -->|"_schedule_restart：restart_at=now+backoff, backoff 翻倍"| WAIT["等待重启"]
    WAIT -->|"poll_once 到期且 _spawn 成功，restarts+1"| RUN
    WAIT -->|"_spawn 抛 OSError"| FAIL["启动失败：error 记录原因并再次排期"]
    FAIL --> WAIT
    RUN -->|"restart(name, delay)：killer + 置 proc=None"| WAIT
    RUN -->|"stop_all()：_stopping=True"| STOPPED["已停止：不再拉起"]
    WAIT -->|"stop_all()"| STOPPED
```

关键性质：

- `_stopping` 是**单向闩锁**：一旦 `stop_all()` 被调用，`Supervisor` 实例即视为一次性对象；CLI 在退出路径上只用它来收尾，不会复用。
- `restart_at` 与 `proc` 是互斥的两种「有主」状态；`poll_once` 只会处理其中之一，因此不会出现重复拉起。

---

## 六、关键流程

### 6.1 启动链路

```mermaid
sequenceDiagram
    participant CLI as cli.start
    participant S as Supervisor
    participant P as Popen
    participant L as data/logs/name.log
    CLI->>CLI: _kill_orphans 清掉上一次遗留的 caddy/mint
    CLI->>S: Supervisor(build_specs(settings), settings.log_dir)
    CLI->>S: start_all()
    S->>S: 加锁，遍历两个 _Entry
    S->>L: mkdir + open(log, "ab")
    S->>P: Popen(argv, cwd, env, stdout=log, stderr=STDOUT)
    P-->>S: proc, started_at=clock()
    CLI->>S: run_forever(stop) 放入 daemon 线程
    loop 每 1 秒
        S->>S: poll_once()
    end
```

`start_all()` 抛出的 `OSError`（例如 `bin/caddy.exe` 缺失）由 CLI 捕获后执行 `stop_all()` + 释放 pid 文件，并提示用户运行 `sundocs check`。这就是 `build_specs` 的路径与 `cli.check` 校验的路径必须是同一套的原因。

### 6.2 崩溃自愈与退避

```mermaid
sequenceDiagram
    participant S as Supervisor.poll_once
    participant E as _Entry
    participant P as Popen
    S->>E: code = proc.poll()
    E-->>S: 非 None（进程已退出）
    S->>E: proc=None, last_exit=code
    S->>E: restart_at=now+backoff, backoff=min(backoff*2, 60)
    Note over S: 后续轮次
    S->>E: now >= restart_at ?
    S->>E: restarts += 1
    S->>P: _spawn(entry)
    alt spawn 成功
        S->>E: started_at=now, error=""
    else OSError
        S->>E: error="启动失败：…"
        S->>E: 再次 _schedule_restart
    end
```

退避从 2 秒开始、每次翻倍、封顶 60 秒，即 2 → 4 → 8 → … → 60；一旦某次进程**连续稳定运行超过 60 秒**，`poll_once` 会把 `backoff` 重置回 2.0。这保证「偶发崩溃」快速恢复，「持续崩溃（如端口被占）」不会刷屏重启。

### 6.3 主动重启 mint（结构变更）

```mermaid
sequenceDiagram
    participant E as engine.Engine
    participant S as Supervisor
    participant K as kill_tree
    participant P as Popen
    E->>E: 发布目录页面新增/删除/重命名
    E->>S: on_structure_change() -> restart("mint")
    S->>K: taskkill /PID pid /T /F
    S->>S: proc=None, restart_at=clock()+1.0
    Note over S: 留 1 秒释放端口，不进入崩溃退避
    S->>P: 下一轮 poll_once 重新 _spawn
```

这段逻辑的动因：mint 在 Windows 上对新增/删除/重命名页面的热更新会写出带反斜杠的路径，导致左侧导航丢失选中态；只改正文不需要重启。触发方与判定条件见 [core_runtime_sync_engine](core_runtime_sync_engine.md)。

### 6.4 停止链路

```mermaid
sequenceDiagram
    participant CLI as cli.start
    participant U as uvicorn
    participant S as Supervisor
    U-->>CLI: uvicorn.run 返回或抛异常
    CLI->>S: stop.set#59; supervisor_thread.join(timeout=5)
    CLI->>S: stop_all()
    S->>S: _stopping=True
    S->>S: 对每个存活进程 killer(pid)（taskkill /T /F）
    CLI->>CLI: 释放 pid 文件，lifecycle.record_exit
```

先 `stop.set()` 让轮询线程在 5 秒内自然退出，再 `stop_all()` 杀进程树，避免轮询线程在杀进程的同时又把它拉起来。

---

## 七、日志与可观测性

### 7.1 落盘日志

- 路径：`Settings.log_dir / f"{name}.log"`，即 `data/logs/caddy.log`、`data/logs/mint.log`。
- 模式：追加（`"ab"`），跨重启连续；单次 `_spawn` 内 stdout 与 stderr 合并到同一句柄（`stderr=subprocess.STDOUT`）。
- 子进程输出**不进**主进程日志：主进程日志是 `data/logs/sundocs.log`，与二者分离，便于分别排查。

### 7.2 `status()` 快照

`status()` 的返回被 `/sun/health` 直接放进 `processes` 字段（见 [web_publishing](../../external_interfaces_and_integrations/web_publishing.md)），因此可以从健康接口观察子进程是否健康：

| 字段 | 含义 |
| --- | --- |
| `running` | `proc is not None and proc.poll() is None` |
| `pid` | 当前进程 PID（未运行时为 `None`） |
| `restarts` | 累计被拉起次数（含 `restart()` 触发的） |
| `last_exit` | 最近一次退出码；长期为 `None` 说明从未退出过 |
| `log_tail` | 日志末尾约 2000 字节；**仅当 `last_exit is not None` 时才填充**，避免每轮巡检都读盘 |
| `error` | 最近一次 `_spawn` 失败原因，成功拉起后清空 |

`status()` 会在 `anyio.to_thread` 中执行（健康检查接口是异步的），因此它必须持锁取快照 —— 这也是 `_tail` 只在必要时读盘的原因。

---

## 八、并发模型

| 线程 | 职责 | 与其他线程的交互 |
| --- | --- | --- |
| 主线程 | `uvicorn.run(app)` 提供 HTTP 服务 | 通过 `/sun/health` 间接读 `status()` |
| `supervisor` daemon 线程 | `run_forever(stop)`，每 1 秒 `poll_once()` | 与健康检查、`restart()` 共享 `_lock` |
| `scheduler` daemon 线程 | 定时同步文档（见 [core_runtime_sync_engine](core_runtime_sync_engine.md)） | 通过 `on_structure_change` 回调 `restart("mint")` |
| anyio 工作线程 | 健康检查等同步阻塞调用 | 调用 `status()` |

所有对 `_entries` 的读写都在 `threading.Lock` 内完成；`Popen` 与 `taskkill` 也在锁内执行 —— 单次操作是毫秒级的，用一把粗粒度锁换取状态机不会撕裂，是这里的正确取舍。

---

## 九、Windows 平台细节

- **创建标志**：`CREATE_NEW_PROCESS_GROUP`（让子进程自成进程组，Ctrl+Break 不会串到父进程）与 `CREATE_NO_WINDOW`（后台运行时不出窗口）。二者都以 `getattr(subprocess, name, 0)` 取得，非 Windows 平台上退化为 0，模块仍可导入。
- **进程树终止**：`kill_tree` 用 `taskkill /T /F`，保证 `mint.cmd → node.exe` 这类「批处理外壳 + 真实进程」的层级被整体结束，不会残留占用端口。
- **孤儿进程**：主进程被强杀时子进程会残留并占住端口。清理发生在 `sundocs/cli.py::_kill_orphans`（按 `project_dir/bin/*` 的可执行文件路径匹配），**在** `Supervisor` 创建之前执行，属于 CLI 的启动前置步骤，而不是本模块的职责。
- **`kill_tree` 的复用**：`cli.stop`（停止整个实例）与 `cli.ensure`（判定卡死后强杀重启）也直接调用它，说明它是整个项目统一的「杀进程树」入口。

---

## 十、可测试性设计

三个构造参数都是注入点，使本模块可以在无真实子进程、无真实时钟的条件下做确定性测试：

| 注入点 | 默认值 | 测试用途 |
| --- | --- | --- |
| `popen` | `subprocess.Popen` | 用假对象模拟「运行中 / 已退出 / 启动失败」 |
| `clock` | `time.monotonic` | 手动推进时间，验证退避与 60 秒重置 |
| `killer` | `kill_tree` | 记录被杀的 PID，断言没有真实 `taskkill` |

`ProcessSpec` 与 `_Entry` 都是 `dataclass`，状态可直接构造和断言，不需要经过 `Supervisor` 的完整生命周期。

---

## 十一、故障排查

| 现象 | 可能原因 | 排查与处理 |
| --- | --- | --- |
| 访问站点出现 502 | `mint` 未运行或端口被占 | 看 `data/logs/mint.log`、`/sun/health` 的 `processes.mint`；`sundocs check` 校验 `bin/node22/node.exe`、`bin/mint/mint.cmd` |
| `processes.caddy.log_tail` 出现 `address already in use` | 上次被强杀留下的 caddy 占着 80 端口 | 重启 `sundocs`（启动前会 `_kill_orphans`），或手动结束 `bin/caddy.exe` |
| `restarts` 持续增长 | 子进程反复崩溃（依赖缺失、配置错误） | 读 `log_tail` 与 `error`；退避已封顶 60 秒，先修依赖再重启 |
| `error` 为 `启动失败：…` | `_spawn` 失败（文件不存在、权限） | `sundocs check`；确认 `bin/` 三件套齐全 |
| 结构变更后左导航异常 | mint 热更新写出反斜杠路径 | 属预期场景，`Engine` 会自动 `restart("mint")`；若未触发，`sundocs restart` |
| `running` 为 false 但主进程正常 | 子进程刚崩溃、处于退避等待 | 观察下一轮巡检；`restart_at` 内不重复拉起是设计行为 |

---

## 十二、延伸阅读

- 主进程心跳、退出原因、控制台事件： [core_runtime_lifecycle](core_runtime_lifecycle.md)
- `Settings` 中的端口与路径（`mint_port`、`log_dir`、`publish_dir`）： [core_runtime_configuration](core_runtime_configuration.md)
- 同步引擎与 `on_structure_change` 的触发判定： [core_runtime_sync_engine](core_runtime_sync_engine.md)
- 运行时整体装配关系： [core_runtime](../core_runtime.md)
- 发布目录与站点文件生成： [docs_processing](../docs_processing.md)
- `/sun/health` 的完整响应结构： [web_publishing](../../external_interfaces_and_integrations/web_publishing.md)

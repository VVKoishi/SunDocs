# 同步引擎（Engine 与 Scheduler）

## 简介

`core_runtime_sync_engine` 是 SunDocs 运行时的「同步核心」：它负责把一个不断变化的文档目录（`SUNDOCS_REPO_PATH`）收敛成站点产物、检索索引与飞书知识库三份一致的副本，并在合适的时机重复执行这一过程。

该模块由两个类构成：

| 组件 | 文件 | 职责 |
| --- | --- | --- |
| `Engine` | `sundocs/engine.py` | 单轮同步的**流水线编排**：扫描快照 → 发布目录同步 → 站点整理 → 索引同步 → 飞书同步，并给出结构化结果 `RunResult` |
| `RunResult` | `sundocs/engine.py` | 单轮同步的**结果对象**，聚合索引报告、飞书自检与飞书写入报告，提供 `ok` 判定与 `summary()` 序列化 |
| `Scheduler` | `sundocs/scheduler.py` | 同步的**触发与节奏控制**：变更检测、周期/定时调度、失败指数退避、手动触发与「等待本轮完成」的协作机制 |

`Engine` 只关心「怎么同步」，`Scheduler` 只关心「何时同步」，二者通过 `Engine.head()` 与 `Engine.run()` 两个方法解耦。启动引导、配置解析见 [core_runtime_configuration.md](core_runtime_configuration.md)，站点页面整理与发布细节见 [docs_processing.md](../docs_processing.md)，飞书端逻辑见 [feishu_integration.md](../../external_interfaces_and_integrations/feishu_integration.md)。

## 模块在系统中的位置

`Engine` 与 `Scheduler` 由 `sundocs.cli.build_runtime()` 构造并装配进 `Runtime`，随后：

- `runtime.engine.prepare_for_serve()` 在启动 HTTP 服务**之前**跑一次发布（`sundocs.cli.start()`）；
- `runtime.scheduler.run_forever(stop)` 在独立守护线程中持续调度；
- `sundocs.web.create_app()` 把 `scheduler` 注入 `/sun/sync`、`/sun/health` 两个接口，使 CLI 与运维视图能读取同步状态；
- `runtime.engine.on_structure_change` 由 CLI 接到 `Supervisor.restart("mint")` 上，页面集合变化时热重启预览进程。

```mermaid
flowchart TB
    subgraph CLI["sundocs.cli"]
        BR["build_runtime()"]
        START["start()"]
        SYNC["sync()"]
    end

    subgraph RT["Runtime"]
        ENG["Engine"]
        SCH["Scheduler"]
        SRC["FileSource"]
        STORE["StateStore"]
        IDX["Index"]
        FS["FeishuClient"]
    end

    subgraph WEB["sundocs.web"]
        EP_SYNC["POST /sun/sync"]
        EP_HEALTH["GET /sun/health"]
    end

    subgraph EXT["外部协作组件"]
        PUB["publish.prepare_publish()"]
        SUP["Supervisor"]
    end

    BR --> ENG
    BR --> SCH
    BR --> SRC
    BR --> STORE
    BR --> IDX
    BR --> FS

    START -->|"prepare_for_serve()"| ENG
    START -->|"on_structure_change 回调"| SUP
    START -->|"run_forever(stop) 后台线程"| SCH
    ENG -->|"head() / run()"| SCH
    ENG --> SRC
    ENG --> STORE
    ENG --> IDX
    ENG --> FS
    ENG --> PUB

    SYNC -->|"HTTP POST"| EP_SYNC
    EP_SYNC -->|"trigger() + wait_for_run()"| SCH
    EP_HEALTH -->|"last_result / next_retry_in()"| SCH
```

## 单轮同步流水线（Engine）

### 构造与依赖注入

```python
Engine(settings: Settings, source: FileSource, store: StateStore, index: Index, feishu_client=None)
```

`Engine` 自身不创建任何外部资源，全部由构造参数传入，因此便于在测试中替换为假实现。`feishu_client` 为 `None` 时整轮同步跳过飞书阶段。唯一的外部钩子是实例属性：

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `on_structure_change` | `Callable[[], None] \| None` | 发布目录中页面被**新增/删除/重命名**后调用。CLI 将其绑定为 `supervisor.restart("mint")`，因为 mint 在 Windows 上对这类变化的文件监听会写出反斜杠路径，需要重启才能正确加载 |

### `prepare_for_serve()`

启动前置动作：扫描一次快照，只要文档目录存在就执行 `_publish(snap, prepare=True)` 并返回 `True`；目录不存在返回 `False`，由 CLI 打印错误并中止启动。`prepare=True` 强制重跑 `prepare_publish()`，确保发布目录在没有内容变更时也被整理成可服务的站点（注入脚本样式、补标题、生成导航、统一品牌）。

### `run()`：一轮完整同步

```mermaid
flowchart TB
    A["run() 开始"] --> B["source.scan()"]
    B --> C{"快照为 None？"}
    C -->|"是"| C1["返回 RunResult(error=文档目录不存在)"]
    C -->|"否"| D["store.load() 读取状态"]
    D --> E["library_names() 得到别名与 URL 前缀 slug"]
    E --> F["_publish(snap, prepare=False)"]
    F --> G["重新 store.load() 并重建 save 闭包"]
    G --> H["DocSet.from_blobs(snap.files, snap.read)"]
    H --> I["index.sync(docs.prefixed(slug), snap.read)"]
    I --> J{"索引 ok？"}
    J -->|"是"| K["state.synced_revision = revision 并 save()"]
    J -->|"否"| L["保留旧 synced_revision"]
    K --> M{"feishu_client 存在？"}
    L --> M
    M -->|"否"| Z["返回 RunResult"]
    M -->|"是"| N["feishu.check.self_check()"]
    N --> O{"自检 ok？"}
    O -->|"否"| Z
    O -->|"是"| P["feishu.sync.sync_feishu() 带 save 回调"]
    P --> Z
```

关键设计点：

1. **发布先于索引**：`_publish()` 先把文档写入 `data/snapshot`（站点内容源）与 `data/publish`（mint 服务目录），索引与飞书阶段都基于同一个 `Snapshot`，保证三者对应同一个 `revision`。
2. **状态重载**：`_publish()` 内部自行 `load()`/`save()` 了 state，因此 `run()` 在调用后**重新加载** state 再构建 `save` 闭包，避免把发布阶段写入的 `published_revision` 覆盖回旧值。`save()` 闭包引用的是被重新赋值后的局部 `state` 变量。
3. **索引路径加前缀**：索引写入的是 `docs.prefixed(slug)`，即 `knowledge/xxx.md` 形式，与 URL 前缀一致；而飞书同步使用未加前缀的 `docs`，因为飞书以文件夹层级组织。
4. **`synced_revision` 只在索引成功后推进**：索引失败时保留旧值，下一轮会重试。

### `_publish()`：发布目录同步与幂等判定

```mermaid
flowchart TB
    S["_publish(snap, prepare)"] --> L["state = store.load()"]
    L --> N["library_names() 取 slug"]
    N --> R["读取 data/snapshot.rev"]
    R --> ST{"需要重发？"}
    ST -->|"state.published_revision 不同"| Y["stale = True"]
    ST -->|"snapshot.rev 内容不同"| Y
    ST -->|"publish_dir 或 snapshot_dir 不存在"| Y
    ST -->|"read_prefix_slug() 与 slug 不同"| Y
    ST -->|"全部满足且目录齐备"| N2["stale = False"]
    Y --> B["记录发布目录当前页面集合 before"]
    B --> SY1["snap.sync_into(snapshot_dir, prefix=slug)"]
    N2 --> PP
    SY1 --> SY2["snap.sync_into(publish_dir, prefix=slug, hoist=ROOT_FILES)"]
    SY2 --> PP{"stale 或 prepare？"}
    PP -->|"是"| PPC["prepare_publish() 整理站点"]
    PP -->|"否"| END["结束，不做任何写入"]
    PPC --> CH{"stale 且页面集合发生变化且有回调？"}
    CH -->|"是"| CB["on_structure_change()（重启 mint）"]
    CH -->|"否"| W
    CB --> W["写入 prefix slug、snapshot.rev、published_revision 并 save()"]
```

`stale` 判定的四个条件缺一不可，其中两个容易被忽略：

- `read_prefix_slug(s.data_dir) != slug`：文档目录被改名后 slug 变化，即使内容未变也必须重发，否则旧的无前缀布局不会被迁移；
- `not s.publish_dir.is_dir() or not s.snapshot_dir.is_dir()`：目录被手工删除后能自动重建。

`before` 只在 `stale` 且 `publish_dir` 已存在时记录，用 `_page_files()`（按 `DOC_SUFFIXES` 过滤、跳过 `.git`/`node_modules`/`.mintlify`）比较重发前后的页面集合，仅当集合真正变化时才触发回调，避免每次强制重发都重启子进程。

### `head()` 与变更检测

`head()` 只做一次 `FileSource.scan()`，返回快照的 `revision`（由文件哈希集合计算的指纹），目录不存在时返回 `None`。它不写任何文件，因此可以被调度器高频调用。

## `RunResult`：单轮结果契约

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `revision` | `str \| None` | 本轮对应的快照指纹 |
| `error` | `str \| None` | 整轮级错误（目录不存在、`run()` 抛异常） |
| `index` | `IndexReport \| None` | 索引阶段报告：`indexed` / `removed` / `failed` |
| `feishu_check` | `FeishuCheck \| None` | 飞书自检结果：`ok` / `stage` / `reason` / `space_id` |
| `feishu` | `FeishuReport \| None` | 飞书写入报告：`created` / `updated` / `archived` / `failed` |

- `ok` 是**逐级与运算**：`error is None` 且每个非 `None` 的子报告都 `ok`。任一文档建索引失败即整轮 `ok == False`，从而进入退避重试。
- `summary()` 用 `dataclasses.asdict` 把结果拍平成 JSON 可序列化字典，直接作为 `/sun/sync` 响应体与 `/sun/health` 的 `last_run` 字段；CLI 的 `sundocs.cli.describe_sync()` 就是按这个结构渲染人类可读输出的。

## 调度器（Scheduler）

### 构造参数

| 参数 | 默认值 | 作用 |
| --- | --- | --- |
| `engine` | — | 被调度对象，需要提供 `head()` 与 `run()` |
| `poll_interval` | — | `None` 表示「本地时间每天 0 点一次」，否则为轮询间隔秒数（来自 `SUNDOCS_POLL_INTERVAL_SECONDS`） |
| `clock` | `time.monotonic` | 单调时钟，用于退避计时（可注入以便测试） |
| `wall_clock` | `lambda: datetime.now().astimezone()` | 墙钟，用于计算到本地午夜的间隔（可注入以便测试） |
| `base_delay` | `5.0` | 失败退避起始秒数 |
| `max_delay` | `600.0` | 失败退避上限秒数 |

### 内部状态

| 字段 | 作用 |
| --- | --- |
| `_wake` (`threading.Event`) | 打断 `run_forever` 的休眠，用于手动触发 |
| `_forced` | 已收到手动触发请求，本轮不得因「快照未变」而跳过 |
| `_last_head` | 上一次已处理的 `revision`；初值为哨兵 `_UNSET`，保证首次 `tick()` 一定执行 |
| `_retry_at` / `_failures` | 退避的下次重试时刻与连续失败次数 |
| `last_result` | 最近一轮 `RunResult`，供健康检查与 `wait_for_run` 读取 |
| `_done` (`threading.Condition`) / `_runs` / `_running` | 「已完成轮次」计数与是否有一轮正在执行的标志 |

### `tick()`：一轮决策

```mermaid
flowchart TB
    T["tick()"] --> NOW["计算 now 与 retry_due"]
    NOW --> H["engine.head()"]
    H -->|"抛异常"| E1{"已有退避中且非触发？"}
    E1 -->|"是"| SKIP1["返回 False，等待既有退避"]
    E1 -->|"否"| E2["记录 RunResult(error=读取文档目录失败) 并按失败计数"]
    H -->|"正常"| CMP{"head 与上次相同 且 未强制 且 非重试到期？"}
    CMP -->|"是"| SKIP2["返回 False，本轮跳过"]
    CMP -->|"否"| RUN["置 _running=True, 清 _forced, 更新 _last_head"]
    RUN --> EXE["engine.run()"]
    EXE -->|"抛异常"| EX["RunResult(revision=head, error=异常信息)"]
    EXE -->|"正常"| RES["使用返回的 RunResult"]
    EX["_record()"] --> REC["_record(result)，置 _running=False"]
    RES --> REC
    REC --> DONE["_runs += 1 并 notify_all()"]
```

异常隔离是这里的核心约束：`head()` 与 `run()` 的所有异常都只被记为本轮失败（**调度线程绝不退出**），因为调度线程是后台守护线程，一旦退出整个同步能力就静默失效。

### 失败退避

`_record()` 中，成功会清零 `_failures` 与 `_retry_at`；失败按 `delay = min(base_delay * 2 ** (failures - 1), max_delay)` 递增：5 → 10 → 20 → 40 → 80 → 160 → 320 → 600 秒封顶。`next_retry_in()` 对外暴露剩余秒数，`/sun/health` 的 `next_retry_in_seconds` 即取自这里。

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Running: "快照变化 / 手动触发 / 退避到期"
    Running --> Healthy: "result.ok"
    Running --> Backoff: "result.ok 为 False"
    Healthy --> Idle: "failures=0, retry_at=None"
    Backoff --> Running: "now >= retry_at"
    Backoff --> Running: "trigger() 强制"
```

### 触发与等待：`trigger()` / `wait_for_run()`

这两个方法实现「CLI 点一下就等结果」的协作协议，全程基于 `threading.Condition`：

```mermaid
sequenceDiagram
    participant U as "sundocs sync"
    participant W as "POST /sun/sync"
    participant S as "Scheduler"
    participant E as "Engine"

    U->>W: HTTP POST（仅限本机）
    W->>S: trigger()
    S->>S: _forced = True#59; _wake.set()
    S-->>W: ticket = _runs + 1（或 +2，若已有一轮在跑）
    W->>S: wait_for_run(ticket, 120s)
    alt 调度线程已在执行一轮
        S->>E: 当前轮继续执行（不含本次改动）
        W->>S: 等下一轮，ticket 已按 +2 计
    end
    S->>E: head() 与 run()
    E-->>S: RunResult
    S->>S: _record()：_runs += 1#59; notify_all()
    S-->>W: last_result
    W-->>U: JSON summary（超时则 202 + pending）
```

要点：

- `trigger()` 返回的是**目标轮次编号**。若当前有一轮正在执行（`_running` 为真），该轮可能看不到最新改动，所以编号取 `_runs + 2`，等待者会等到下一轮；否则取 `_runs + 1`。
- `wait_for_run(target, timeout)` 在 `_runs < target` 时于 Condition 上等待，超时返回 `None`（同步仍在后台继续）。Web 层把 `None` 映射成 `202 {"pending": true}`，CLI 则提示「同步仍在进行」。
- 手动触发通过 `_forced` 绕开「快照未变则跳过」的短路，并把 `_wake` 置位以立即结束 `run_forever` 的休眠。

### 节奏控制

| 方法 | 返回 | 说明 |
| --- | --- | --- |
| `next_scheduled_in()` | 秒 | 配置了 `poll_interval` 就返回它，否则返回 `seconds_until_local_midnight(wall_clock())` |
| `next_retry_in()` | `float \| None` | 无待重试时为 `None` |
| `sleep_for()` | 秒 | `min(定期间隔, 下次重试)`，退避优先 |
| `run_forever(stop)` | — | `while not stop.is_set()`：`tick()` → `_wake.wait(sleep_for())` → `_wake.clear()` |

`seconds_until_local_midnight()` 是模块级函数，除调度器自身外也被 `sundocs.web` 复用（`/sun/health` 的 `next_sync_in_seconds`），保证「默认每天 0 点同步」的展示与实际行为一致。`now` 无时区信息时按本机本地时间理解。

## 数据流与持久化

单轮同步会写入以下位置，全部位于 `settings.data_dir`：

| 位置 | 写入者 | 用途 |
| --- | --- | --- |
| `snapshot/` | `Snapshot.sync_into(prefix=slug)` | 已发布的文档内容，供站点内容接口、问答与 MCP 只读使用 |
| `publish/` | `Snapshot.sync_into(prefix=slug, hoist=ROOT_FILES)` + `prepare_publish()` | mint 直接服务的站点目录 |
| `snapshot.rev` | `_publish()` | 最近一次**已发布**的 revision，用于跨进程判断是否需要重发 |
| `state.json` | `StateStore.save()` | `published_revision`、`synced_revision` 与飞书节点映射 |
| `index.sqlite` | `Index.sync()` | 分块与向量索引 |
| 前缀文件（`write_prefix_slug()` 写入 `data_dir`） | `_publish()` | 当前知识库 URL 前缀；与目录改名后的新 slug 不一致时触发重发 |

```mermaid
flowchart LR
    REPO["文档仓库 SUNDOCS_REPO_PATH"] -->|"FileSource.scan()"| SNAP["Snapshot (files + revision)"]
    SNAP -->|"sync_into(snapshot_dir)"| SD["data/snapshot"]
    SNAP -->|"sync_into(publish_dir)"| PD["data/publish"]
    PD -->|"prepare_publish()"| SITE["可服务站点"]
    SNAP -->|"DocSet.from_blobs().prefixed(slug)"| IDX["Index.sync()"]
    SNAP -->|"DocSet.from_blobs()"| FS["sync_feishu()"]
    IDX --> SQL[("index.sqlite")]
    FS --> REMOTE["飞书知识库"]
    SNAP --> REV["snapshot.rev / state.json"]
```

一致性说明：`Revision`（`Snapshot.revision`）是贯穿三份副本的唯一版本标识；`state.synced_revision` 表示索引已对齐的版本，`state.published_revision` 表示已发布目录对齐的版本。两者不一定同时前进——发布成功但索引失败的轮次，下次运行会因 `head != _last_head`（或退避到期）重新进入。

## 错误处理与容错

| 场景 | 行为 |
| --- | --- |
| 文档目录不存在 | `prepare_for_serve()` 返回 `False`，CLI 中止启动；`run()` 返回 `RunResult(error=...)` |
| `head()` 抛异常 | 记为本轮失败，进入退避；不退出调度线程 |
| `run()` 抛异常 | 包装为 `RunResult(revision=head, error=...)`，进入退避 |
| 单篇文档建索引失败（如 embedding 接口报错） | `IndexReport.failed` 记录，整轮 `ok == False`，触发退避重试；其余文档正常入库 |
| 飞书自检失败 | 跳过整轮飞书同步（`feishu` 为 `None`），索引结果仍然有效 |
| 飞书单节点失败 | 记录到 `FeishuReport.failed`，其下级节点标记为「上级节点同步失败」并阻断，其余节点继续 |
| `on_structure_change` 抛异常 | 被 `log.exception` 吞掉，不影响本轮结果的提交 |
| 各阶段通用 | 所有异常只写日志与 `RunResult`，不放逸到调度循环 |

## 维护与扩展要点

1. **新增同步阶段**：在 `Engine.run()` 中追加一段，先写一个带 `ok` 属性与 `asdict` 可序列化的报告 dataclass，再在 `RunResult` 上加字段并同步更新 `ok` 与 `summary()`；`sundocs.cli.describe_sync()` 需要相应增加渲染分支。
2. **影响页面集合的变化**：若新增的阶段会改动发布目录里的页面文件，请复用 `_page_files()` 对比再决定是否触发 `on_structure_change`，避免子进程被无谓重启。
3. **可测试性**：`Scheduler` 的 `clock` / `wall_clock` 已可注入，`Engine` 的五个依赖也全部外部传入；测试时用假 `FileSource` 与假 `Index` 即可覆盖 `stale` 判定、退避步进、`trigger()`/`wait_for_run()` 的票据语义（含「已有一轮在跑」的分支）。
4. **不要缩短 `SYNC_WAIT_SECONDS`**：Web 层等待上限（120 秒）与 CLI 的 `SYNC_TIMEOUT`（150 秒）是成对的，改动需两侧同时调整。
5. **线程安全**：`last_result` 的读写、`_runs`/`_running` 的变更都在 `_done` 锁内或紧随 `_record` 完成；新增共享状态请沿用同一把锁。

## 相关模块

- [core_runtime.md](../core_runtime.md)：运行时总览与 `Runtime` 装配
- [core_runtime_configuration.md](core_runtime_configuration.md)：`Settings` 中 `repo_path`、`poll_interval`、`data_dir` 等配置来源
- [core_runtime_process_supervision.md](core_runtime_process_supervision.md)：`Supervisor.restart("mint")` 的实现
- [core_runtime_lifecycle.md](core_runtime_lifecycle.md)：生命周期日志与心跳
- [docs_processing.md](../docs_processing.md)：`FileSource`、`Snapshot`、`DocSet`、`Index`、`prepare_publish()` 的细节
- [feishu_integration.md](../../external_interfaces_and_integrations/feishu_integration.md)：`self_check()` 与 `sync_feishu()`
- [web_publishing.md](../../external_interfaces_and_integrations/web_publishing.md)：`/sun/sync`、`/sun/health` 接口与站点服务

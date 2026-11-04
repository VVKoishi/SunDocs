# 核心引擎与文档处理（core_engine_and_document_processing）

本模块是 SunDocs 的“主干”：它把一个普通文档目录变成一台持续在线的局域网文档站，涵盖**进程骨架与编排**（`core_runtime`）和**内容处理与检索**（`docs_processing`）两部分。它不实现 HTTP 路由、AI 问答与飞书接口等对外能力，而是把配置、同步流水线、子进程监管与文档采集、索引、发布加工组合起来，供上层接口调用。

模块的核心约束是**分层与单向依赖**：运行时层负责“何时做”，文档处理层负责“做什么”。运行时层调用文档处理层，文档处理层不反向依赖运行时层和上层接口。

## 模块定位

| 关注点 | 归属 |
| --- | --- |
| 配置装载与校验、运行时对象图装配 | `core_runtime`（配置与装配） |
| 变更检测、同步编排、失败退避重试 | `core_runtime`（同步引擎） |
| Caddy / mint 子进程拉起、巡检、定向重启 | `core_runtime`（进程监管） |
| 启动/退出时间线、心跳、`ensure` 自愈 | `core_runtime`（生命周期） |
| 目录扫描、内容指纹、发布副本镜像 | `docs_processing`（采集） |
| 文档清单、路径安全、分块、混合检索 | `docs_processing`（模型与检索） |
| 只读知识视图（供 AI 与 MCP 读文件） | `docs_processing`（知识视图） |
| 标题补全、站内链接改前缀、`navigation` 生成 | `docs_processing`（发布加工） |

## 架构总览

```mermaid
flowchart TD
    U["用户 / 计划任务 schtasks"] --> RT["cli.Runtime / config.Settings"]
    subgraph CORE["core_runtime：进程骨架与编排"]
        RT --> ENG["engine.Engine 同步编排"]
        RT --> SCH["scheduler.Scheduler 触发与退避"]
        RT --> SUP["supervisor.Supervisor 子进程监管"]
        RT --> LC["lifecycle.Lifecycle 时间线与心跳"]
    end
    subgraph DOCS["docs_processing：内容处理与检索"]
        FS["FileSource / Snapshot 采集与指纹"]
        DS["DocSet 文档清单与路径解析"]
        IDX["Index 关键词 + 向量 + 重排"]
        KB["KnowledgeBase 只读文件视图"]
        PUB["发布加工 titles / links / navigation"]
        FS --> DS
        DS --> IDX
        FS --> KB
        DS --> PUB
    end
    ENG --> FS
    ENG --> IDX
    ENG --> PUB
    SCH --> ENG
    SUP --> CADDY["caddy.exe 对外站点端口"]
    SUP --> MINT["mint dev 内部端口"]
    RT --> WEB["HTTP / MCP / AI / 飞书上层接口"]
    WEB --> IDX
    WEB --> KB
```

要点：

- **编排与内容分离**：`Engine` 只决定“扫一次、发一次、建一次索引、同步一次飞书”，具体的扫描、切分、检索、改写全部由 `docs_processing` 完成。
- **共享文档契约**：`DocSet` 的 `path -> 摘要` 字典是索引、飞书同步与发布加工的共同输入，“哪些页面算数”只有一处定义。
- **进程与站点解耦**：uvicorn 只监听本机内部端口，局域网访问由 Caddy 反代，`mint` 固定在内网端口且不对外放行。
- **只改副本**：所有加工（标题、链接、导航）只作用于发布副本，源文档目录始终不被修改。

## 一次同步的流转

```mermaid
flowchart LR
    TICK["Scheduler.tick 轮询变更指纹"] --> HEAD["Engine.head 取 revision"]
    HEAD -->|指纹未变且无触发| SKIP["本轮跳过"]
    HEAD -->|指纹变化 / 触发 / 重试到期| RUN["Engine.run"]
    RUN --> SNAP["Snapshot 文件摘要 + revision"]
    SNAP --> PUBLISH["写入 snapshot/ 与 publish/"]
    PUBLISH -->|页面集合变化| RESTART["restart mint"]
    SNAP --> INDEX["Index.sync 增量建索引"]
    INDEX --> STATE["StateStore 记录 synced_revision"]
    INDEX --> FEISHU["飞书同步（已启用时）"]
    INDEX --> RESULT["RunResult 结构化结果"]
    RESULT -->|成功| RESET["清零失败计数"]
    RESULT -->|失败| BACKOFF["指数退避后重试"]
```

调度器每秒巡检一次，只有指纹变化、被显式触发或退避到期才真正跑一轮；无论扫描、发布、索引还是飞书出错，都会变成结构化的 `RunResult` 并退避重试，进程本身不退出。

## 子模块文档

| 子模块 | 覆盖内容 |
| --- | --- |
| [core_runtime](core_engine_and_document_processing/core_runtime.md) | 进程骨架层：配置、运行时对象图、同步引擎与调度器、Caddy / mint 子进程监管、生命周期与 `ensure` 自愈机制，以及命令行命令面。其内部再细分为 `core_runtime_configuration`、`core_runtime_sync_engine`、`core_runtime_process_supervision`、`core_runtime_lifecycle` 四个子模块。 |
| [docs_processing](core_engine_and_document_processing/docs_processing.md) | 内容处理层：`FileSource` 扫描与内容指纹、`DocSet` 清单与路径安全、`chunk_markdown` 分段、`Index` 增量同步与混合检索、`KnowledgeBase` 只读视图，以及发布期的标题补全、链接改写与 `navigation` 生成。 |

## 相关模块

- 对外接口（HTTP 路由、MCP 端点、AI 问答、分享短链）与集成（飞书节点同步）由 `external_interfaces_and_integrations` 一组模块提供，它们消费本模块产出的 `Index`、`KnowledgeBase`、`DocSet` 与 `RunResult`。
- 配置项（文档目录、嵌入/重排模型、端口与轮询周期）的加载与校验规则见 [core_runtime](core_engine_and_document_processing/core_runtime.md) 的配置子模块。
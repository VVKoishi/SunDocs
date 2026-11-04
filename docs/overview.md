# SunDocs 仓库概览

SunDocs 把一个普通的 Markdown 文档目录，变成一台持续在线的局域网文档站：它定时扫描并发布文档副本，构建关键词 + 向量 + 重排的混合索引，对外提供文档浏览、AI 问答、只读 MCP 工具与分享短链，并把内容增量镜像到飞书知识空间。

仓库在结构上分为两大关注面：`core_engine_and_document_processing` 是“主干”，负责进程骨架、同步编排与文档加工；`external_interfaces_and_integrations` 是“出口”，负责把运行时的产物包装成 HTTP 站点、模型能力与第三方同步。两者之间是单向依赖：运行时调用文档处理，接口层消费运行时产物，处理层不反向依赖上层。

## 端到端架构

```mermaid
flowchart TD
    USER["局域网用户 / 浏览器"] --> CADDY["Caddy 网关<br/>site_port"]
    MCPC["MCP 客户端<br/>Cursor / Claude Code"] --> CADDY
    TASK["定时任务 / 手动触发"] --> SCHED["Scheduler 触发与退避"]

    subgraph CORE["core_engine_and_document_processing"]
        RT["core_runtime<br/>配置 / 生命周期 / 子进程监管"]
        ENG["Engine 同步编排"]
        SNAP["Snapshot / DocSet<br/>扫描、指纹、清单"]
        IDX["Index<br/>关键词 + 向量 + 重排"]
        KB["KnowledgeBase<br/>只读文件视图"]
        PUB["发布加工<br/>标题 / 链接 / navigation"]
        SCHED --> ENG
        RT --> ENG
        ENG --> SNAP
        SNAP --> PUB
        SNAP --> IDX
        SNAP --> KB
    end

    subgraph EXT["external_interfaces_and_integrations"]
        WEB["web_publishing<br/>发布流水线 + 路由 + 短链"]
        AI["ai_services<br/>问答 / 搜索 / MCP 工具"]
        FEISHU["feishu_integration<br/>Wiki + Docx 增量镜像"]
    end

    CADDY --> WEB
    WEB --> AI
    PUB --> WEB
    IDX --> AI
    KB --> AI
    RT --> WEB
    ENG -->|"每轮同步"| FEISHU
    WEB --> MINT["mint dev<br/>内部端口"]
    AI --> GW["OpenAI 兼容模型网关"]
    FEISHU --> FEISHUAPI["飞书开放平台"]

    FEISHU --> RESULT["RunResult"]
    IDX --> RESULT
    RESULT --> SCHED
```

整体链路可以概括为四步：`core_runtime` 装配配置与进程图，调度器按指纹变化触发一轮同步；`Engine` 用 `Snapshot` 采集文件摘要并写入发布副本，交给 `Index` 增量建索引、交给 `feishu_integration` 镜像节点；`web_publishing` 把副本渲染成站点，并通过 Caddy 将文档页面、`/sun/*` 接口、`/mcp` 端点与 `/s/*` 短链收敛到同一个 `site_port`；`ai_services` 在收到请求时读取 `Index` 与 `KnowledgeBase`，调用模型网关完成问答与检索。任何一环失败都会形成结构化 `RunResult` 并触发调度器指数退避，进程本身不退出。

## 请求侧分流

```mermaid
flowchart LR
    REQ["请求 http://主机:site_port"] --> SYNC{"/sun/sync*"}
    SYNC -- 是 --> DENY["403：同步仅限本机触发"]
    SYNC -- 否 --> EXT{"/sun/* 或 /mcp* 或 /s/*"}
    EXT -- 是 --> APP["Starlette<br/>127.0.0.1:internal_port"]
    EXT -- 否 --> RAW{"以 .md 结尾"}
    RAW -- 是 --> REWRITE["改写为 /sun/raw/… 后反代"]
    RAW -- 否 --> MINT["mint dev<br/>[::1]:mint_port"]
    REWRITE --> APP
    APP --> CHAT["/sun/chat/api 流式问答"]
    APP --> TOOLS["MCP 只读工具"]
    APP --> SHARE["/sun/share、/s/{code} 短链"]
```

对外只有 `site_port` 一个入口，`internal_port` 与 `mint_port` 均绑定回环地址；流式代理关闭了缓冲，保证回答逐字返回。

## 核心模块文档

| 模块 | 覆盖内容 |
| --- | --- |
| [core_engine_and_document_processing](core_engine_and_document_processing.md) | 主干层：配置装载与运行时装配、变更检测与同步编排、Caddy / mint 子进程监管、启动退出时间线与自愈；以及目录扫描、内容指纹、`DocSet` 清单、分块与混合检索、发布期标题补全与导航生成。 |
| [external_interfaces_and_integrations](external_interfaces_and_integrations.md) | 出口层：文档站发布与 Caddy 渲染、`/sun/*` 接口与分享短链、流式问答与只读 MCP 工具，以及飞书知识空间的增量同步与自检。 |

子模块细分文档：

- 运行时：[core_runtime](core_engine_and_document_processing/core_runtime.md)，其中再分为 [core_runtime_configuration](core_engine_and_document_processing/core_runtime/core_runtime_configuration.md)、[core_runtime_sync_engine](core_engine_and_document_processing/core_runtime/core_runtime_sync_engine.md)、[core_runtime_process_supervision](core_engine_and_document_processing/core_runtime/core_runtime_process_supervision.md)、[core_runtime_lifecycle](core_engine_and_document_processing/core_runtime/core_runtime_lifecycle.md)
- 文档处理：[docs_processing](core_engine_and_document_processing/docs_processing.md)
- 对外能力：[web_publishing](external_interfaces_and_integrations/web_publishing.md)、[ai_services](external_interfaces_and_integrations/ai_services.md)、[feishu_integration](external_interfaces_and_integrations/feishu_integration.md)

## 关键共性约束

- **配置统一注入**：端口、模型与飞书参数全部来自 `sundocs.env` 或同名环境变量，经 `Settings` 校验后注入，非法值在加载期即报错。
- **未配置即降级**：缺少对话模型时问答接口返回 503 而搜索与 MCP 继续可用；缺少嵌入模型时检索退化为纯关键词模式并在 `warning` 中告知。
- **只改副本、对外只读**：标题、链接与导航改写只作用于 `data/publish` 副本，源文档目录不被修改；问答、搜索与 MCP 工具不写入任何文档。
- **单一出网点**：只有 `LLMClient` 访问模型网关、只有 `FeishuClient` 访问飞书开放平台，二者均支持注入 transport 以便离线测试。
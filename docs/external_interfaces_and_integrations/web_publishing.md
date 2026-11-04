# Web 发布与站点服务（web_publishing）

`web_publishing` 负责把「本机的一个文档目录」变成一个可访问的局域网文档站：它把 Markdown/MDX 复制到发布目录并就地加工成 Mintlify 能直接渲染的站点，注入 SunDocs 的页面组件与品牌，用 Caddy 把「文档页面、SunDocs HTTP 接口、MCP 端点、分享短链」收敛到同一个端口上，并提供 `/sun/*` 这套给页面组件和命令行使用的 HTTP 接口。

本页覆盖以下核心组件：

| 文件 | 核心组件 | 职责 |
| --- | --- | --- |
| `sundocs/publish.py` | `prepare_publish` | 发布流水线编排：资源注入 → 标题修补 → 链接改写 → 导航生成 → 品牌统一 |
| `sundocs/widget.py` | `_install`（`install_loader` / `install_assets` / `static_dir`） | 把 `sun-loader.js`、`sun-style.css`、`sun-favicon.svg` 幂等写入发布目录 |
| `sundocs/branding.py` | `apply_branding` | 固定站点名 `SunDocs` 与 favicon，删除文档仓库自带的 `logo` |
| `sundocs/caddy.py` | `render_caddyfile` | 生成 `data/Caddyfile`：反向代理、Markdown 改写、短链与 `/sun/sync` 拦截 |
| `sundocs/web.py` | `NoCacheStaticFiles`（及 `create_app`） | Starlette 应用与全部 HTTP 路由，静态资源禁用缓存 |
| `sundocs/share.py` | `Link`、`LinkStore` | 中文长地址 ↔ 7 位短码的 SQLite 存储与解析 |

## 模块定位

SunDocs 的站点由两个进程组成：`mint dev`（Mintlify CLI，实际渲染文档页面）和内置的 Starlette 应用（`uvicorn` 监听 `internal_port`）。Caddy 是最外层入口，监听 `site_port`，按路径把请求分流给这两个进程。`web_publishing` 既包含「把文档整理成站点」的发布流水线，也包含「把请求正确送达」的路由与接口层。

```mermaid
flowchart TB
    subgraph core["core_engine_and_document_processing"]
        ENG["Engine"]
        SCH["Scheduler"]
        SNAP["Snapshot / DocSet"]
        CFG["Settings"]
        CLI["cli.start"]
    end
    subgraph webpub["web_publishing"]
        PUB["publish.prepare_publish"]
        WGT["widget._install"]
        TIT["titles.ensure_titles"]
        LNK["links.rewrite_doc_links"]
        NAV["navigation.apply_navigation"]
        BRD["branding.apply_branding"]
        CAD["caddy.render_caddyfile"]
        APP["web.create_app"]
        SHR["share.LinkStore"]
    end
    subgraph others["其他外部集成模块"]
        CHAT["chat / llm"]
        MCP["mcp_server"]
        FS["feishu_integration"]
    end
    CADDY["caddy 进程"]
    MINT["mint dev 进程"]
    BROWSER["浏览器"]

    ENG --> PUB
    PUB --> WGT
    PUB --> TIT
    PUB --> LNK
    PUB --> NAV
    PUB --> BRD
    CLI --> CAD
    CFG --> CAD
    CFG --> APP
    SNAP --> PUB
    APP --> SHR
    APP --> CHAT
    APP --> MCP
    ENG -.-> FS
    CADDY --> MINT
    CADDY --> APP
    BROWSER --> CADDY
    SCH --> ENG
```

上游数据（快照、文档集合、索引）与配置由 [核心引擎与文档处理](../core_engine_and_document_processing.md) 及其子模块提供，其中发布目录的写入逻辑见 [docs_processing](../core_engine_and_document_processing/docs_processing.md)，端口等配置项见 [core_runtime_configuration](../core_engine_and_document_processing/core_runtime/core_runtime_configuration.md)。接口背后的问答与 MCP 能力属于 [ai_services](ai_services.md)，本页只说明它们如何被挂到路由上。

## 发布流水线：prepare_publish

`prepare_publish(publish_dir, doc_paths, root_name, path_prefix="")` 是发布阶段唯一的编排函数，由 `Engine._publish` 在快照落盘之后调用。它只修改 `data/publish` 里的副本，从不改动文档仓库的原文件，并且**每一步都可重复执行**（幂等），因此内容未变化时再次执行几乎不产生副作用。

```mermaid
flowchart TD
    S1["Snapshot.sync_into<br/>写入 publish_dir，根文件 hoist"] --> S2["install_loader<br/>写入 sun-loader.js"]
    S2 --> S3["install_assets<br/>写入 sun-style.css 与 sun-favicon.svg"]
    S3 --> S4["ensure_titles<br/>补 frontmatter title"]
    S4 --> S5["hide_duplicate_headings<br/>删除与文件名重复的首行标题"]
    S5 --> S6["rewrite_doc_links<br/>站内绝对链接加 slug 前缀"]
    S6 --> S7["apply_navigation<br/>按 sundocs.tabs 生成 navigation"]
    S7 --> S8["apply_branding<br/>固定 name 与 favicon，删除 logo"]
    S8 --> S9["删除过期的 sun-urls.js"]
```

关键约定：

- **目录布局**：页面文件实际落在 `publish_dir/<path_prefix>/` 下（`path_prefix` 即文档仓库文件夹名对应的 URL slug），但 `docs.json`、`sun-loader.js`、`sun-style.css`、`sun-favicon.svg` 这几个 `ROOT_FILES` 由 `Snapshot.sync_into(hoist=...)` 提到发布目录根部——Mintlify 只读根上的 `docs.json`，也只自动加载根上的 `.js` / `.css`。slug 的生成规则见 `library.library_names`。
- **只记警告不抛异常**：`apply_navigation`、`apply_branding` 遇到 `docs.json` 缺失、不是 JSON、`sundocs.tabs` 格式错误等问题时，只往 `data/logs/sundocs.log` 写警告并保留原有 `navigation` / `docs.json`，发布流程继续。
- **内容对比后再写**：`widget._install` 会先比较目标文件字节，内容相同就不写，避免触发 `mint dev` 无谓的重新构建。
- **清理历史产物**：早期版本的 `sun-urls.js` 会被主动删除，防止旧文件被 Mintlify 自动加载。

### 资源注入与页面组件

`widget.py` 把 `sundocs/static/` 下的三份资源复制到发布目录根部：

| 常量 | 文件名 | 作用 |
| --- | --- | --- |
| `LOADER_NAME` | `sun-loader.js` | Mintlify 自动加载的入口脚本：按需注入 `/sun/static/widget/sun-widget.js`，为非安全上下文补 `navigator.clipboard` / `ClipboardItem` 兜底，并生成正文右侧目录的折叠按钮 |
| `STYLE_NAME` | `sun-style.css` | 全局样式：中文字体、左侧导航单行省略、分组折叠样式、回答来源高亮动画等 |
| `FAVICON_NAME` | `sun-favicon.svg` | 标签页图标，由发布后的 `docs.json` 的 `favicon` 指向 `/<FAVICON_NAME>` |

`static_dir()` 通过 `importlib.resources` 定位包内 `static` 目录，因此打包安装后依然可用（见 `pyproject.toml` 的 `package-data`）。前端源码位于仓库 `web/`，构建产物提交在 `sundocs/static/widget/`，通过 `/sun/static/` 提供。

### 标题与链接修补

- `ensure_titles`：给缺少 `title` 的页面写入以文件名（去掉 `.md` / `.mdx`）为内容的 frontmatter `title`，避免 Mintlify 把文件名美化成「2026 10 13 widget item」这类带空格的标题；已有 `title` 或前言无法解析时跳过。
- `hide_duplicate_headings`：当正文第一行标题与文件名相同时删除这一行，避免页头与正文重复。
- `rewrite_doc_links`：`path_prefix`（slug）非空时，把发布副本里指向本知识库页面的绝对链接（`/xxx.md`、`/xxx`、`/xxx/index`）改写成 `/<slug>/xxx`；已经带前缀的链接、代码块内的内容、`//host` 形式都不动。

### 导航生成与站点品牌

`apply_navigation` 读取 `docs.json` 中的 `sundocs.tabs`（每项是文件夹路径或 `{path, name}`），按目录树生成 `navigation.tabs` 并**覆盖**手写的那份，随后从发布产物中移除 `sundocs` 字段。生成时页面路径会加上 slug 前缀，分组名称保持原样；文件夹不存在、没有页面或配置非法时只记警告。

`apply_branding` 把发布后的 `docs.json` 固定为：

- `name` = `SunDocs`（站点名称归属 SunDocs，而不是被接入的某个文档仓库）；
- `favicon` = `/<FAVICON_NAME>`；
- 删除 `logo` —— 左上角没有 logo 时 Mintlify 只显示 `name` 文本。

内容未变化（且原文件无 BOM）时不重写文件；写入失败返回一条警告而不抛异常。

## 请求入口：Caddy 反向代理

`render_caddyfile(settings)` 在 `cli.start` 里被渲染到 `data/Caddyfile`，由 `processes.build_specs` 生成的 `caddy` 进程以 `caddy run --config data/Caddyfile --adapter caddyfile` 加载。生成的内容中 `admin off` 关闭管理接口，整个站点挂在 `http://:<site_port>` 上。

```mermaid
flowchart TD
    REQ["请求 http://主机:site_port"] --> SYNC{"匹配 /sun/sync*"}
    SYNC -- 是 --> DENY["respond 403"]
    SYNC -- 否 --> MCPP{"匹配 /mcp*"}
    MCPP -- 是 --> SUNDOCS["reverse_proxy 127.0.0.1:internal_port"]
    MCPP -- 否 --> SUN{"匹配 /sun/*"}
    SUN -- 是 --> SUNDOCS
    SUN -- 否 --> MD{"以 .md 结尾的路径"}
    MD -- 是 --> RAW["rewrite 为 /sun/raw 后反代 sundocs"]
    MD -- 否 --> SHARE{"匹配 /s/*"}
    SHARE -- 是 --> SUNDOCS
    SHARE -- 否 --> MINT["reverse_proxy [::1]:mint_port"]
```

要点：

- `/sun/sync*` 在边缘直接 `403`，同步接口只能从本机触发（`web.sync` 里还会再校验一次来源）。
- `/mcp*` 与 `/sun/*` 都带 `flush_interval -1`，保证 SSE 流式回答不会被代理缓冲。
- 形如 `/<页面>.md` 的请求被 `rewrite` 成 `/sun/raw/<页面>.md` 再交给 Starlette，于是「复制本页」这类直接取 Markdown 的路径可用。
- 其余请求全部落到 `mint dev`。注意 mint 使用 `[::1]:mint_port`：新版 `mint dev` 只监听 IPv6 回环，代理到 `127.0.0.1` 会得到 502。

## HTTP 接口：create_app

`create_app(settings, store, index, scheduler, mcp, chat_client=None, supervisor=None, links=None)` 组装出 Starlette 应用，由 `uvicorn` 在 `127.0.0.1:internal_port` 上提供。所有可能阻塞的操作（读文件、查索引、等同步、查短码）都通过 `anyio.to_thread.run_sync` 丢到线程池，避免阻塞事件循环。

| 路径 | 方法 | 说明 |
| --- | --- | --- |
| `/sun/health` | GET | 运行状态：文档目录、同步计划、已发布/已同步版本、索引统计与模式、LLM 配置状态、最近一次运行摘要、下次重试、飞书自检、子进程状态 |
| `/sun/source?path=` | GET | 以 `text/markdown` 返回某站点路径对应的源码；找不到返回 404「没有这份文档」 |
| `/sun/raw/{path}` | GET | 同上，但要求路径以 `.md` 结尾，去掉后缀再解析 |
| `/sun/sync` | POST | 触发一次同步并等待完成；**仅本机** |
| `/sun/search?q=&limit=` | GET | 本地索引检索，返回带 `url` 的命中；索引异常返回 503 |
| `/sun/share` | POST | 登记分享短码，返回 `{code, url, path}` |
| `/s/{code}` | GET | 短码入口，302 跳到真实地址；无效短码返回 404 HTML |
| `/sun/nav` | GET | 顶部标签页悬浮目录数据，来自发布后的 `docs.json` |
| `/sun/suggest?path=` | GET | 按当前文档生成三个建议问题（需配置 LLM，按文档版本缓存） |
| `/sun/docs?q=&limit=` | GET | 列出/搜索可选引用文档，供输入框 `+` 的引用列表使用 |
| `/sun/chat` | GET | 独立问答页，内容取自 `static/chat.html` |
| `/sun/chat/api` | POST | 流式问答（SSE），返回 `text/event-stream` |
| `/sun/static` | Mount | 静态资源，`NoCacheStaticFiles` 强制 `Cache-Control: no-cache` |
| `/` | Mount | MCP 的 streamable HTTP 应用，`lifespan` 中运行 `session_manager` |

### 同步接口的等待与降级

```mermaid
sequenceDiagram
    participant CLI as sundocs sync
    participant C as caddy
    participant W as web.sync
    participant S as Scheduler
    participant E as Engine
    CLI->>C: POST /sun/sync
    Note over C: 来自外部的请求在 Caddy 处已被 403
    C->>W: 反代到 127.0.0.1:internal_port
    W->>W: 校验 client.host 属于 LOCAL_HOSTS 且无 x-forwarded-for
    W->>S: trigger() 返回目标轮次 ticket
    S->>E: run() 发布并建索引
    W->>S: wait_for_run(ticket, 120 秒)
    S-->>W: RunResult 或 None
    W-->>CLI: 200 结果摘要 或 202 pending
```

如果已有同步在跑，`Scheduler.trigger` 会把目标轮次顺延，因为当前这一轮可能看不到最新改动。等待超过 `SYNC_WAIT_SECONDS`（120 秒）时返回 `202 {"pending": true}`，同步在后台继续。

### 问答与建议

`/sun/chat/api` 在调用 LLM 之前完成全部本地准备工作：解析当前页面、解析被引用文档（最多 20 个候选，去重后截到 `MAX_REFS`）、按「引用文档 → 当前页面 → 检索结果」的顺序收集片段并去重，再从索引里取引用文档标题。随后以 `answer_stream` 输出 SSE 事件（`sources`、`delta`、`tool`、`usage`、`done`、`error`）。`channel == "search"` 时使用 `llm_search_reasoning`，否则使用 `llm_assistant_reasoning`。未配置 LLM 时返回 503，并在消息里列出缺失的环境变量名。

`/sun/suggest` 以 `(published_revision, 解析后的文档路径)` 为缓存键，最多保留 200 条；生成失败时返回空列表和错误信息，不阻塞页面。检索、流式回答与工具调用的具体实现见 [ai_services](ai_services.md)。

## 分享短链：share

`share.py` 提供「把带中文的长地址存成一个短码，别人访问短码时跳回真实地址」的能力：短码只做跳转，不改地址栏里的原地址，也不影响站内路由。存储是 `data/links.sqlite`，由 `cli.build_runtime` 创建 `LinkStore` 后注入 `create_app`。

```mermaid
sequenceDiagram
    participant U as 浏览器
    participant C as caddy
    participant W as web
    participant L as LinkStore
    U->>C: POST /sun/share {"path": "/docs/中文页#锚点"}
    C->>W: reverse_proxy 127.0.0.1:internal_port
    W->>W: normalize_target(path)
    W->>L: create(path)
    L->>L: 按 path 查表，命中即复用
    L-->>W: Link(code, path, created, hits)
    W-->>U: {"code", "url", "path"}
    U->>C: GET /s/{code}
    C->>W: reverse_proxy
    W->>L: resolve(code)
    L-->>W: 真实路径，hits 加 1
    W-->>U: 302 到真实地址
```

设计要点：

- **表结构**：`links(code PRIMARY KEY, path, created, hits)`，`path` 上有按 `created` 排序的查询，保证同一地址重复分享时复用最早的那条短码。
- **短码字母表**：`ALPHABET` 去掉了 `0/O/1/l/I` 等易混字符，长度 `CODE_LENGTH = 7`，用 `secrets.choice` 生成并在库内查重。
- **只接受本站路径**：`normalize_target` 会把绝对地址裁成「路径 + 查询串」，强制以 `/` 开头，并拒绝包含换行、`..` 或 `//host`（协议相对地址）的输入，防止开放重定向。
- **并发安全**：`sqlite3.connect(check_same_thread=False)` 加 `threading.Lock`，写操作使用 `with self._conn` 事务；`resolve` 对超长（>64）或不存在的短码直接返回 `None`。
- **锚点不落库**：`/s/<code>#xxx` 的锚点由浏览器保留并拼在跳转后的地址上，所以存储的 `path` 不含锚点。

## 配置与运行

与本模块相关的配置项（完整清单与校验规则见 [core_runtime_configuration](../core_engine_and_document_processing/core_runtime/core_runtime_configuration.md)）：

| 配置 | 默认值 | 用途 |
| --- | --- | --- |
| `SUNDOCS_SITE_PORT` | `80` | Caddy 对外监听端口（局域网入口） |
| `SUNDOCS_INTERNAL_PORT` | `19731` | Starlette 应用端口，同时是 Caddy 的 `/sun/*`、`/mcp*`、`/s/*` 上游 |
| `SUNDOCS_MINT_PORT` | `19732` | `mint dev` 端口，不对局域网放行 |
| `SUNDOCS_LAN_HOST` | 自动探测 | 启动时打印的局域网地址 |
| `SUNDOCS_POLL_INTERVAL_SECONDS` | 空（每日 0 点） | 同步节奏，影响 `/sun/health` 的 `sync_schedule` |
| `LLM_*` / `EMBEDDING_*` / `RERANK_*` | 见配置页 | 决定 `chat_configured` 等健康字段与 `/sun/chat/api` 的可用性 |

运行时产物都在 `data/` 下：`publish/`（站点副本）、`snapshot/`（只读快照，问答与 MCP 读取）、`Caddyfile`、`links.sqlite`、`logs/`。

运维要点：

- **结构变化会重启 mint**：`Engine.on_structure_change` 在页面新增/删除/重命名后调用 `supervisor.restart("mint")`，因为 mint 在 Windows 上对这类变化的热更新会写出反斜杠路径，导致导航选中态丢失；只改正文不会重启。
- **发布目录是唯一可写副本**：所有改写都发生在 `data/publish`，文档仓库保持原样；删除页面时 `Snapshot.sync_into` 会清理多余文件与空目录。
- **健康检查**：`curl http://127.0.0.1:19731/sun/health` 可看到 `published_revision` 与 `synced_revision` 是否一致、索引篇数、子进程状态与飞书自检结果。
- **短链清理**：`links.sqlite` 只增不减，如需清理可停服务后直接删除该文件（短码会全部失效）。
- **禁止暴露内部端口**：只放行 `site_port`；`internal_port`、`mint_port` 均为回环地址，且 `/sun/sync` 在 Caddy 与 Starlette 两层都被限制为本机调用。

## 与其他模块的边界

- 快照、文档集合、忽略规则、发布目录的写入由 [docs_processing](../core_engine_and_document_processing/docs_processing.md) 负责，本模块只消费 `DocSet.docs` 与 `Snapshot`。
- 同步的触发节奏、失败重试与 `RunResult` 由 [core_runtime_sync_engine](../core_engine_and_document_processing/core_runtime/core_runtime_sync_engine.md) 与 [core_runtime](../core_engine_and_document_processing/core_runtime.md) 提供。
- 检索、问答、MCP 端点的实现属于 [ai_services](ai_services.md)；本模块只提供路由、SSE 包装与来自发布快照的只读视图。
- 站点状态（`published_revision` 等）存放于 `state.json`，写入方与飞书同步共用，见 [feishu_integration](feishu_integration.md)。

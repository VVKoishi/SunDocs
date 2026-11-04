# 核心运行时配置（core_runtime_configuration）

本页说明 SunDocs 核心运行时的**配置层**：如何从 `sundocs.env` 与进程环境变量读出可信的配置对象 `Settings`，如何在启动时用这份配置装配出 `Runtime`（运行时依赖容器），以及每个配置项最终被哪个组件消费。配置层是整个运行时唯一的"输入口"，它决定了文档目录、监听端口、模型服务与飞书集成的可用性。

- 核心代码：`sundocs/config.py`（`ConfigError`、`Settings`、`load_settings`）、`sundocs/cli.py`（`Runtime`、`build_runtime`，以及所有以 `Settings` 为参数的子命令入口）。
- 相关页面：[核心运行时](../core_runtime.md)、[同步引擎](core_runtime_sync_engine.md)、[生命周期与进程守护](core_runtime_lifecycle.md)、[子进程监管](core_runtime_process_supervision.md)、[文档处理](../docs_processing.md)、[外部接口与集成](../../external_interfaces_and_integrations.md)。

---

## 1. 模块定位

配置模块解决的问题是：**把一个纯文本的 `.env` 文件变成一组强类型、不可变、带派生路径的运行时参数**，并保证所有下游组件（文档快照、索引、调度器、Caddy 配置、Web 端点、飞书同步、子进程监管）读到的是同一份一致的值。

| 组件 | 位置 | 职责 |
| --- | --- | --- |
| `Settings` | `sundocs/config.py` | `@dataclass(frozen=True)`，承载全部运行期参数；通过 `@property` 提供派生路径（`data_dir`、`snapshot_dir`、`index_file` 等）和能力开关（`chat_configured` 等） |
| `ConfigError` | `sundocs/config.py` | `ValueError` 子类，表示"配置内容不合法"，由 CLI 捕获后打印中文提示并以返回码 `2` 退出 |
| `load_settings` | `sundocs/config.py` | 解析 `sundocs.env` + 环境变量，校验、回退、类型转换，产出 `Settings` |
| `load_env_file` / `detect_lan_ip` / `_flag` / `_reasoning` | `sundocs/config.py` | 文件解析、局域网 IP 自动探测、布尔与思考等级归一化等辅助函数 |
| `Runtime` | `sundocs/cli.py` | `@dataclass`，把已构造好的 `FileSource`、`StateStore`、`Index`、`LLMClient`、`FeishuClient`、`Engine`、`Scheduler`、MCP 服务、`LinkStore` 聚在一起传递 |
| `build_runtime` | `sundocs/cli.py` | 依据 `Settings` 实例化上述对象，是配置到实现的唯一装配点 |
| `discover_project_dir` / `use` | `sundocs/cli.py` | 定位项目目录（含 `sundocs.env` 的目录），配置文件因此有了"物理地址" |

`Runtime` **不持有** `Settings`：`start()` 单独保留 `settings`，并把它继续传给 `create_app`、`build_specs`、`render_caddyfile`。因此新增配置项时，除了 `Settings` 与 `build_runtime`，仍需检查这些直接接收 `settings` 的调用点。

---

## 2. 架构与装配流程

```mermaid
flowchart TD
    ENVFILE["sundocs.env（项目目录）"] --> LS["config.load_settings"]
    OSENV["进程环境变量 os.environ"] --> LS
    LS -->|"ConfigError"| FAIL["cli.main 打印「配置错误：...」，返回码 2"]
    LS --> SET["Settings（frozen dataclass）"]
    SET --> BR["cli.build_runtime"]
    BR --> RT["Runtime"]
    RT --> FS["FileSource(repo_path)"]
    RT --> ST["StateStore(state_file)"]
    RT --> IDX["Index(index_file, embedder, reranker)"]
    RT --> CHAT["LLMClient 对话（可选）"]
    RT --> FS2["FeishuClient（可选）"]
    RT --> ENG["Engine(settings, source, store, index, feishu)"]
    RT --> SCH["Scheduler(engine, poll_interval)"]
    RT --> MCP["FastMCP 只读服务"]
    RT --> LNK["LinkStore(data_dir/links.sqlite)"]
    SET --> CADDY["caddy.render_caddyfile"]
    SET --> SPECS["processes.build_specs"]
    SET --> APP["web.create_app"]
```

装配顺序与"可选组件"的判定是配置层最重要的行为：

1. `embedder` 仅在 `settings.embedding_configured` 为真时创建，并带 `embedding_blocks` 参数（决定嵌入请求体格式）。
2. `reranker` 仅在 `settings.rerank_configured` 为真时创建；`Index` 只在拿到 reranker 时才做重排。
3. `chat` 仅在 `settings.chat_configured` 为真时创建；否则 `/sun/chat/api` 与 `/sun/suggest` 返回"未配置"提示。
4. `feishu` 仅在 `settings.feishu_enabled` 为真时创建；否则 `Engine` 完全跳过飞书同步分支。
5. `Scheduler` 直接接收 `poll_interval`，`None` 表示"本机时区每天 0 点同步"。

---

## 3. 配置来源、优先级与项目目录发现

### 3.1 两层来源与优先级

`load_settings(project_dir, environ=None)` 的取值函数是：

```text
get(key, default) = (environ or os.environ).get(key, env_file_values.get(key, default)).strip()
```

即：**进程环境变量 > 项目目录下的 `sundocs.env` > 代码内默认值**。首个命中即生效（不做覆盖合并），值统一 `strip()`。`environ` 参数是测试注入口。

### 3.2 `sundocs.env` 的解析规则（`load_env_file`）

- 以 `utf-8-sig` 读取，兼容带 BOM 的文件。
- 逐行 `strip()` 后跳过空行、以 `#` 开头的注释行、以及不含 `=` 的行。
- 按**第一个** `=` 切分，键和值各自 `strip()`。
- **不支持**：引号包裹（引号会原样成为值的一部分）、行内 `#` 注释、`${VAR}` 变量展开、多行值。
- 文件不存在时返回空字典（不报错）；此时若 `SUNDOCS_REPO_PATH` 也未由环境变量提供，则抛出 `ConfigError`。

### 3.3 项目目录发现（`discover_project_dir`）

```mermaid
flowchart TD
    A["--project-dir 参数"] -->|"有值"| B["resolve() 后直接作为项目目录"]
    A -->|"无值"| C["当前工作目录及其所有父级中查找 sundocs.env"]
    C -->|"找到"| D["该目录即项目目录"]
    C -->|"未找到"| E["读取 %USERPROFILE%\\.sundocs\\project 记录"]
    E -->|"记录的目录仍有 sundocs.env"| F["使用记录的目录"]
    E -->|"无记录或已失效"| G["返回 None，CLI 打印用法提示，返回码 2"]
```

`sundocs use <目录>` 把目录路径写入 `~/.sundocs/project`（要求该目录中存在 `sundocs.env`），从而让任意终端都能直接执行 `sundocs start` / `sundocs sync`。计划任务中固定使用 `--project-dir`，不依赖这条记录。

---

## 4. 配置项参考

### 4.1 文档目录与调度

| 键 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `SUNDOCS_REPO_PATH` | 路径字符串 | **必填** | 被发布的文档目录。缺失或为空 → `ConfigError`。目录不存在不会被配置层拦截，而是在 `Engine.prepare_for_serve()` 返回 `False` 时由 CLI 报错 |
| `SUNDOCS_POLL_INTERVAL_SECONDS` | float（秒） | 空 = 每天 0 点 | 空值时 `poll_interval=None`，调度器按本机时区零点触发；填写则改为固定间隔 |
| `SUNDOCS_BRANCH` | 字符串 | `main` | 历史保留字段，当前运行时链路（`FileSource` 直接读工作目录）未消费 |

### 4.2 端口与局域网

| 键 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `SUNDOCS_SITE_PORT` | int | `80` | Caddy 对外暴露的站点端口（防火墙只需放行此端口） |
| `SUNDOCS_LAN_HOST` | 字符串 | 空 = 自动探测 | 用于在控制台与 `status` 输出中展示局域网地址；由 `detect_lan_ip()` 通过 UDP `connect(("10.255.255.255", 1))` 取本机出口地址，失败回退 `127.0.0.1` |
| `SUNDOCS_INTERNAL_PORT` | int | `19731` | SunDocs 自身（uvicorn）监听端口，Caddy 反向代理 `/sun/*`、`/mcp`、`/s/*`、`*.md` 到此端口 |
| `SUNDOCS_MINT_PORT` | int | `19732` | Mintlify（`mint dev`）端口，被 Caddy 代理为站点默认后端 |

### 4.3 对话与检索模型

| 键 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `LLM_API_BASE` | URL | 空 | OpenAI 兼容接口基址，末尾 `/` 会被去掉；也是嵌入/重排地址的回退来源 |
| `LLM_API_KEY` | 字符串 | 空 | Bearer Token；为空时 `LLMClient` 不发送 `Authorization` 头 |
| `LLM_MODEL` | 字符串 | 空 | 对话/摘要/建议问题所用模型 |
| `LLM_SEARCH_REASONING` | 枚举 | `off` | 站点搜索入口的思考等级（`off`/`low`/`medium`/`high`） |
| `LLM_ASSISTANT_REASONING` | 枚举 | `high` | AI 助手与独立问答页的思考等级 |
| `EMBEDDING_API_BASE` | URL | 空 = 沿用 `LLM_API_BASE` | 嵌入服务地址 |
| `EMBEDDING_API_KEY` | 字符串 | 空 = 沿用 `LLM_API_KEY` | 嵌入服务 Key |
| `EMBEDDING_MODEL` | 字符串 | 空 | 为空则 `Index.mode` 为 `keyword`，只做关键词检索 |
| `EMBEDDING_INPUT_FORMAT` | 枚举 | `text` | `text` = 字符串数组；`blocks` = `[{"type":"text","text":...}]`（部分网关要求）。其它值 → `ConfigError` |
| `RERANK_ENABLED` | 布尔 | `false` | 重排总开关 |
| `RERANK_API_BASE` | URL | 空 = 沿用 `LLM_API_BASE` | `/rerank` 风格接口地址 |
| `RERANK_API_KEY` | 字符串 | 空 = 沿用 `LLM_API_KEY` | 重排服务 Key |
| `RERANK_MODEL` | 字符串 | 空 | 与 `RERANK_ENABLED` 同时具备时重排才真正生效 |

### 4.4 飞书

| 键 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `FEISHU_ENABLED` | 布尔 | `false` | 为假时 `build_runtime` 不创建 `FeishuClient`，同步流程跳过飞书阶段 |
| `FEISHU_APP_ID` / `FEISHU_APP_SECRET` | 字符串 | 空 | 企业自建应用凭据，用于换取 `tenant_access_token` |
| `FEISHU_ROOT_NODE_TOKEN` | 字符串 | 空 | 根知识空间节点 token，飞书自检与同步的起点 |
| `FEISHU_BASE_URL` | URL | `https://open.feishu.cn` | 开放平台地址，末尾 `/` 自动去掉（`sundocs.env.example` 未列出，但代码支持） |

### 4.5 布尔与枚举的归一化规则

- `_flag`：`1` / `true` / `yes` / `on`（大小写不敏感，先去空白）视为真，其余为假。
- `_reasoning`：先小写去空白，空串取默认值；`none` / `disabled` / `false` / `0` 统一改写为 `off`；不属于 `off` / `low` / `medium` / `high` 时抛出 `ConfigError`（错误信息里列出允许值）。

---

## 5. `Settings` 的派生视图

### 5.1 派生路径（全部相对 `project_dir`）

| 属性 | 值 | 用途 |
| --- | --- | --- |
| `data_dir` | `<project>/data` | 运行期数据根目录 |
| `publish_dir` | `<data>/publish` | 发布给 `mint dev` 的站点目录（`build_specs` 中 mint 的工作目录） |
| `snapshot_dir` | `<data>/snapshot` | 已发布文档快照，供检索/问答/MCP 只读访问 |
| `snapshot_rev_file` | `<data>/snapshot.rev` | 记录当前快照版本，用于判断是否需要重发 |
| `state_file` | `<data>/state.json` | `StateStore` 的状态文件（发布/同步版本、飞书节点映射） |
| `index_file` | `<data>/index.sqlite` | `Index` 的 SQLite 索引 |
| `log_dir` | `<data>/logs` | `sundocs.log`、`lifecycle.log`、`heartbeat.json`、子进程日志 |

此外运行时还会在 `data_dir` 下生成 `Caddyfile`（由 `render_caddyfile` 写出）、`sundocs.pid`（进程记录）与 `links.sqlite`（分享短链）。

### 5.2 能力开关

| 属性 | 判据 | 影响 |
| --- | --- | --- |
| `chat_configured` | `LLM_API_BASE` 且 `LLM_API_KEY` 且 `LLM_MODEL` 均非空 | 决定 `/sun/chat/api`、`/sun/suggest` 是否可用，以及 `/sun/chat` 页面的实际能力 |
| `embedding_configured` | `EMBEDDING_API_BASE`（含回退）且 `EMBEDDING_MODEL` 非空 | 决定 `Index.mode` 是 `hybrid` 还是 `keyword` |
| `rerank_configured` | `RERANK_ENABLED` 且 `RERANK_API_BASE` 且 `RERANK_MODEL` | 决定是否创建 reranker 并在 `search` 中触发重排 |

```mermaid
flowchart TD
    A["EMBEDDING_API_BASE 为空?"] -->|"是"| B["沿用 LLM_API_BASE"]
    A -->|"否"| C["使用 EMBEDDING_API_BASE"]
    B --> D["EMBEDDING_MODEL 为空?"]
    C --> D
    D -->|"是"| E["embedding_configured=False → Index.mode = keyword"]
    D -->|"否"| F["embedding_configured=True → Index.mode = hybrid"]
    G["RERANK_ENABLED 真?"] -->|"否"| H["rerank_configured=False，不创建 reranker"]
    G -->|"是"| I["RERANK_MODEL 与地址都非空?"]
    I -->|"否"| H
    I -->|"是"| J["rerank_configured=True，检索后重排"]
```

三个开关同时出现在 `/sun/health` 的响应与 `sundocs check` 的提示里，可用于排查"为什么问答不可用"或"为什么只有关键词检索"。

---

## 6. 配置在运行时的消费矩阵

```mermaid
flowchart LR
    SET["Settings"]
    SET -->|"repo_path"| FSRC["FileSource / Engine"]
    SET -->|"state_file / snapshot_dir / publish_dir / snapshot_rev_file"| ENG["Engine 发布流程"]
    SET -->|"index_file + embedding/rerank"| IDX["Index 检索"]
    SET -->|"llm_* / reasoning"| WEB["web.create_app 问答与建议"]
    SET -->|"poll_interval"| SCH["Scheduler 调度"]
    SET -->|"site_port / internal_port / mint_port"| CAD["caddy.render_caddyfile"]
    SET -->|"data_dir / publish_dir / mint_port / 端口"| SPEC["processes.build_specs"]
    SET -->|"feishu_*"| FS["FeishuClient / feishu.check"]
    SET -->|"lan_host / site_port"| CLI["CLI 输出与 status"]
    SET -->|"data_dir"| LNK["LinkStore / pid 文件 / 日志"]
```

| 配置字段 | 主要消费点 |
| --- | --- |
| `repo_path` | `FileSource`（文档扫描）、`Engine`（发布根）、`/sun/health` 的 `document_dir`、`sundocs check` 的目录校验 |
| `poll_interval` | `Scheduler`；`/sun/health` 的 `sync_schedule` / `sync_interval_seconds` |
| `site_port` / `lan_host` | `render_caddyfile` 的 `http://:<port>` 站点块；CLI 启动横幅与 `sundocs status` |
| `internal_port` | `render_caddyfile` 的反代目标；uvicorn 监听；CLI 对 `/sun/health`、`/sun/sync` 的本机调用 |
| `mint_port` | `build_specs` 的 `mint dev --port`；`render_caddyfile` 的默认后端（`[::1]` 形式） |
| `llm_model` | `web` 的建议问题生成、`chat_api` 的流式回答、MCP 之外的一次性补全 |
| `llm_search_reasoning` / `llm_assistant_reasoning` | `chat_api` 依据请求中的 `channel` 选择思考等级 |
| `embedding_*` | `Index` 的向量写入与查询；`Index.mode` 判定 |
| `rerank_*` | `Index.search` 的重排阶段 |
| `feishu_*` | `build_runtime` 构造 `FeishuClient`；`sundocs check` 的飞书自检；`Engine.run` 的飞书同步 |
| `data_dir` | `Caddyfile` 位置、pid 文件、`links.sqlite`、日志目录、`build_specs` 的 `XDG_DATA_HOME` |

各消费点的内部行为请参阅[文档处理](../docs_processing.md)、[同步引擎](core_runtime_sync_engine.md)、[子进程监管](core_runtime_process_supervision.md)与[Web 发布](../../external_interfaces_and_integrations/web_publishing.md)。

---

## 7. 启动时的配置加载时序

```mermaid
sequenceDiagram
    participant U as 用户
    participant CLI as "cli.main"
    participant CFG as "config.load_settings"
    participant RT as "cli.build_runtime"
    participant ENG as "Engine"
    U->>CLI: sundocs start（可带 --project-dir）
    CLI->>CLI: discover_project_dir 找到含 sundocs.env 的目录
    CLI->>CFG: load_settings(project_dir)
    CFG-->>CLI: Settings
    Note over CFG,CLI: 失败时抛 ConfigError，CLI 打印「配置错误：...」，返回码 2
    CLI->>CLI: 创建日志，写 lifecycle 事件
    CLI->>RT: build_runtime(settings)
    RT-->>CLI: Runtime（含 Engine / Scheduler / MCP / LinkStore）
    CLI->>ENG: prepare_for_serve()
    ENG-->>CLI: True 表示文档目录存在并已发布
    CLI->>CLI: 写 data/Caddyfile 与 sundocs.pid
    CLI->>CLI: Supervisor 启动 caddy 与 mint，uvicorn 起服务
```

其它子命令（`sync`、`status`、`check`、`ensure`、`install-task`、`uninstall-task`）同样在 `main` 里先 `load_settings`，再以 `settings` 为唯一入参分派；`version` 与 `use` 不加载配置。`main` 的命令分派与进程管理细节见[核心运行时](../core_runtime.md)与[生命周期与进程守护](core_runtime_lifecycle.md)。

---

## 8. 错误处理与已知边界

| 情形 | 行为 |
| --- | --- |
| 缺少 `SUNDOCS_REPO_PATH` | `ConfigError("sundocs.env 缺少 SUNDOCS_REPO_PATH（文档目录）")`，CLI 返回码 `2` |
| `EMBEDDING_INPUT_FORMAT` 非 `text` / `blocks` | `ConfigError`，CLI 返回码 `2` |
| 思考等级非法 | `ConfigError`，错误信息列出 `off、low、medium、high` |
| 端口或轮询间隔不是数字 | `int()` / `float()` 直接抛 `ValueError`，CLI 只捕获 `ConfigError`，因此会以异常堆栈退出（配置层未做包装） |
| 文档目录不存在 | 配置层不校验；`start` 阶段由 `prepare_for_serve()` 返回 `False` 报错，`sync` 阶段由 `Engine.run` 返回带 `error` 的 `RunResult` |
| 找不到项目目录 | 不抛异常，CLI 打印用法提示并返回 `2` |

**配置何时生效**：`load_settings` 只在 CLI 进程启动时调用一次，`Settings` 是 `frozen=True` 的不可变对象。修改 `sundocs.env` 后必须 `sundocs restart`（或先 `stop` 再 `start`）才会生效；`sundocs sync` 只重新扫描文档目录，不会重读配置文件。`sundocs check` 会用当前配置做一次环境体检，可用来验证改动。

---

## 9. 快速上手

```powershell
# 1. 复制模板并填写（至少 SUNDOCS_REPO_PATH）
Copy-Item sundocs.env.example sundocs.env

# 2. 体检：检查目录、bin 依赖、模型与飞书配置的完备性
sundocs check

# 3. 记住项目目录后可在任意终端运行
sundocs use D:\code\sundocs

# 4. 启动并观察状态
sundocs start
sundocs status
```

最小可用配置（仅本地文档站）：

```ini
SUNDOCS_REPO_PATH=D:\code\docs
SUNDOCS_SITE_PORT=80
```

启用问答与混合检索（嵌入地址与 Key 留空时自动沿用对话配置）：

```ini
LLM_API_BASE=https://api.example.com/v1
LLM_API_KEY=sk-xxx
LLM_MODEL=gpt-4o-mini
LLM_SEARCH_REASONING=off
LLM_ASSISTANT_REASONING=high
EMBEDDING_MODEL=text-embedding-3-small
```

---

## 10. 扩展指引：新增一个配置项

1. 在 `Settings` 中追加字段（放在已有默认值字段之后，保持 dataclass 的默认值顺序）。
2. 在 `load_settings` 中用 `get("KEY", "默认值")` 读取，必要时加上 `_flag` / `_reasoning` 之类的归一化与校验（不合法就抛 `ConfigError`）。
3. 若要表达"能力是否可用"，新增对应的 `@property`（参考 `chat_configured`），不要在调用方重复拼条件。
4. 在 `build_runtime` 或相关 `settings` 消费点接入；若涉及新的运行时对象，考虑是否加入 `Runtime` 容器。
5. 同步更新 `sundocs.env.example`、`sundocs check` 的提示，以及本页第 4 节的配置表。
6. 需要进程内生效的逻辑不要依赖"重新读文件"：配置只在启动时加载，变更需重启。

# 飞书集成（feishu_integration）

本模块把文档目录中的 Markdown/MDX 增量镜像到飞书知识空间（Wiki + Docx），并提供一个可解释的自检入口。它由 `sundocs/feishu/` 下的四个文件与 `sundocs/state.py` 中的飞书状态字段组成，对外只暴露三个能力：**自检**（`self_check`）、**增量同步**（`sync_feishu`）和**状态持久化**（`StateStore`）。

模块不做定时调度，也不关心站点发布：它由 [core_runtime_sync_engine](../core_engine_and_document_processing/core_runtime/core_runtime_sync_engine.md) 中的 `Engine.run()` 在一次同步轮次里调用，失败结果会通过 `RunResult.ok` 触发调度器的指数退避重试。

---

## 1. 在系统中的位置

```mermaid
flowchart LR
    subgraph upstream["上游：核心运行时"]
        CFG["Settings<br/>feishu_* 配置"]
        ENG["Engine.run()"]
        SCH["Scheduler"]
    end
    subgraph feishu["本模块"]
        CL["FeishuClient"]
        CK["self_check"]
        SY["sync_feishu"]
        MD["to_feishu_markdown"]
        ST["StateStore / State"]
    end
    subgraph remote["飞书开放平台"]
        AUTH["tenant_access_token"]
        WIKI["wiki/v2 spaces nodes"]
        DOCX["docx/v1 documents blocks"]
    end
    CFG --> CL
    ENG --> CK
    ENG --> SY
    SCH --> ENG
    CK --> CL
    SY --> CL
    SY --> MD
    SY --> ST
    CL --> AUTH
    CL --> WIKI
    CL --> DOCX
```

关键点：

- `Engine` 只在 `Settings.feishu_enabled` 为真时拿到 `FeishuClient`；客户端为 `None` 时整条飞书链路被跳过。
- 一次 `Engine.run()` 里先跑自检，自检不通过就**不会**执行同步，避免用错误凭证去逐篇写文档。
- 同步结果写入 `RunResult.feishu`，`sundocs sync` 命令会把它渲染成「新建 / 更新 / 归档 / 失败」计数。

---

## 2. 组件结构

| 文件 | 核心符号 | 职责 |
| --- | --- | --- |
| `sundocs/feishu/client.py` | `FeishuClient`、`FeishuError`、`_chunks` | 唯一与飞书 HTTP 打交道的地方：token 缓存与续期、Wiki/Docx 调用、大文档分片写入、错误分阶段归类 |
| `sundocs/feishu/markdown.py` | `to_feishu_markdown` | 把文档目录里的 Markdown/MDX 洗成飞书 `convert` 接口能接受的纯 Markdown（去 frontmatter、围栏化 JSX/ESM、图片改写成文字链接） |
| `sundocs/feishu/sync.py` | `sync_feishu`、`desired_nodes`、`DesiredNode`、`FeishuReport` | 增量同步算法：期望树推导、目录/文件节点维护、标题更新、正文替换、失效节点归档 |
| `sundocs/feishu/check.py` | `self_check`、`FeishuCheck`、`HINTS` | 分阶段自检（配置 → 网络 → 凭证 → 权限 → 读根节点 → 写权限），产出可直接展示的中文原因 |
| `sundocs/state.py` | `State`、`FeishuNode`、`StateStore` | 同步状态与文档站点发布状态共用的 JSON 持久化层（原子写入 + Windows 重试） |
| `sundocs/feishu/__init__.py` | — | 空包标记，不导出任何符号 |

依赖方向是单向的：`check.py` 依赖 `client.py`；`sync.py` 依赖 `client.py`、`markdown.py`、`state.py`；`client.py` 只依赖 `httpx`。整套逻辑不反向依赖 `engine.py` 或 `config.py`，因此可以单独用假 transport 测试。

---

## 3. 飞书 API 客户端

### 3.1 构造与可注入点

```python
FeishuClient(base_url, app_id, app_secret,
             transport: httpx.BaseTransport | None = None,
             max_blocks: int = 1000,
             clock: Callable[[], float] = time.monotonic)
```

`base_url` 来自 `Settings.feishu_base_url`（默认 `https://open.feishu.cn`），`transport` / `clock` / `max_blocks` 是测试与特殊网关环境的接缝：可以在不联网、不等待真实时间的前提下驱动 token 过期与分片逻辑。HTTP 超时固定 60 秒。

### 3.2 认证与 token 生命周期

```mermaid
stateDiagram-v2
    [*] --> NoToken
    NoToken --> Authenticating: 首次调用或已过期
    Authenticating --> Ready: code == 0，缓存 expire-300
    Authenticating --> Failed: 网络异常（stage=network）
    Authenticating --> Failed: code != 0（stage=credentials）
    Ready --> NoToken: 调用返回 99991661 / 99991663 / 99991668
    Ready --> Ready: 正常调用
```

- 认证走 `POST /open-apis/auth/v3/tenant_access_token/internal`，请求体是 `{"app_id", "app_secret"}`。
- 缓存到期时间 = 当前 `clock()` + `expire`（缺省 7200 秒）− 300 秒安全余量；`_request` 每次调用前检查，过期即重新认证。
- 业务调用遇到 `TOKEN_INVALID_CODES = {99991661, 99991663, 99991668}` 时，`_call` 会清空 token、重新认证并**重放一次**请求；重放后仍非 0 才抛 `FeishuError`。这把「服务端提前失效 token」从致命错误降级为一次透明重试。

### 3.3 错误模型

`FeishuError(stage, code, msg)` 的字符串形态为 `code=xxx msg`（`code` 为 `None` 时只有 msg），`stage` 是后续分类处理的依据：

| stage | 含义 | 典型来源 |
| --- | --- | --- |
| `network` | 连不上或响应不是 JSON | `httpx.HTTPError`、`ValueError` |
| `credentials` | app_id / app_secret 无效 | 认证接口返回非 0 code |
| `api` | 业务接口返回非 0 code | Wiki/Docx 调用 |

`stage == "api"` 在 `sync.py` 中被进一步用作「节点很可能已被删除」的判据（见 5.4 与 6.3）。

### 3.4 封装的接口

| 用途 | 方法与路径 |
| --- | --- |
| 取 token | `POST /open-apis/auth/v3/tenant_access_token/internal` |
| 读节点 | `GET /open-apis/wiki/v2/spaces/get_node?token=…` |
| 建文档节点 | `POST /open-apis/wiki/v2/spaces/{space_id}/nodes`（`obj_type=docx`、`node_type=origin`、`parent_node_token`、`title`） |
| 改标题 | `POST /open-apis/wiki/v2/spaces/{space_id}/nodes/{node_token}/update_title` |
| 移动节点 | `POST /open-apis/wiki/v2/spaces/{space_id}/nodes/{node_token}/move` |
| Markdown 转块 | `POST /open-apis/docx/v1/documents/blocks/convert`（`content_type=markdown`） |
| 读根块 | `GET /open-apis/docx/v1/documents/{document_id}/blocks/{document_id}` |
| 清空正文 | `DELETE …/blocks/{document_id}/children/batch_delete`（`start_index` / `end_index`） |
| 写入块 | `POST …/blocks/{document_id}/descendant`（`children_id`、`index`、`descendants`） |

### 3.5 正文替换与分片

```mermaid
flowchart TD
    A["replace_document(document_id, markdown)"] --> B{"markdown 去空白后为空?"}
    B -- "是" --> D["converted = 空字典"]
    B -- "否" --> C["POST blocks/convert"]
    C --> D
    D --> E["GET 根 block，统计现有 children 数量"]
    E --> F{"count > 0?"}
    F -- "是" --> G["DELETE children/batch_delete 清空 0..count"]
    F -- "否" --> H
    G --> H["删除每个 table.property.merge_info"]
    H --> I["_chunks 按 first_level_block_ids 装配，单片不超过 max_blocks"]
    I --> J["逐片 POST descendant，index 按已写入的一级块数递增"]
```

两个容易踩坑的实现细节：

- **`merge_info` 必须抹掉**。`convert` 返回的表格块会带上 `property.merge_info`，原样回写会被服务端拒绝，因此写入前对该字段做 `pop`。
- **分片以「一级块的整棵子树」为单位**。`_chunks` 先按 `first_level_block_ids` 递归展开每个一级块的子树，再累加；一旦加上下一棵子树会超过 `max_blocks`（默认 1000），就先产出当前片。这保证块之间的父子关系不会跨请求断裂，同时避免单个请求体积过大。空文档走「清空后不写入」的路径，从而把正文变成真正的空文档。

---

## 4. Markdown 转换

飞书的 `convert` 接口只接受标准 Markdown，而文档目录里是 Mintlify 风格的 MDX。`to_feishu_markdown` 用一个逐行状态机做最小必要的降级：

```mermaid
flowchart TD
    A["源文本"] --> B["normalize_text：去 BOM、CRLF 归一"]
    B --> C["FRONTMATTER.sub 去掉开头 frontmatter"]
    C --> D["按行扫描（fence 状态机）"]
    D --> E{"处于代码围栏内?"}
    E -- "是" --> E1["原样输出"]
    E -- "否" --> F{"匹配 MDX_ESM：import / export"}
    F -- "是" --> F1["_esm_end 计算语句结束行，整段丢弃"]
    F -- "否" --> G{"匹配 JSX_OPEN：大写开头的组件"}
    G -- "是" --> G1["_component_end 找组件结束行"]
    G1 --> G2["_outer_fence 取比块内最长反引号还长的围栏"]
    G2 --> G3["输出 ```mdx 围起来的原始块"]
    G -- "否" --> H["图片改写成 文字链接：图片 alt 或 URL"]
    E1 --> I["拼接并去掉首尾空行"]
    F1 --> D
    G3 --> D
    H --> I
```

要点：

- 只有**大写开头**的标签会被当成组件，普通 HTML 与 Markdown 语法不会被误伤。
- 组件块及其内部内容原样保留，只是被包进 `mdx` 代码块——飞书里以代码形式呈现，不会因为未知标签而整篇转换失败。
- `_component_end` 处理跨行开标签（首行 `<` 之后没有 `>`）、自闭合 `/>`、以及同名嵌套，靠 `depth` 计数找到配对结束行。
- `_outer_fence` 用块内最长反引号串 +1（至少 3 个）作为围栏，防止组件里本身含 ``` 时提前闭合。
- 图片改写成 `[图片：alt](url)`，因为飞书 `convert` 不下载外链图片，纯 `![]()` 会得到一个空图片块，改写后至少保留可点击来源。
- 结果统一以单个换行结尾；内容为空时返回空串，交由 `replace_document` 处理成空文档。

---

## 5. 增量同步算法

### 5.1 状态模型

`State` 里与飞书相关的字段（其余字段属于站点发布，见 [core_runtime_sync_engine](../core_engine_and_document_processing/core_runtime/core_runtime_sync_engine.md)）：

| 字段 | 含义 |
| --- | --- |
| `feishu_root` | 上次同步使用的根节点 token；变化即视为换了知识库，整体重置 |
| `feishu_library_token` | 根节点下「别名节点」的 node_token |
| `feishu_library_title` | 别名节点当前标题，用于检测文档目录改名 |
| `feishu_library_migrated` | 是否已完成「旧顶层节点搬到别名节点下」的一次性迁移 |
| `feishu_trash_token` | 回收站节点（标题固定 `SunDocs 已删除`）的 node_token |
| `feishu` | `dict[key, FeishuNode]`，key 是目录/文件在文档目录里的相对路径 |

`FeishuNode(node_token, obj_token, title, blob)` 中，`node_token` 用于移动与改标题，`obj_token` 是 docx 文档 id（正文替换用），`blob` 存的是**内容指纹**（`DocSet` 里的 blob sha），不是正文本身——同步时只比较指纹，避免每次都读盘与重新解析标题。

### 5.2 期望树的 key 编码

```mermaid
flowchart LR
    P["docs/guide/intro.md"] -->|目录层级| D["key = guide/"]
    P -->|文件| F["key = guide/intro.md"]
    R["docs/index.mdx（根下）"] --> G["key = index.mdx（独立节点）"]
    I["docs/guide/index.md"] --> H["并入 guide/ 节点的正文，不单独建节点"]
```

- 目录 key 带尾斜杠（`guide/`），根目录记为 `""`。
- 深度排序键是 `key.rstrip("/").count("/")`，所以 `guide/` 与顶层文件同为深度 0、`guide/intro.md` 为深度 1。父节点永远先于子节点处理。
- 子目录的 `index.md` / `index.mdx` 不建独立节点，而是成为该目录节点的正文（目录首页）。
- 根目录下的 `index.mdx` 因为 `len(parts) == 1`，会作为普通页节点存在。

### 5.3 标题推导

`desired_nodes` 对每个文件：若状态里已有同一 key 且 **blob 指纹未变**，直接复用旧标题；否则用 `DocSet.extract_title`（frontmatter `title`，回退到去扩展名的文件名）从正文重新取。这样日常同步里未改动的文档不会产生任何文件读取与 YAML 解析开销。标题规则本身来自 [docs_processing](../core_engine_and_document_processing/docs_processing.md)。

### 5.4 主流程

```mermaid
flowchart TD
    A["sync_feishu 开始"] --> B{"state.feishu_root 与 root_token 相同?"}
    B -- "否" --> B1["清空 feishu 状态与回收站指针并 save"]
    B -- "是" --> C
    B1 --> C["desired_nodes 推导期望树"]
    C --> D["_ensure_library_node 确保别名节点"]
    D -- "FeishuError" --> D1["report.failed 记一条并立即返回"]
    D --> E{"feishu_library_migrated?"}
    E -- "否" --> E1["_reparent_existing：把仍保留的旧顶层节点搬到别名节点下"]
    E1 --> F
    E -- "是" --> F["按 深度 + key 升序遍历期望树"]
    F --> G{"父 key 在 blocked 中?"}
    G -- "是" --> G1["failed = 上级节点同步失败，并加入 blocked"] --> F
    G -- "否" --> H{"状态里已有该 key?"}
    H -- "否" --> H1["create_node，写入状态，记 created"] --> I
    H -- "是" --> I{"标题不同?"}
    I -- "是" --> I1["update_title 并更新状态"] --> J
    I -- "否" --> J{"指纹不同?"}
    J -- "是" --> J1["to_feishu_markdown + replace_document，记 updated"] --> F
    J -- "否" --> F
    F --> K["处理失效节点（见 6.3）"]
```

单篇文档的处理是无状态的幂等三段式：**建节点 → 对齐标题 → 对齐正文**，每一步都只在检测到差异时才调用接口并立即 `save()`。因此中途失败（网络断开、被 Ctrl+C 打断）后重跑，已完成的步骤不会重复写。

### 5.5 别名节点与一次性迁移

早期版本把顶层节点直接挂在根节点下，现在会先在根节点下确保一个标题等于**文档目录文件夹名**的节点（标题来自 `library_names(...)`，见 [docs_processing](../core_engine_and_document_processing/docs_processing.md)），整棵文档树挂在它下面。

`_ensure_library_node` 的三种分支：

1. 状态里没有 token → 新建节点，写入状态。
2. 有 token 且 `get_node` 成功 → 标题变了就改名，否则直接复用。
3. 有 token 但 `get_node` 抛 `api` 阶段错误（节点被手工删了）→ 丢弃 token、把 `feishu_library_migrated` 置回 `false`，走新建分支。非 `api` 阶段（网络、凭证）错误则向上抛，不误判为「节点不存在」。

`feishu_library_migrated` 为 `false` 时执行 `_reparent_existing`：把状态里仍是顶层、且本次依然需要保留的 key 逐个 `move_node` 到别名节点下，全部成功才把标志位置真。迁移只在升级后的第一轮付出额外调用；失败也不会让整轮同步失败，而是记入 `report.failed` 并保留标志位，下一轮继续尝试。

---

## 6. 错误处理与自愈策略

### 6.1 阻塞传播

`blocked` 集合承载「父节点没建成」的连锁影响：某个 key 调 `create_node` 失败时加入 `blocked`，其所有子孙不再发起调用，直接记下「上级节点同步失败」。这样一次根级权限问题不会演变成「每篇文档一条失败记录 + 每篇一次无效请求」。

### 6.2 根节点变化

`state.feishu_root != root_token` 意味着换了知识空间或根节点，整份 `feishu` 映射都不可信：全部清空，回收站与别名节点指针一并重置，然后按全新同步处理。旧空间里的节点不会被删除，需要人工清理。

### 6.3 失效节点归档

```mermaid
flowchart TD
    A["stale = 状态里有、期望树里没有的 key"] --> B["按深度降序处理：先子后父"]
    B --> C{"本轮已记录 trash_error?"}
    C -- "是" --> C1["直接记为失败，不再尝试"] --> B
    C -- "否" --> D{"feishu_trash_token 存在?"}
    D -- "否" --> D1["在根节点下新建 SunDocs 已删除 节点"]
    D1 -- "失败" --> D2["trash_error 置位，本轮后续全部记失败"] --> B
    D1 --> E
    D -- "是" --> E["move_node 到回收站节点"]
    E -- "成功" --> E1["删除状态条目并记 archived"] --> B
    E -- "失败" --> E2["记 failed，再探测回收站节点是否已不存在"]
    E2 -- "已不存在" --> E3["清空 feishu_trash_token，下个节点会重建"] --> B
```

设计取舍：

- 删除是**移动而非销毁**：页面被移进「SunDocs 已删除」节点，人工仍可找回；标注为失败而不是静默丢失。
- 按深度降序处理，先挪子节点再挪父节点，避免父节点被移走后子节点的 `move` 因父链变化而失败。
- 回收站节点被人工删掉后，`_trash_missing` 用 `get_node` 是否抛 `api` 阶段错误来判定，并在本轮内清空指针，下一轮重建——不做额外探测请求，代价是把「任何 api 错误」都当成「节点不存在」。

### 6.4 状态写入的 Windows 兼容

`StateStore.save` 先写 `state.json.tmp`，再用 `os.replace` 原子替换；遇到 `PermissionError`（Windows 上杀毒或索引服务短暂占用文件）最多重试 20 次、每次间隔 50ms，仍失败才抛出。同步过程中每个成功步骤都会 `save()`，这是「可中断、可续跑」的基础。

### 6.5 与调度器的联动

`FeishuReport.ok` 即 `not failed`，`RunResult.ok` 会把它与索引结果一起聚合。任一篇飞书失败都会让整轮同步被判为未完全成功，从而触发 [core_runtime_sync_engine](../core_engine_and_document_processing/core_runtime/core_runtime_sync_engine.md) 里调度器的指数退避重试（5s 起、最长 600s），直到某轮全部成功才清零。

---

## 7. 自检（self_check）

自检被用在两个地方：`Engine.run()` 每轮开始时决定是否同步，以及 `sundocs check` 命令的直接体检。它按固定顺序推进，第一个失败点决定 `stage`：

```mermaid
flowchart TD
    A["self_check(client, root_token)"] --> B{"root_token 为空?"}
    B -- "是" --> B1["stage=config：未配置 FEISHU_ROOT_NODE_TOKEN"]
    B -- "否" --> C["client.authenticate()"]
    C -- "FeishuError" --> F["_failure(exc.stage, exc)"]
    C --> D["client.get_node(root_token)"]
    D -- "FeishuError" --> F2["_failure(root, exc)"]
    D --> E["client.update_title(space_id, root_token, 原标题)"]
    E -- "FeishuError" --> F3["_failure(write, exc)"]
    E --> G["FeishuCheck(ok=True, stage=ok, space_id=…)"]
```

| stage | 触发条件 | 面向用户的提示（`HINTS`） |
| --- | --- | --- |
| `config` | `FEISHU_ROOT_NODE_TOKEN` 为空 | 未配置根节点 token |
| `network` | 认证或调用出现网络异常 | 检查本机网络或代理 |
| `credentials` | 认证接口返回非 0 code | `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 无效 |
| `scope` | 错误码等于 `SCOPE_MISSING_CODE = 99991672` | 需开通 `wiki:wiki` 与 `docx:document` |
| `root` | 读根节点失败 | 确认 token 正确且应用已在知识空间中 |
| `write` | 改标题失败 | 需要给应用可编辑权限 |
| `ok` | 全部通过 | — |

两个值得注意的实现细节：

- **`scope` 是重写而非新增阶段**。`_failure` 先看 `exc.code == 99991672`，命中就把 stage 强制改成 `scope`，因为飞书对「应用没开接口权限」的返回码是全局统一的，与失败发生在认证、读节点还是写节点无关。
- **写权限用「原地改同名标题」验证**。`update_title(space_id, root_token, node["title"])` 是一次无副作用的写操作，能在不污染知识空间的前提下证明应用有编辑权限；`FeishuCheck.space_id` 也顺带留给后续 `sync_feishu` 使用，省掉一次 `get_node`。

`sundocs check` 的行为：仅当 `FEISHU_ENABLED=true` 时才构造客户端并自检，成功打印「飞书自检通过」，失败则把 `stage` 与原因拼进错误列表并让命令返回非 0。

---

## 8. 配置项

配置来自 `sundocs.env` 或进程环境变量（环境变量优先），读取逻辑与校验见 [core_runtime_configuration](../core_engine_and_document_processing/core_runtime/core_runtime_configuration.md)。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `FEISHU_ENABLED` | `false` | 为真才创建 `FeishuClient`；假时整条链路不执行 |
| `FEISHU_APP_ID` | 空 | 企业自建应用 app_id |
| `FEISHU_APP_SECRET` | 空 | 应用密钥 |
| `FEISHU_ROOT_NODE_TOKEN` | 空 | 知识库根节点 token（取自 `.../wiki/<token>`） |
| `FEISHU_BASE_URL` | `https://open.feishu.cn` | 开放平台地址，末尾斜杠会被去掉，便于指向私有网关或测试桩 |

启用顺序（README 中的运维约定）：开发者后台开通 `wiki:wiki`、`docx:document` 并发布版本 → 把应用机器人所在的群加进知识空间并给可编辑权限 → 填 token → `FEISHU_ENABLED=true` 后跑 `sundocs check` → 通过再 `sundocs start`。

---

## 9. 同步结果与可观测性

`FeishuReport` 是唯一的对外结果对象：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `created` | `list[str]` | 本轮新建节点的 key |
| `updated` | `list[str]` | 本轮正文被替换的 key |
| `archived` | `list[str]` | 本轮移入回收站的 key |
| `failed` | `dict[str, str]` | key → 失败原因 |
| `ok` | 属性 | `failed` 为空 |

消费方：

- `RunResult.summary()` 用 `asdict` 把它（以及 `feishu_check`）放进 `last_run`，即内部接口 `/sun/health` 的返回体，`sundocs status` 可读；同一响应里还有一个专门的 `feishu` 字段，只暴露 `enabled` 与最近一次的 `check`（自检结果），不含逐篇明细；
- `sundocs sync` 的 `describe_sync` 渲染成「飞书：新建 N、更新 N、归档 N」与「飞书：N 篇失败」，并据 `ok` 决定命令退出码；
- 日志层记录 `result.summary()`，失败轮次带退避时间。

---

## 10. 约束与已知取舍

- **串行、无并发**：所有飞书调用都在同步线程里顺序执行；文档量大时一轮同步耗时随「变化文档数 × 4~5 次请求」线性增长，期间 `sundocs sync` 会等到本轮结束。
- **无主动限流**：未做飞书频率限制的排队与退避，只有 token 失效时的单次重放；限流靠调度器的整轮退避兜底。
- **重命名 = 删除 + 新建**：key 是路径，改名后旧 key 进回收站、新 key 新建节点，飞书侧的历史与评论不会跟随。
- **保真度受 `convert` 接口限制**：复杂表格、脚注、自定义容器等无法完整还原；JSX 组件以 `mdx` 代码块形式落地。
- **站内链接不改写**：正文中的相对链接保持原样，不会自动替换成飞书节点地址，飞书侧的跳转体验取决于源文档写法。
- **状态文件是唯一事实来源**：手工在飞书里改标题或删节点，下一轮会被覆盖或重建（节点删除会被识别并重建，正文改动会被覆盖）。真正需要保留的人工修改应写在文档目录里。
- **根节点 token 变更不可回滚**：重置后旧空间的节点不会被清理，需要人工处理。

---

## 11. 测试接入建议

模块为测试预留了四处接缝，组合使用即可完全离线：

- `FeishuClient(..., transport=httpx.MockTransport(...))` 拦截全部 HTTP 请求，并用 `clock` 驱动 token 过期分支；
- `self_check(client, root_token)` 可直接传入假客户端，按 stage 断言提示文案；
- `desired_nodes(docs, known, read_text)` 是纯函数，可脱离网络验证 key 编码、`index` 合并与标题复用；
- `sync_feishu(...)` 的 `read_blob` 与 `save` 都是可调用对象，可用内存字典替换真实文件与磁盘写入。

---

## 12. 相关页面

- 上层：[external_interfaces_and_integrations](../external_interfaces_and_integrations.md)
- 驱动方：[core_runtime_sync_engine](../core_engine_and_document_processing/core_runtime/core_runtime_sync_engine.md)（`Engine` / `RunResult` / `Scheduler`）
- 配置：[core_runtime_configuration](../core_engine_and_document_processing/core_runtime/core_runtime_configuration.md)
- 文档集合与标题规则：[docs_processing](../core_engine_and_document_processing/docs_processing.md)（`DocSet`、`extract_title`、`library_names`）
- 同层模块：[ai_services](ai_services.md)、[web_publishing](web_publishing.md)

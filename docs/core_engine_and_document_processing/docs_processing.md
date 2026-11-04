# 文档处理与检索（docs_processing）

`docs_processing` 是 SunDocs 的文档处理层：它把一个普通文档目录（不要求是 git 仓库）变成一组**可发布、可检索、可只读访问**的数据结构，并在发布副本上完成标题补全、站内链接改前缀、`navigation` 生成等加工。本页覆盖 `sundocs/filesource.py`、`sundocs/docset.py`、`sundocs/chunking.py`、`sundocs/index.py`、`sundocs/knowledge.py`、`sundocs/gitrepo.py`、`sundocs/library.py`、`sundocs/links.py`、`sundocs/navigation.py`、`sundocs/titles.py` 十个文件。

## 模块定位

该模块只做"内容"相关的事，不负责进程、站点、模型对话和飞书接口：

| 关注点 | 归属 |
| --- | --- |
| 扫描目录、算版本、写发布副本 | 本模块（`filesource`） |
| 文档清单、路径安全、标题抽取 | 本模块（`docset`） |
| 分块、倒排/向量检索、重排 | 本模块（`chunking`、`index`） |
| AI / MCP 的只读列目录与读文件 | 本模块（`knowledge`） |
| 发布副本的标题、链接、导航加工 | 本模块（`titles`、`links`、`navigation`、`library`） |
| 何时触发同步、结果如何汇总 | [core_runtime_sync_engine](core_runtime/core_runtime_sync_engine.md) |
| 站点进程、Caddy、mint 拉起 | [core_runtime_process_supervision](core_runtime/core_runtime_process_supervision.md) |
| HTTP 路由、`/sun/*` 接口、`/mcp` 暴露 | [external_interfaces_and_integrations/web_publishing](../external_interfaces_and_integrations/web_publishing.md) |
| 问答链路、模型客户端 | [ai_services](../external_interfaces_and_integrations/ai_services.md) |
| 飞书节点同步（消费 `DocSet`） | [feishu_integration](../external_interfaces_and_integrations/feishu_integration.md) |

## 组件总览

| 文件 | 核心组件 | 职责 |
| --- | --- | --- |
| `filesource.py` | `FileSource`、`Snapshot` | 扫描文档目录、计算内容指纹、把快照写进发布目录与快照目录 |
| `docset.py` | `DocSet` | 文档清单（路径 → blob 摘要），应用 `.mintignore` 与固定排除项，站点路径解析 |
| `chunking.py` | `Chunk`、`chunk_markdown` | 按标题层级切分 Markdown，产出带标题路径的片段 |
| `index.py` | `Index`、`IndexReport`、`SearchHit`、`SearchResult` | SQLite 索引、增量同步、关键词 + 向量 + 重排的混合检索 |
| `knowledge.py` | `KnowledgeBase` | 已发布目录的只读视图，供 AI 工具与 MCP 使用 |
| `library.py` | `library_names`、`path_slug` | 知识库路径前缀（URL 前缀 / 飞书父节点标题）的生成与持久化 |
| `navigation.py` | `_Node`、`build_tabs`、`apply_navigation`、`nav_menu` | 按目录结构生成 `docs.json` 的 `navigation`，并给出顶部标签页悬浮目录数据 |
| `links.py` | `_is_doc_url`、`rewrite_text`、`rewrite_doc_links` | 给发布副本里的站内绝对链接补上知识库前缀 |
| `titles.py` | `_has_title`、`ensure_titles`、`hide_duplicate_headings` | frontmatter `title` 补全、去掉与文件名重复的正文首行标题 |
| `gitrepo.py` | `GitRepo`、`GitError` | 可选的 git 读取能力（版本、树、blob、检出工作树） |

## 架构与依赖

```mermaid
flowchart TD
    subgraph Runtime["核心运行时"]
        Engine["Engine"]
        Scheduler["Scheduler"]
    end
    subgraph Collect["采集层"]
        FS["FileSource"]
        Snap["Snapshot"]
        Git["GitRepo"]
    end
    subgraph Model["文档模型层"]
        DocSet["DocSet"]
        Chunking["chunk_markdown / Chunk"]
    end
    subgraph Serve["检索与只读访问"]
        Index["Index"]
        KB["KnowledgeBase"]
    end
    subgraph Publish["发布加工层"]
        Titles["titles"]
        Links["links"]
        Nav["navigation"]
        Lib["library"]
    end
    Engine --> FS
    Engine --> Index
    FS --> Snap
    Snap --> DocSet
    Git --> DocSet
    DocSet --> Index
    Index --> Chunking
    DocSet --> KB
    Snap --> KB
    DocSet --> Titles
    DocSet --> Links
    DocSet --> Nav
    Engine --> Lib
```

依赖要点：

- **单向依赖**：`filesource` → `docset` → （`chunking`、`index`、`knowledge`）与（`titles`、`links`、`navigation`）。`docset` 不反向依赖任何上层模块，只通过 `TYPE_CHECKING` 引用 `GitRepo`。
- **`Index` 与 `KnowledgeBase` 互不依赖**：前者面向"检索"（片段级），后者面向"列目录 / 读全文"（文件级）；问答与 MCP 同时持有两者。
- **`DocSet` 是共享的文档契约**：索引、飞书同步、发布加工都基于同一份 `docs` 字典（路径 → blob 摘要），因此"哪些页面算数"只有一处定义。
- **发布加工层只改副本**：`titles`、`links`、`navigation` 全部接收 `publish_dir`（发布目录），文档目录本身始终不被修改。

## 核心数据概念

| 概念 | 表示 | 说明 |
| --- | --- | --- |
| 相对路径 | `a/b/c.md`（POSIX 分隔符） | 所有路径统一用 `/`，拒绝盘符、UNC、`..`、空字节 |
| blob 摘要 | `Snapshot.files[path]` | 文件内容的 SHA-256，用作"内容是否变化"的判据 |
| revision | `Snapshot.revision` | 由全部 `path\tsha256` 排序后再次哈希得到的指纹，代表一次目录状态 |
| 知识库前缀 | `slug` | 文档目录文件夹名规整后的路径段，同时是站点 URL 前缀 |
| `Chunk` | `(heading, text)` | 冻结 dataclass；`heading` 是用 ` > ` 连接的标题路径 |
| `SearchHit` | `chunk_id, path, title, heading, text, score` | 检索结果单元，`score` 为查询与该片段向量的余弦相关度，关键词模式或未建向量时为空 |

## 文档采集：FileSource 与 Snapshot

### 目录扫描与排除规则

`FileSource.scan()` 遍历文档目录并返回 `Snapshot`；目录不存在时返回 `None`（上层据此给出"文档目录不存在"错误）。

扫描时的排除来源有三层：

| 层 | 来源 | 行为 |
| --- | --- | --- |
| 固定目录 | `SKIP_DIRS = {".git", "node_modules", ".mintlify"}` | 永不进入，发布、检索、问答都看不到 |
| 配置排除 | 文档目录 `docs.json` 的 `sundocs.exclude` | `load_exclude_dirs()` 解析为规整的相对目录元组，大小写不敏感地连同子目录一起排除 |
| 文件系统安全 | 符号链接、指向目录外的路径 | `_contained()` 校验必须落在根目录内，符号链接一律跳过且不跟随 |

`load_exclude_dirs()` 的容错是"宁可不排除"：`docs.json` 不存在、无法解析、`sundocs` 不是对象、`exclude` 不是列表时都返回 `()`；列表里非法条目（绝对路径、`..`、含冒号）逐条告警后忽略。

`read_bytes()` 是模块内唯一的读文件入口，同样做三重校验（非空、无 `..`/空字节、非符号链接、在根目录内），失败返回 `None` 而不抛异常。

### 指纹与版本

```mermaid
flowchart LR
    A["iter_files 得到相对路径列表"] --> B["逐个 _digest：1MB 分块 SHA-256"]
    B --> C["files: path -> digest"]
    C --> D["sorted + 拼接 'path\\tdigest'"]
    D --> E["sha256 -> revision"]
    C --> F["by_sha: digest -> 首个路径"]
```

`revision` 只与"路径集合 + 各文件内容"有关，因此目录改名、内容改动都会变，重新扫描无变化时取值相同。`Engine` 用它判断是否需要重发（见 [core_runtime_sync_engine](core_runtime/core_runtime_sync_engine.md)），`Index` 用每个文件的 blob 摘要做增量判断。

`Snapshot.read(digest)` 通过 `by_sha` 反查路径后读取真实字节，因此上层（`DocSet.from_blobs`、`Index.sync`）可以只传摘要而不必知道文件在哪。

### 写发布副本：sync_into

`Snapshot.sync_into(dest, prefix, hoist)` 把快照镜像到目标目录：

- `prefix` 非空时，文件写到 `dest/<prefix>/` 下；`hoist` 中的根文件（`docs.json`、`sun-loader.js`、`sun-style.css`、`sun-favicon.svg`）仍写在 `dest` 根上，因为 Mintlify 只读根上的 `docs.json` 并自动加载根上的脚本样式。
- 先删除目标里的 `.git`（文件或目录），避免发布副本被误当成仓库。
- 每个文件都做"目标不在根目录内就跳过"的校验，并在写入前比较内容，相同则不落盘。
- 写完后遍历目标目录，删除不在期望集合内的多余文件，最后清理空目录（跳过 `SKIP_DIRS`）。

这使发布目录成为一次快照的**精确镜像**：页面被删除或改名后，旧文件不会残留。

### 已发布快照的文档集：published_docset

`published_docset(root, prefix)` 从**已发布目录**（`data/snapshot`）重建 `DocSet`，供 `/sun/source`、`/sun/raw`、问答的"当前页面"逻辑使用。注意它先剥掉知识库前缀再套用 `.mintignore` 与排除规则，然后调用 `DocSet.prefixed(prefix)` 把前缀加回去——保证磁盘布局与逻辑路径一致。

## 文档清单：DocSet

`DocSet.__init__(tree, mintignore)` 用 `pathspec` 的 `GitIgnoreSpec` 过滤：

1. 只保留后缀在 `DOC_SUFFIXES = (".md", ".mdx")` 内的条目（大小写不敏感）；
2. 丢弃命中 `ALWAYS_EXCLUDED = ["snippets/", "node_modules/"]` 或 `.mintignore` 的路径。

其余方法：

| 方法 | 行为 |
| --- | --- |
| `from_blobs(tree, read)` | 用内存中的 `path → sha` 映射构造，并读取 `.mintignore` |
| `from_repo(repo, rev)` | 从 `GitRepo` 的某个提交构造（可选 git 路径） |
| `prefixed(prefix)` | 把每个路径加上 `prefix/`，不再重新套排除规则（调用方须已过滤） |
| `get(path)` | 规整路径后查摘要；`unquote` 一次以还原中文百分号编码 |
| `resolve_site_path(site_path)` | 把站点 URL 路径映射成文档路径 |

`resolve_site_path` 的候选顺序体现了 Mintlify 的约定：无扩展名时先试 `<base>.mdx`、`<base>.md`、`<base>/index.mdx`、`<base>/index.md`；根路径映射到 `index.mdx` / `index.md`；显式带 `.md` / `.mdx` 的路径优先原样命中。查询串会被丢弃，因此 `?` 之后的参数不影响解析。

路径规整函数 `_normalize_path` 是安全边界：任何 `..` 开头或含 `:` 的输入都返回 `None`，防止越权读取。

`extract_title(text, path)` 优先取 frontmatter 的 `title`（YAML 解析失败则忽略），否则退回文件名去扩展名——这也是"导航里显示原始文件名而不是被美化成空格"的来源。

`normalize_text` 去掉 BOM、把 CRLF 统一成 LF，是 `chunking`、`titles`、`extract_title` 的共同前置。

## 可选 git 源：GitRepo

`GitRepo` 是 `FileSource` 之外的另一条读取路径，签名为一层薄封装：

- `_run(*args)` 统一调用 `git -C <path>`，用 `CREATE_NO_WINDOW` 避免后台进程弹出控制台窗口；非零退出码转成 `GitError`（携带 stderr）。
- `rev_parse(ref)` 取提交号，ref 不存在时返回 `None` 而不是抛错。
- `list_tree(rev)` 用 `ls-tree -r -z --full-tree` 得到 `路径 → blob` 映射（只收 `blob` 类型）。
- `read_blob(sha)` 用 `cat-file blob` 读内容。
- `checkout_worktree(target, rev)`：目标已是工作树时 `checkout --detach --force` + `clean -fdq`，否则先 `worktree prune` 再 `worktree add --detach --force`。

当前运行时链路走 `FileSource`（README 明确"目录不必是 git 仓库"），`GitRepo` 与 `DocSet.from_repo` 保留给"按提交读取"的场景；两者输出同样的 `path → sha` 结构，因此对 `DocSet` 及其下游完全透明。

## 分块：chunk_markdown

`chunk_markdown(text, max_chars=1200)` 把一篇 Markdown 切成若干 `Chunk`：

```mermaid
flowchart TD
    A["normalize_text + 去掉 frontmatter"] --> B{"逐行扫描"}
    B -->|fence 内| C["原样保留，不识别标题"]
    B -->|MDX ESM 行 import/export| D["丢弃"]
    B -->|ATX 标题 # ~ ###| E["flush 上一节，更新标题栈"]
    B -->|普通行| F["去掉 JSX 标签后累积"]
    E --> B
    C --> B
    D --> B
    F --> B
    B --> G["flush：折叠 3 个以上空行并 strip"]
    G --> H["_split 按段落打包，超长硬切"]
    H --> I["Chunk(heading, text)"]
```

关键规则：

- **标题路径**：维护 `(level, title)` 栈，遇到同级或更高级标题时弹出，最终用 ` > ` 连接，形成"父节 > 子节"的可读定位，问答引用与 `Sources` 列表直接展示它。
- **只识别 1–3 级标题**（`HEADING` 正则），更深的标题被当作正文，避免片段被切得过碎。
- **代码围栏优先**：`in_fence` 期间不做标题识别、也不剥 JSX，保证代码块内容不被改写。
- **MDX 噪声清理**：`import` / `export` 行整行丢弃，行内 JSX 组件标签（形如 `<Note ...>`）用 `JSX_TAG` 删除。
- `_split` 先按 `\n\n` 段落贪心打包到 `max_chars`，单个超长段落再按字符硬切，保证不产生空片段。
- 空标题（页面开头没有标题的正文）也会产出一个 `heading == ""` 的片段。

## 索引与检索：Index

### 存储结构

`Index` 打开（必要时创建）一个 SQLite 文件，默认 `data/index.sqlite`：

| 表 | 列 | 用途 |
| --- | --- | --- |
| `meta` | `key`, `value` | 记录当前向量模型名，用于模型切换时失效旧向量 |
| `documents` | `path`, `blob`, `title` | 文档级清单；`blob` 为空串表示"内容待重建" |
| `chunks` | `id`, `path`, `position`, `heading`, `text`, `embedding` | 片段与向量（float32 字节）；`chunks_by_path` 索引支持按文档取片段 |

并发模型：`sqlite3.connect(check_same_thread=False)` 配一把 `threading.Lock`，所有读写都在锁内完成，因此可以在 FastAPI/Starlette 的工作线程（`anyio.to_thread`）中安全共享同一个 `Index` 实例。

### 增量同步：sync

```mermaid
flowchart TD
    A["sync(docs, read_blob)"] --> B["读出 documents 的 path -> blob"]
    B --> C["已消失的路径：删除 chunks 与 documents"]
    C --> D{"遍历 docs 中排序后的路径"}
    D --> E{"blob 与库中一致?"}
    E -->|是| D
    E -->|否| F["read_blob + extract_title + chunk_markdown"]
    F --> G["_embed 每批 EMBED_BATCH=10 条"]
    G -->|LLMError| H["report.failed[path] = 错误信息"]
    H --> D
    G --> I["事务内替换该文档的 chunks 与 documents 行"]
    I --> J["清空检索缓存"]
    J --> D
    D --> K["IndexReport(indexed, removed, failed)"]
```

- 嵌入输入由 `_embed_input(title, heading, text)` 拼成 `标题 / 小节\n正文`，把文件级与片段级上下文一并送进模型。
- `EMBED_BATCH = 10` 是因为常见嵌入服务（如百炼 `text-embedding-v4`）单次最多 10 条。
- 单篇文档嵌入失败只记录到 `IndexReport.failed` 并跳过，不影响其它文档；`IndexReport.ok` 因此为 `False`，`RunResult.ok` 也随之失败。
- 内容未变的文档完全不重建，`_cache` 只在真正写入时清空。
- `_apply_model()` 在构造时比对 `meta.embedding_model`：模型变了就清空所有 `documents.blob` 与 `chunks.embedding`，触发下一次 `sync` 全量重建，避免新旧向量混用。

### 检索流程：search

```mermaid
sequenceDiagram
    participant W as web/mcp/chat
    participant I as Index
    participant E as Embedder
    participant R as Reranker
    W->>I: search(query, limit, keyword_only, per_document)
    I->>I: _snapshot 读取 chunks 与归一化向量矩阵
    I->>I: _keyword 关键词打分
    alt 配置了向量模型且未强制 keyword_only
        I->>E: embed(model, [query])
        E-->>I: 查询向量
        I->>I: _vector 余弦相关度排序
        I->>I: _rrf 融合关键词与向量两路排名
    else 向量缺失或调用失败
        I->>I: 记录 warning 并只用关键词结果
    end
    opt 配置了重排模型
        I->>R: rerank(model, query, documents)
        R-->>I: 片段序号顺序
    end
    I->>I: _diverse 同小节去重、限制每篇文档条数
    I-->>W: SearchResult(hits, mode, reranked, warning)
```

各阶段细节：

- **`query_terms`**：小写化后取 `[a-z0-9_]+` 词，中文按 `[\u3400-\u9fff]+` 连续段切二元组（单字段保留单字），去重后最多 `MAX_TERMS = 16` 个词。
- **关键词打分**（`_keyword`）：正文中每个词的命中次数上限 5 次，标题与小节命中额外加 3 分，按分数降序、`chunk_id` 升序取前 `count` 条。
- **向量检索**（`_vector`）：`_snapshot` 时把每行向量归一化并堆成矩阵，查询向量也归一化，点积即余弦相似度；维度不一致时降级。
- **融合**（`_rrf`）：倒数排名融合 `1 / (RRF_K + rank + 1)`（`RRF_K = 60`），两路排名都会贡献分数。
- **重排**：候选片段拼成 `标题\n小节\n正文` 交给 `rerank()`；返回的序号被去重并前移，未返回的片段按原顺序补在后面。
- **多样性**（`_diverse`）：`per_document` 为真时，同一 `(path, heading)` 只保留最靠前的一条，且每篇文档最多取 `per_document` 条。
- **模式判定**：`mode` 取 `"hybrid"`（向量检索真的参与了融合）或 `"keyword"`。`limit` 被夹到 `1..50`，候选数至少 `CANDIDATES = 20`。

降级行为统一走 `SearchResult.warning`，而不是抛异常：

| 情形 | warning |
| --- | --- |
| 已配置向量模型但索引尚无向量 | `向量索引尚未建立，本次只用关键词检索` |
| 查询向量请求失败 | `查询向量生成失败，已退回关键词检索：…` |
| 查询向量与索引维度不一致 | `查询向量维度与索引不一致，已退回关键词检索` |
| 重排请求失败 | `重排失败，保持融合顺序：…` |

多条 warning 用 `；` 连接。上层（`chat.search_payload`、`mcp_server.search_docs`）会把 `warning` 原样透出。

### 其余查询接口

| 方法 | 用途 |
| --- | --- |
| `list_documents(query="", limit=50)` | 已索引文档的 `path` / `title`，按路径排序；`query` 按空格拆词，每个词都必须出现在标题或路径里（用于"引用更多文档"的搜索框） |
| `page_chunks(path, n)` | 取某篇文档前 `n` 个片段，问答里"当前页面"和"用户指定引用的文档"走这条路 |
| `stats()` | 文档数、片段数、已嵌入片段数、当前向量模型名，`/sun/health` 直接展示 |
| `mode` | 属性，等价于 `"hybrid"` / `"keyword"` |

## 只读知识视图：KnowledgeBase

`KnowledgeBase(root)` 是 AI 助手工具与 MCP 端点的唯一文件访问入口，构造时用 `iter_files` 扫出清单并在整个生命周期内冻结（发布换新快照后需要重新构造实例）。

```mermaid
flowchart TD
    A["模型给出的 path"] --> B{"normalize_path"}
    B -->|盘符 / UNC / 含冒号 / 含 .. / 空字节| X["NOT_FOUND"]
    B -->|规整为 a/b/c| C{"在打开时扫出的清单里?"}
    C -->|否| X
    C -->|是| D["read_bytes + 根目录约束校验"]
    D -->|读不到| X
    D --> E{"能按 UTF-8 解码?"}
    E -->|否| F["二进制文件提示：只能列出，不能读取内容"]
    E -->|是| G["按 offset 取最多 MAX_READ_CHARS 字符"]
    G --> H["path / content / total_chars / next_offset"]
    G --> I{"后缀是 .md 或 .mdx"}
    I -->|是| J["附带 title"]
```

安全设计集中在三点：

1. **清单驱动**：只认打开时扫出的相对路径集合，不做任何"按路径去磁盘找"的尝试。
2. **统一错误**：越界、不存在、读失败一律返回同一条 `NOT_FOUND` 文案，不泄露目录外是否存在。
3. **无写入能力**：类上没有写文件/删除/执行方法的任何入口，模型请求别的工具名只会得到"不支持"。

`list_files(prefix="", limit=200)`：按大小写不敏感排序返回 `{files: [{path, type}], total, truncated}`，`type` 为 `doc`（`.md`/`.mdx`）或 `file`；`limit` 夹到 `1..MAX_LIST(200)`，非整数时用默认值。

`read_file(path, offset=0)`：一次最多 `MAX_READ_CHARS = 20000` 字符，`next_offset` 为 `None` 表示已读完；文档额外带上 `title`，让问答能把工具读到的文件编入 `Sources`。

## 发布期加工：titles、links、navigation、library

这四个文件不参与索引，只在发布副本上工作，由 `prepare_publish()` 按顺序调用（详见 [web_publishing](../external_interfaces_and_integrations/web_publishing.md)）：

```mermaid
flowchart LR
    A["sync_into 写入发布目录，prefix 为 slug"] --> B["ensure_titles"]
    B --> C["hide_duplicate_headings"]
    C --> D["rewrite_doc_links"]
    D --> E["apply_navigation"]
    E --> F["apply_branding"]
```

### titles

- `_has_title(body)`：YAML 解析 frontmatter，`title` 或 `sidebarTitle` 任一为非空字符串即视为已有标题；解析失败返回 `None`（表示"无法判断"，调用方应放弃修改）。
- `_with_title(text, stem)`：已有标题或前言解析不了时返回 `None`；没有 frontmatter 时新建一段 `---\ntitle: "..."\n---`，保留原有 BOM 与换行风格（CRLF/LF）；有 frontmatter 时把 `title:` 插入到 body 起始位置。标题值用 `json.dumps` 转义，中英文都可安全写入。
- `_without_duplicate_heading(text, stem)`：正文（跳过 frontmatter 和空行）第一行若是 ATX 标题且文本等于文件名去扩展名，就删掉这一行及其后紧跟的一个空行，避免与页头标题叠成两行。
- `ensure_titles` / `hide_duplicate_headings` 返回改动文件数，读写异常只告警不中断发布。

### links

- `_is_doc_url(url, stems)`：只认以单个 `/` 开头的站内绝对路径；以 `/` 结尾或为空的一律不算；先剥掉 `.md` / `.mdx`，再把 `body` 与 `body/index` 两种形态拿去和"文档路径去扩展名"集合比对，命中才算"指向本知识库的页面"。
- `rewrite_text(text, slug, doc_paths)`：逐行处理，遇到 ``` 或 ~~~ 围栏就整段跳过（代码块里的路径不改）；已经是 `/<slug>` 或 `/<slug>/...` 的链接跳过（幂等）；`//` 开头的协议相对地址跳过；其余命中链接改写为 `/<slug>` + 原 URL + 原 `#锚点`/`?查询`。
- `rewrite_doc_links(content_root, doc_paths, slug)`：只改 `content_root` 下的副本，返回改动文件数；解码失败或写入失败的文件静默跳过。

### navigation

`navigation` 负责把 `docs.json` 里的 `sundocs.tabs` 展开成 Mintlify 的 `navigation.tabs`，用 `_Node` 构树：

- `_parse_tab` 接受两种写法：路径字符串，或 `{path, name}` 对象；其它写法产出警告文本而不是异常。
- `_subtree(doc_paths, parts)`：按目录前缀收集页面，构建 `_Node`（`pages` 集合 + `dirs` 子树）；该目录没有页面时返回 `None`。
- `_items` 的排序：`index` 永远第一，其后按名称大小写不敏感排序，同类中页面排在文件夹之前。
- `_group_entries`：文件夹内有页面时输出一个普通分组；只有子文件夹时**折叠**，把分组名写成 `父/子`（多层递归展开），避免出现空壳分组。
- `_prefix_tree`：给页面路径加知识库前缀，分组名保持不变。
- `build_tabs(...)` 返回 `(tabs, warnings)`；`apply_navigation(...)` 读取发布目录的 `docs.json`，`pop("sundocs")` 后写回 `navigation`，任何失败（读不到、顶层不是对象、没有可用标签页）都只收集警告并保留原 `navigation`，从不抛异常。
- `nav_menu(navigation)` 生成顶部标签页的悬浮目录：某个标签页下有两个及以上文件夹分组时，列出每个分组的 `name`、`N 个页面` 描述、第一篇文档的 URL（`_page_href` 去掉尾部 `index` 并做百分号编码）以及全部页面列表；由 `/sun/nav` 使用。

### library

- `path_slug(name)`：空白折叠成单个下划线，`/` 与 `\` 换成下划线；空串、`.`、`..` 或含 `\0 <>:"|?*` 时返回空串（由调用方退回 `"docs"`）。
- `library_names(root, folder_name)`：返回 `(飞书节点标题, URL 前缀)`，两者都来自文档目录文件夹原名；`root` 只为保持调用签名。
- `read_prefix_slug` / `write_prefix_slug`：把当前前缀持久化到 `data/library-prefix`。`Engine` 用它判断"内容没变但前缀变了"也需要重发，从而完成无前缀到有前缀布局的迁移。

## 端到端数据流

```mermaid
flowchart TD
    A["文档目录"] -->|"FileSource.scan"| B["Snapshot：files / revision / by_sha"]
    B -->|"DocSet.from_blobs"| C["DocSet：.md/.mdx 清单"]
    C -->|"prefixed(slug)"| D["带知识库前缀的清单"]
    D -->|"Index.sync"| E["index.sqlite：documents + chunks + 向量"]
    B -->|"sync_into(prefix, hoist)"| F["data/snapshot 与 data/publish"]
    F -->|"published_docset"| G["发布副本的 DocSet"]
    G -->|"/sun/source、/sun/raw、问答当前页"| H["HTTP 接口"]
    E -->|"search / page_chunks / list_documents"| H
    E -->|"search"| I["MCP search"]
    F -->|"KnowledgeBase"| J["问答工具 list_files / read_file 与 MCP list_files / read"]
    F -->|"titles / links / navigation"| K["Mintlify 渲染的站点"]
    C -->|"desired_nodes"| L["飞书同步"]
```

一句话概括两种"消费形态"：

- **片段形态**（`Index`）：用于检索和问答，回答里带 `[编号]` 引用与小节定位。
- **文件形态**（`KnowledgeBase` + `published_docset`）：用于列目录、读全文、`/sun/raw` 取 Markdown 原文。

两者都从同一份 `Snapshot` 派生，但**刷新时机不同**：索引在每次成功的 `Engine.run()` 后更新；`KnowledgeBase` 的清单在构造时冻结，所以问答的读取窗口始终对应"最近一次发布"的内容。

## 配置与开关

| 配置项 | 位置 | 影响 |
| --- | --- | --- |
| `SUNDOCS_REPO_PATH` | `sundocs.env` | 文档目录，`FileSource` 的根 |
| `EMBEDDING_MODEL` / `EMBEDDING_API_BASE` / `EMBEDDING_API_KEY` | `sundocs.env` | 决定 `Index.mode` 是 `hybrid` 还是 `keyword`；为空时完全不建向量 |
| `EMBEDDING_INPUT_FORMAT` | `sundocs.env` | `text` 或 `blocks`，决定嵌入请求的 `input` 形态 |
| `RERANK_ENABLED` / `RERANK_MODEL` | `sundocs.env` | 是否在融合后再调重排 |
| `sundocs.tabs` | 文档目录 `docs.json` | 生成 `navigation.tabs`，发布后该字段被移除 |
| `sundocs.exclude` | 文档目录 `docs.json` | 目录级排除，发布、导航、检索、问答、MCP 全部生效 |
| `.mintignore` | 文档目录根 | 文件级排除，只影响 `DocSet`（影响发布、索引、飞书），不影响 `KnowledgeBase` 的列目录 |

配置加载与校验见 [core_runtime_configuration](core_runtime/core_runtime_configuration.md)。

## 维护要点

- **新增排除能力**：目录级排除加在 `load_exclude_dirs()`（同时被 `iter_files` 与 `published_docset` 复用）；文件级排除保持在 `DocSet` 的 pathspec 内，避免两处规则漂移。
- **换嵌入模型**：直接改配置即可，`_apply_model()` 会自动作废旧向量并在下次 `sync` 全量重建；但重建期间检索会以 `keyword` 模式工作并给出 warning。
- **调整片段粒度**：`chunk_markdown(max_chars=...)` 是唯一入口（默认 1200），改大改小都需要重新索引；标题层级上限由 `HEADING` 正则决定。
- **新增检索信号**：`search()` 的融合是 `_rrf` 接受任意多路排名，增加一路只需产出 `list[chunk_id]` 并 `rankings.append(...)`；随后仍由 `_diverse` 统一截断。
- **幂等性要求**：`titles`、`links`、`navigation` 三步都按"可重复执行"设计（已有标题就跳过、已有前缀就跳过、`sundocs` 字段用完即删），因此在 `prepare_for_serve()` 里可以每次启动都跑一遍。
- **错误处理约定**：采集与发布阶段的异常尽量降级为 `warnings` 或 `IndexReport.failed`，只有 `GitError` 和 `LLMError` 会以异常形式向上抛，由 `Engine`/调用方转成结构化结果。

## 相关页面

- 上级：[core_engine_and_document_processing](../core_engine_and_document_processing.md)
- 调用方：[core_runtime_sync_engine](core_runtime/core_runtime_sync_engine.md)、[core_runtime_configuration](core_runtime/core_runtime_configuration.md)
- 消费方：[web_publishing](../external_interfaces_and_integrations/web_publishing.md)、[ai_services](../external_interfaces_and_integrations/ai_services.md)、[feishu_integration](../external_interfaces_and_integrations/feishu_integration.md)

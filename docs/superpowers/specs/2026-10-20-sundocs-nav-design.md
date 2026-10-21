# SunDocs 顶栏按钮与目录大导航设计

日期：2026-10-20

两项改动：顶栏的 AI 入口按钮改成与 Mintlify 原生搜索框同一风格（图标 + 英文 + 快捷键）；发布时按文档仓库的目录结构自动生成 Mintlify 的顶部标签页（大导航）和左侧分组导航。

本文是 [页面组件设计](2026-10-20-sundocs-widget-design.md) 的增量，未提到的部分保持原设计不变。

## 一、顶栏 AI 入口按钮

### 背景

宽屏下 Mintlify 原生搜索框显示为放大镜图标、"Search..."、右侧"Ctrl K"。旁边 SunDocs 的入口按钮显示"问 AI"，高度、描边、字号都和搜索框不一致。

实测 `#search-bar-entry` 的样式：高 36px，圆角 12px，无边框、用 1px ring（`gray-400` 30% 透明度，悬停 `gray-600` 30%），背景 `background-light`，左内边距 14px、右 12px，图标与文字间距 8px，文字 14px 常规灰色（`rgb(112,116,115)`），快捷键 12px 半粗体同色。

### 设计

- `AskButton` 的顶栏形态改为与上述样式一致；深色模式在实现时按同样方式实测 Mintlify 深色下的取值后对齐。
- 按钮内容：左侧 ✦ 图标（lucide `Sparkles`，16px）+ "Ask Assistant"，右侧快捷键提示。快捷键提示在 Mac（`navigator.platform` / `userAgent` 含 Mac、iPhone、iPad）上显示"⌘I"，其他平台显示"Ctrl+I"。
- `aria-label` 保持中文"问 AI"，便于读屏。
- 新增全局快捷键：Ctrl+I（Mac 上 ⌘I），不带 Shift / Alt，在捕获阶段监听 `keydown`，`preventDefault` 后切换侧栏开合。输入框里同样生效，与 Mintlify 的 Ctrl+K 一致。
- 窄屏右下角的悬浮按钮使用同样的图标和"Ask Assistant"文字，不显示快捷键。
- 搜索框是 Mintlify 原生组件，不改。正文选中文字后浮出的"问 AI"按钮不改。

### 测试

- 单测：快捷键 Ctrl+I / ⌘I 切换侧栏；带 Shift 或 Alt 时不触发；快捷键文字按平台显示。
- 浏览器实测：宽屏浅色、深色下与搜索框并排截图，高度、圆角、描边、字号一致。

## 二、目录生成大导航

### 背景

Mintlify 原生支持顶部标签页：`docs.json` 的 `navigation.tabs[]`，每个标签页下是 `groups[]`，分组的 `pages` 里可以混合页面路径和嵌套分组。顶层分组始终展开、不能折叠；嵌套分组可以折叠，`expanded` 缺省为折叠，当前页所在的分组由 Mintlify 自动展开。

现在文档作者需要手写 `navigation`，目录结构改了就要同步改 `docs.json`。

### 配置

在文档仓库的 `docs.json` 中加一个 SunDocs 专用字段：

```json
{
  "sundocs": { "tabs": ["guides", "api/v2"] }
}
```

- `tabs` 列出要做成大导航的文件夹，路径相对仓库根目录，可以多级。列表顺序就是标签页顺序。
- 有 `sundocs.tabs` 时，发布出去的 `docs.json` 中 `navigation` 被整个替换为生成结果；文档仓库里手写的 `navigation` 不再生效。
- 没有 `sundocs` 字段时，`docs.json` 原样发布，与现在一致。
- 发布出去的 `docs.json` 总是去掉 `sundocs` 字段，Mintlify 看不到它。

### 生成时机

与安装 `sun-loader.js` 相同：每次把某个版本检出到 `data\publish` 之后（`engine.py` 的发布步骤和 `cli.py` 启动时），改写 `data\publish\docs.json`。文件列表取自该版本的 `DocSet`，沿用现有过滤：只收 `.md` / `.mdx`，跳过 `snippets/`、`node_modules/` 和 `.mintignore` 中的条目。改动随提交生效，不需要重启。

### 映射规则

以 `tabs: ["guides"]`、以下目录为例：

```
guides/
  index.mdx
  入门/
    安装.mdx
    配置.mdx
  进阶/
    index.mdx
    缓存.mdx
    部署/
      docker.mdx
      裸机.mdx
```

生成：

```json
{
  "tabs": [
    {
      "tab": "guides",
      "groups": [
        { "group": "guides", "pages": ["guides/index"] },
        { "group": "入门", "pages": ["guides/入门/安装", "guides/入门/配置"] },
        {
          "group": "进阶",
          "pages": [
            "guides/进阶/index",
            "guides/进阶/缓存",
            { "group": "部署", "pages": ["guides/进阶/部署/docker", "guides/进阶/部署/裸机"] }
          ]
        }
      ]
    }
  ]
}
```

- **标签页**：`tabs` 中每个文件夹一个标签页，名称取路径最后一段，原样显示；标签页顺序就是 `tabs` 列表的顺序，不做排序。
- **顶层分组**：标签页文件夹下的每个子文件夹一个分组（左侧的分组标题，不可折叠）。
- **直接页面**：直接位于标签页文件夹里的页面，放进一个以标签页名称命名的分组，排在所有分组最前。没有直接页面就不生成这个分组。
- **嵌套分组**：更深层的子文件夹在父分组的 `pages` 中生成嵌套分组（可折叠，默认折叠，不写 `expanded`）。
- **页面路径**：相对仓库根目录、去掉 `.md` / `.mdx` 后缀，使用 `/` 分隔。页面在侧栏的显示名由 Mintlify 从 frontmatter 的 `title`（或 `sidebarTitle`）读取。
- **index**：文件夹里的 `index.mdx` / `index.md` 排在该层第一位。
- **空文件夹**：不含任何页面（含子孙）的文件夹不生成分组。

### 名称与排序

- 左侧导航就是目录和文件名顺序：同一层里页面与子文件夹混合，按去掉后缀的名称排序（不区分大小写，纯字符串比较），`index` 除外，始终排第一。
- 文件夹名原样作为分组名，不识别、不去除数字前缀；需要控制顺序的话，自行在名称里加前缀（会原样显示在分组名里）。
- 标签页顺序见上，只由 `tabs` 列表决定。

### 异常处理

- `docs.json` 不存在或不是合法 JSON：不改写，记一条警告日志。
- `sundocs` 不是对象、`tabs` 不是字符串列表：去掉 `sundocs` 字段，`navigation` 保持原样，记警告。
- 某个列出的文件夹不存在、路径非法（含 `..` 或盘符）或不含页面：跳过该标签页，记警告。
- 所有标签页都被跳过：`navigation` 保持原样，记警告。
- 不在任何标签页下的页面不进导航，但仍可通过网址访问（例如仓库根目录的 `index.mdx` 首页）。

### 模块划分

- 新增 `sundocs/navigation.py`：
  - `build_tabs(doc_paths, tab_dirs) -> (tabs, warnings)`：纯函数，从文档路径列表生成 `tabs` 结构。
  - `apply_navigation(publish_dir, doc_paths) -> list[str]`：读取并改写发布目录的 `docs.json`，返回警告。
- `engine.py` 和 `cli.py` 中在 `install_loader` 之后调用 `apply_navigation`，警告写入日志。

### 测试

- `build_tabs` 单测：按名称排序且保留数字前缀原样、直接页面分组、嵌套分组、`index` 优先、空文件夹、多级标签页路径、缺失和非法路径。
- `apply_navigation` 单测：替换 `navigation` 并去掉 `sundocs`、无 `sundocs` 时不变、非法 JSON 与非法配置、全部跳过。
- 引擎集成测试：一次发布后 `data\publish\docs.json` 被改写。
- 示例仓库 `sundocs-docs-sample` 改成两个标签页、含嵌套目录，在浏览器中实测顶部标签页、分组标题和折叠效果，并更新 README 说明配置写法。

## 非目标

- 不支持为标签页、分组配置图标、显示名覆盖或外链；需要时再加。
- 不生成 `anchors`、`dropdowns`、`versions` 等其他导航形态。
- 不改页面网址。
- 不识别数字前缀，不按数字排序，也不去掉前缀。

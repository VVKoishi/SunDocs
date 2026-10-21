# SunDocs 页面组件设计：AI 侧栏与搜索面板

日期：2026-10-20

在 Mintlify 渲染出的文档站上，由 SunDocs 注入一套自己的页面组件：右侧可调宽度的 AI 对话侧栏，以及替换 Mintlify 原搜索的 Ctrl+K 搜索弹窗。同时修复非 HTTPS 访问时复制按钮不可用的问题，并去掉上下文菜单里跳转新页面的"向 AI 提问"。

本文是 [SunDocs 设计](2026-10-20-sundocs-design.md) 的增量，未提到的部分保持原设计不变。

## 背景

- 上下文菜单里的"向 AI 提问"会跳到独立的 `/sun/chat` 页面，离开了正在看的文档，体验差。
- Mintlify 的搜索在 `mint dev` 下需要 `mint login` 才能用，页面上显示"Run mint login in the cli to activate search"。原设计不使用 Mintlify 云端，所以这个搜索框实际不可用。
- Mintlify 的 "Copy page" 和 "Copy MCP Server" 用的是 `navigator.clipboard`，只在安全上下文（HTTPS 或 localhost）里存在。局域网同事经 `http://<IP>:8000` 访问时，复制失败。
- 预验证结果：`mint dev` 会把内容目录（即 `data\publish`）里的 `.js` 文件自动注入每个页面。所以 SunDocs 可以在不修改文档仓库的前提下往页面里加脚本。

## 目标

- 顶栏搜索框旁边有"问 AI"按钮，点击后在页面右侧打开对话侧栏，正文让出位置，不被遮挡。
- 侧栏自动把当前页面作为上下文，在输入框上方显示可移除的"当前页面"标签；页面切换时标签跟着更新。
- 在正文里选中文字后浮出"问 AI"按钮，点击后选中内容作为引用块进入输入框。
- 回答流式显示，并列出引用来源，点击来源在本站内跳转。
- 点击 Mintlify 搜索框或按 Ctrl+K，打开 SunDocs 的搜索弹窗；结果来自本地索引；弹窗中有"问 AI：<关键词>"一行，点击后在侧栏里直接提问。
- 经局域网 IP（非 HTTPS）访问时，"Copy page"和"Copy MCP Server"都能复制成功。
- 上下文菜单不再有"向 AI 提问"。

## 非目标

- 不使用 Algolia 或任何外部搜索、对话服务；所有前端资源都在本机提供，不访问 CDN。
- 不做账号体系和服务端会话存储；对话只保存在浏览器当前标签页的 sessionStorage 里。
- 不改 Mintlify 本身，也不要求文档仓库添加任何文件。
- 不删除 `/sun/chat` 独立页面，保留它作为直接链接时的备用入口。
- 移动端只保证可用（侧栏全屏覆盖），不做专门的适配设计。

## 选型

| 用途 | 选用 | 许可 |
| --- | --- | --- |
| 对话侧栏 | assistant-ui（`@assistant-ui/react`，配合它的 Thread、AssistantSidebar 组件和 `useLocalRuntime`） | MIT |
| 搜索弹窗 | DocSearch v4（`@docsearch/react`） | MIT |
| 构建 | Vite + React + Tailwind | MIT |

考虑过但没有采用的方案：

- Deep Chat 加自写抽屉：不需要构建，但对话样式偏通用聊天，贴近文档站视觉需要大量手调样式。
- DocSearch 官方侧栏 `@docsearch/sidepanel-js`：后端固定是 Algolia Ask AI 或 Agent Studio，需要伪造对方协议，并且无法展示"当前页面"标签和引用块。

## 架构

```
浏览器（文档页）
  ├─ Mintlify 页面（mint dev 渲染）
  └─ sun-loader.js（mint 自动注入，来自 data\publish）
        ├─ 剪贴板兜底（仅非安全上下文）
        └─ 加载 /sun/static/widget/sun-widget.js
              └─ Shadow DOM 根节点
                    ├─ 搜索弹窗（DocSearch，数据来自 /sun/search）
                    ├─ "问 AI"按钮（插入 Mintlify 顶栏）
                    ├─ 选中文字浮钮
                    └─ 对话侧栏（assistant-ui，数据来自 /sun/chat/api）
```

### 前端工程

- 仓库新增 `web/` 目录，存放 `package.json`、Vite 配置和源码。
- 构建产物输出到 `sundocs/static/widget/`，包括 `sun-widget.js` 和 `sun-widget.css`，并提交进仓库。日常运行不需要 Node；修改前端后用 `bin\node22` 执行构建。
- 所有依赖都打包进产物，运行时不访问外网。
- README 补充前端构建说明。

### 注入

- 引擎每次把发布版本检出到 `data\publish` 之后（`checkout_worktree` 会执行 `git clean`），写入 `sun-loader.js`。`sundocs start` 初次检出后也执行同样的写入。
- `sun-loader.js` 内容固定、体积很小，负责两件事：
  1. 剪贴板兜底：`window.isSecureContext` 为假且 `navigator.clipboard` 不存在时，定义一个 `navigator.clipboard`，提供 `writeText` 和 `write` 两个方法。`write` 只取 `text/plain`。实现方式是隐藏文本框加 `document.execCommand('copy')`。
  2. 以 `<script>` 加载 `/sun/static/widget/sun-widget.js`。CSS 由 widget 在各自的 Shadow 根节点里用 `<link>` 加载（Shadow DOM 不继承文档 `<head>` 里的样式）。
- 如果文档仓库自己有同名文件 `sun-loader.js`，会被覆盖。README 说明这个文件名是保留名。

### 样式隔离

- 组件挂载在 `document.body` 下的一个宿主元素里，使用 Shadow DOM（open 模式）；CSS 注入到 Shadow DOM 内。
- assistant-ui 和 DocSearch 的弹层统一挂载到 Shadow DOM 内的容器，不挂到 `document.body`。
- "问 AI"按钮必须插入 Mintlify 顶栏，所以它单独使用一个小的 Shadow 宿主，放在 Mintlify 搜索按钮的后面。
- 主题跟随 Mintlify：读取 `<html>` 的 `dark` 类，并监听它的变化。

## 行为

### 搜索

- 在捕获阶段监听两件事：一是对 Mintlify 搜索按钮（`button[aria-label="Open search"]`，找不到时退回到匹配"Search"文案的顶栏按钮）的点击；二是 Ctrl+K / ⌘K。拦截后阻止 Mintlify 默认行为，打开 DocSearch 弹窗。
- DocSearch 的 `transformSearchClient` 返回一个自定义客户端，它的 `search` 改为请求 `GET /sun/search?q=<关键词>&limit=20`，把结果转成 Algolia 的响应格式。`appId` 和 `apiKey` 填占位值，不会发出任何访问 Algolia 的请求。
- 结果分级：一级是文档标题，二级起是章节路径（`a > b > c` 拆成 lvl1、lvl2……），正文摘要作为 content。
- 弹窗配置 `askAi` 并使用 `interceptAskAiEvent`，拦截"问 AI"事件：打开侧栏，以当前关键词作为问题直接发送，然后关闭弹窗。
- 界面文案使用中文翻译（`translations`）。
- 最近搜索保存在 localStorage 里（DocSearch 默认行为）。

### 对话侧栏

- 打开方式有三种：顶栏"问 AI"按钮、搜索弹窗里的"问 AI"、选中文字浮钮。
- 布局：
  - 宽屏下侧栏固定在右侧，默认宽 400px，可以拖动调整，范围 320 到 720px，宽度记在 localStorage。
  - 打开时给 `document.body` 加右侧留白，正文随之左移；关闭时恢复。
  - 窄屏（小于 768px）下侧栏全屏覆盖。
- 当前页面上下文：
  - 侧栏打开时，读取当前路径和页面标题（`h1`，取不到时用 `document.title`），在输入框上方显示"当前页面：《标题》"标签，带 × 移除按钮。
  - Mintlify 是单页应用，切换页面不会刷新。通过包装 `history.pushState`、`replaceState` 并监听 `popstate` 来感知路由变化，变化后刷新标签。之前移除过的标签在换页后重新出现。
  - 发送时，如果标签还在，请求里带上 `page`（当前路径）。
- 选中引用：
  - 在 Mintlify 正文容器内（找不到正文容器时退回到 `main`）选中非空文字后，在选区上方浮出"问 AI"按钮；滚动或选区消失时隐藏。
  - 点击后先打开侧栏，再调用 `composer.setQuote` 把选中内容作为引用块放进输入框，并清除页面选区。
  - 选中内容超过 2000 字时截断，并在末尾加"…"。
- 消息与来源：
  - 自定义 `ChatModelAdapter`，把对话历史、`page`、`quote` 以 POST 发给 `/sun/chat/api`，再把 SSE 事件映射成 assistant-ui 的消息内容：`delta` 追加正文，`sources` 生成来源列表，`error` 显示错误，`done` 结束。
  - 停止按钮通过 `abortSignal` 中断请求。
  - 来源以链接展示，点击后用 `history.pushState` 加 `popstate` 让 Mintlify 在站内切换页面，失败时退回普通跳转。
- 会话持久化：
  - 当前会话保存在 sessionStorage 里，刷新页面后恢复，关闭标签页即清空。
  - 侧栏顶部有"新对话"按钮。

### 去掉"向 AI 提问"

- 示例仓库 `docs.json` 的 `contextual.options` 删除自定义的"向 AI 提问"项，保留 `copy`、`view`、`mcp` 三项。
- README 中相应的配置说明改为介绍侧栏。

## 后端改动

### `GET /sun/search`

- 参数：`q` 必填，`limit` 可选（默认 20，最大 50）。
- 复用 `index.search`，返回：

```json
{
  "hits": [
    {
      "path": "guides/start.mdx",
      "url": "/guides/start",
      "title": "快速开始",
      "heading": "安装",
      "snippet": "运行 sundocs start ……"
    }
  ],
  "mode": "keyword"
}
```

- `url` 由文档路径换算出站内路径（去掉扩展名，`index` 映射成目录本身），和 `DocSet` 现有的换算规则一致。
- `q` 为空时返回空列表；索引不可用时返回 503，并附错误说明。
- 只读，局域网可访问（经过 Caddy 的 `/sun/*` 规则）。

### `POST /sun/chat/api`

- 请求体新增可选字段 `quote`（字符串，最长 2000 字，超出部分截断）。
- 有 `quote` 时，用户问题前拼上一段"用户引用了页面中的这段内容：……"。检索用的查询词仍然只用问题本身。
- 其他行为不变。

### `/sun/static/*`

- 从 `sundocs/static/` 提供静态文件。设置正确的 Content-Type，缓存策略为 `no-cache`（允许协商缓存）。
- Caddy 现有的 `/sun/*` 反向代理规则已经覆盖，不需要改。

## 异常处理

- 没配 LLM Key：侧栏照常打开，发送后显示后端 503 返回的"问答未配置"提示，不报前端异常。
- 搜索接口出错：弹窗显示"搜索暂不可用"，不影响页面其他部分。
- widget 加载失败：`sun-loader.js` 只在 widget 成功初始化后才开始拦截搜索，所以加载失败时 Mintlify 原有功能保持原样。剪贴板兜底独立生效。
- Mintlify 页面结构变化，导致找不到顶栏或搜索按钮：
  - "问 AI"按钮改为在右下角显示一个悬浮按钮兜底；
  - Ctrl+K 拦截照常生效；
  - 浏览器控制台输出一条警告。

## 测试

- Python（pytest）：
  - `/sun/search`：结果格式、站内路径换算、空查询、`limit` 上限。
  - `/sun/chat/api` 的 `quote`：拼进提示词、截断、不影响检索查询词。
  - 发布后 `data\publish` 里存在 `sun-loader.js`，内容正确，`git clean` 之后会重新写入。
  - `/sun/static` 能返回 widget 文件，Content-Type 正确。
- 前端（Vitest）：
  - SSE 流解析，以及到 assistant-ui 消息内容的映射，包括 `error` 和中断。
  - `/sun/search` 结果到 DocSearch 结果格式的转换。
  - 剪贴板兜底的 `write` 和 `writeText`。
- 端到端（本机浏览器手工验收）：
  - 经 localhost 和局域网 IP 各走一遍：Ctrl+K 搜索、点击结果跳转、搜索框里的"问 AI"、顶栏"问 AI"、当前页面标签的移除与换页更新、选中引用、Copy page、Copy MCP Server。
  - 没配 LLM Key 时的提示。
  - 深色模式。

## 风险与预案

- assistant-ui 和 Radix 的弹层在 Shadow DOM 里的表现：实施计划第一个任务先做原型验证。不行的话改为不用 Shadow DOM，所有样式加统一前缀，并关闭 Tailwind 的全局基础样式。
- Mintlify 升级导致选择器失效：选择器集中在一个模块里，有兜底行为（见"异常处理"）。mint 版本由 `bin\mint` 固定，不会自动升级。
- 产物体积：React、assistant-ui、DocSearch 合计预计压缩后几百 KB，局域网内可以接受。构建时输出体积报告。

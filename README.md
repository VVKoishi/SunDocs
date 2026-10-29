# SunDocs

本机一个文档目录 → 局域网 Mintlify 文档站 + 网页问答 + 只读 MCP + 可选飞书同步。目录不必是 git 仓库。

## 安装（只需一次）

1. 安装 Git 和 Python 3.11：`winget install --id Python.Python.3.11 -e --scope user`
2. 下载 Caddy：
   `Invoke-WebRequest "https://caddyserver.com/api/download?os=windows&arch=amd64" -OutFile bin\caddy.exe`
3. 放置 Node 22 便携版（Mintlify CLI 不兼容 Node 26，不要用系统 Node）：
   从 `https://nodejs.org/dist/` 下载 `node-v22.x.x-win-x64.zip`，解压后把目录重命名为 `bin\node22`。
4. 用这份 Node 安装 Mintlify CLI：
   ```powershell
   $env:PATH = "$PWD\bin\node22;$env:PATH"
   npm i -g mint --prefix bin\mint --allow-scripts=keytar,sharp,esbuild,@scarf/scarf
   ```
5. 安装 sundocs：`py -3.11 -m venv .venv; .\.venv\Scripts\python -m pip install -e .`
   装完 `sundocs` 命令就在 `.venv\Scripts\` 里。想在任意终端直接敲 `sundocs`，把该目录加进 PATH：
   ```powershell
   [Environment]::SetEnvironmentVariable("PATH", "$env:PATH;$PWD\.venv\Scripts", "User")
   ```
   然后把项目目录记一次 `sundocs use D:\code\sundocs`，之后在任何目录都能直接运行 `sundocs sync`、`sundocs status` 等命令。
6. 复制 `sundocs.env.example` 为 `sundocs.env` 并填写。
7. 放行局域网端口（以管理员身份运行）：
   `New-NetFirewallRule -DisplayName "SunDocs" -Direction Inbound -Protocol TCP -LocalPort 80 -Action Allow`
   mint 的 19732 端口不要放行（内部端口都在 19731/19732，避开 3333、8765 这类常被其他工具占用的号）。
   首次运行时 Windows 可能弹出"允许 node.exe / caddy.exe 访问网络"的对话框，选"取消"即可（只需要上面这条 80 端口规则）。如果已经点了允许，到"高级安全 Windows Defender 防火墙 → 入站规则"中删除针对 node.exe / caddy.exe 的程序规则。

首次运行 `mint dev` 会把渲染包下载到 `%USERPROFILE%\.mintlify`，之后离线也能使用。

## 文档目录

`SUNDOCS_REPO_PATH` 指向这个目录。SunDocs 直接读目录里的文件，不看 git 提交，也不要求目录里有 `.git`。进程启动时会同步一次，之后默认在本机时区每天 0 点再同步。要立刻更新时，在本机运行 `sundocs sync`（等价于 `POST http://127.0.0.1:19731/sun/sync`，只接受本机调用）；这个命令会等这一次同步跑完，然后列出改了哪些文档、删了哪些、哪些建索引失败，以及飞书那边新建/更新/归档的篇数。服务没在运行时它会先自动拉起再同步。如果要改成固定间隔，设置 `SUNDOCS_POLL_INTERVAL_SECONDS`（单位秒）。

## 文档目录里的配置

`docs.json` 放在文档目录根下，上下文菜单只开以下几项，不要启用 `assistant`、`chatgpt`、`claude` 等指向公网 AI 的选项：

```json
"contextual": {
  "options": ["copy", "view", "mcp"]
}
```

AI 提问的入口由 SunDocs 的页面组件提供（见下文），不需要在菜单里另加一项。

文档目录根下的 `sun-loader.js` 是保留文件名：SunDocs 每次发布都会写入这个文件，目录里同名的文件会被覆盖。

## 目录大导航

不想手写 `navigation` 时，在文档目录的 `docs.json` 里列出要做成大导航（页面顶部标签页）的文件夹：

```json
"sundocs": {
  "tabs": [
    { "path": ".", "name": "Handbook" },
    "reference"
  ]
}
```

每一项可以写成文件夹路径字符串，或 `{ "path": 路径, "name": 显示别名 }`。`path` 为 `"."` 表示文档目录根，标签页默认取该文件夹的名称（例如 `docs`），`name` 只改导航上的显示名。发布后的网址和飞书父节点都用文档目录文件夹的原名做前缀（文件夹叫 `docs` 时，页面在 `/docs/...`，飞书根节点下先有一个标题为 `docs` 的节点）。

不想收录某些目录时，在同一个 `sundocs` 里加上 `exclude`。路径相对文档目录，写成 `"superpowers"` 或 `"superpowers/plans"` 都会连同子目录一起排除：不复制到站点、不进导航和检索、问答和 MCP 也读不到，直接访问网址同样没有这批页面。文档目录里的原文件还在。

```json
"sundocs": {
  "tabs": [{ "path": ".", "name": "Handbook" }],
  "exclude": ["superpowers"]
}
```

SunDocs 每次发布都会按目录结构生成 `navigation` 并**覆盖**手写的那份，发布出去的 `docs.json` 里不含 `sundocs` 字段；不写这个字段就原样发布。

- 顺序就是 `tabs` 里的顺序；左侧导航是同一棵树：标签页文件夹里的每个子文件夹是一个分组，**第一层和更深层的分组都能折叠**，默认只展开包含当前页面的分组（第一层分组的折叠由 SunDocs 的脚本实现，Mintlify 自身不支持）。
- 直接放在标签页文件夹里的页面（例如文档目录根下的 `index.mdx`）直接列在左侧最上面，不会再套一个和标签页同名的分组。
- 文件夹里没有页面、只有子文件夹时会折叠：直接显示 `notes/plans`、`notes/specs` 这样的路径，每一层都适用。
- 标签页下有两个及以上子文件夹时，鼠标移到该标签页上会弹出目录预览（带页面数量），点其中一项跳到该目录的第一篇文档，左侧导航不变；预览数据来自 `GET /sun/nav`。
- 左侧按目录名、文件名顺序排列，`index` 页面始终排第一；不识别数字前缀，想控制顺序可自行在名称里加前缀，前缀会原样显示在名称里。
- 页面在导航里显示 frontmatter 的 `title`；没有 `title` 的页面直接用文件名（去掉 `.md` / `.mdx`），不会像 Mintlify 默认那样把连字符改成空格。名称过长时左侧导航单行显示并以省略号截断，鼠标悬浮显示完整名称。正文第一行标题如果和文件名相同，发布到页面时会去掉这一行，避免和页头标题重复；文档目录里的原文件不变。
- 只收 `.md` / `.mdx`，跳过 `snippets/`、`node_modules/` 和 `.mintignore` 里的条目；不在任何标签页下的页面不进导航，但仍可通过网址访问。
- 更新时如果新增、删除或重命名了页面，SunDocs 会在发布后自动重启 mint（约几秒，期间页面短暂不可用）：mint 在 Windows 上对这类变化的热更新会写出带反斜杠的路径，导致左侧导航丢失选中态、分组反复展开折叠；只改正文不会重启。
- 文件夹不存在、没有页面或配置写错时，会在 `data/logs/sundocs.log` 里留警告，并保留原来的 `navigation`，发布不受影响。

## 站点品牌

站点名称固定为 **SunDocs**（页面左上角和浏览器标签页标题），标签页图标使用 Mintlify 的 logo。文档目录 `docs.json` 里的 `name`、`logo`、`favicon` 在发布时会被忽略，因为站点属于 SunDocs，而不是被接入的某个文档目录。`sun-style.css`、`sun-favicon.svg` 和 `sun-loader.js` 一样是保留文件名，每次发布都会写入发布目录。

## 运行

装好后 `sundocs` 就是一条普通命令。在项目目录（含 `sundocs.env`）里可以直接运行，命令会向上查找该文件；在别的目录先执行一次 `sundocs use <项目目录>`，之后同样可以直接运行，也可以用 `--project-dir <项目目录>` 临时指定。

```powershell
sundocs check     # 检查环境与配置
sundocs start     # 前台运行，Ctrl+C 停止
sundocs stop      # 从另一个终端停止
sundocs restart   # 停掉当前实例并在后台重新启动，命令本身会返回
sundocs sync      # 立刻同步一次并列出改动（服务没在运行会先自动拉起）
sundocs status    # 运行状态、站点地址、索引篇数/片段数和最近一次同步结果
sundocs use D:\code\sundocs   # 记住项目目录，之后在任意目录都能直接运行
sundocs --version
```

没装成命令、只想用仓库里的虚拟环境时，把上面的 `sundocs` 换成 `.\.venv\Scripts\sundocs` 即可。

健康状态：`http://127.0.0.1:19731/sun/health`

### 后台运行与自动恢复

```powershell
sundocs start --background   # 后台模式：忽略 Ctrl+C / Ctrl+Break，输出写到 data\logs\console.out / console.err
sundocs ensure               # 没在运行（或卡死）就拉起来，并记录上一次是怎么结束的（手动排查用）
sundocs install-task         # 创建计划任务 SunDocsWatchdog：每 5 分钟和登录时检查，没在运行就另起进程；服务不属于任务作业，任务结束不会把它一起杀掉
sundocs uninstall-task       # 删除计划任务
```

计划任务里的命令固定带 `--project-dir`，不依赖 PATH 和 `sundocs use` 的记录。

`data\logs\lifecycle.log` 是退出原因的时间线，每次启动、退出、收到的控制台事件都会记一行：

- `收到控制台事件 CTRL_C_EVENT：已忽略（后台运行）`：有人往它所在的控制台发了 Ctrl+C，后台模式下不再因此退出。
- `退出（PID …）：…`：自己退出时写下的原因（正常停止、异常、收到关闭事件）。
- `检查发现 sundocs 没有在运行。上一次运行最后一次心跳在 …，之后没有任何退出记录`：进程是被外部强制结束的（任务管理器、taskkill，或所属的父进程/作业被关闭时连带结束），它自己来不及写日志；心跳每 30 秒更新一次（`heartbeat.json`），据此可以估出结束的时间点。心跳里记录了当时正在运行的进程名，下次启动发现上一次是被强制结束时会把这份快照写进时间线，方便对照是哪个程序动的手。

后台进程不会出现任何窗口：计划任务里的 `ensure` 用 WMI 另起 `sundocs-service.exe`（`pythonw.exe` 改名的副本，避免被当成脚本宿主误杀），Caddy、mint 也以无窗口方式拉起。这样服务不在计划任务的作业里，任务实例结束、离开空闲，都不会把服务硬结束。前台运行（自己在终端里 `sundocs start`）保持原样，按 Ctrl+C 即可停止。

## 页面组件

SunDocs 在每个文档页面上注入以下组件（不访问任何外网地址）：

- **AI 侧栏**：点顶栏搜索框旁的 "Ask Assistant" 按钮或按 Ctrl+I（⌘I）打开（按钮上显示成 "Ctrl I"，与搜索框的 "Ctrl K" 一致），找不到搜索框时改为右下角悬浮按钮。提问时自动带上当前页面（输入框上方的 "Current page" 标签，点 × 可去掉）；在正文中选中文字会出现 "Ask AI" 浮钮，点击后把选中内容作为引用放进输入框。回答中的 `[编号]` 显示成文字右上角的小角标（悬浮显示来源标题，点击直接跳到来源所在的小节），对应下方 "Sources" 列表里的同号条目，点来源会在站内跳转到对应页面并滚动到来源所在的小节（地址栏带上锚点），不刷新页面、AI 侧栏保持打开。回答末尾有一行小字，显示本次使用的模型、消耗的 token（输入 / 输出）和耗时（含检索和工具调用，数据来自模型接口返回的 usage，随对话一起保存）。侧栏宽度可拖动调整；点标题栏的时钟图标或 + 都会回到新对话页：上面按时间列出**历史对话**（保存在浏览器本地，最多 50 条，可切换、删除、清空），下面是输入框。点来源跳转后，对应的块会高亮几秒。输入框左下角的 **+** 可以搜索并引用更多文档（不限于当前页，最多 5 篇，只对下一条消息有效）：被引用的文档排在检索资料最前面，每篇最多取 12 个片段，候选列表来自 `GET /sun/docs?q=…`；回答下方的 Sources 超过 6 条时默认折叠。新对话页输入框上方有 **Suggestions**：切换文档后清掉旧的，由大模型按当前文档内容生成 3 个问题（`GET /sun/suggest?path=…`，按文档版本缓存），生成成功后才显示，点一条自动发送；有历史对话时不显示顶部的 AI 免责声明。
- **搜索**：点顶栏搜索框或按 Ctrl+K（⌘K）打开，结果来自 SunDocs 的本地索引，选 "Ask AI: …" 会把搜索词转到 AI 侧栏提问。
- **分享短链**：页面标题右侧（"Copy page" 左边）的「分享」按钮。点一下把当前页地址（含中文路径和锚点）登记成 7 位短码，复制形如 `http://<站点>/s/T7fnYa6` 的地址；别人打开短码会 302 跳回真实地址。同一个地址重复分享复用同一个短码。短码存在 `data/links.sqlite`。
- **复制兜底**：见下节。

独立问答页 `http://<本机IP>/sun/chat` 仍然可用。

### AI 助手的权限边界

AI 助手（页面侧栏、独立问答页）和 MCP 端点用的是同一个只读视图（`sundocs/knowledge.py`），只有三种能力：**检索、列出、读取**。

- **列出 / 读取**：可以列出并读取最近一次发布出去的文档目录里的任意文本文件，长文件分页读取；图片等二进制文件只能列出，读不了内容。大模型通过 `list_files` / `read_file` 两个工具调用，读过的文档会自动加进回答下方的 Sources 并可用 `[编号]` 引用。
- **读不到目录以外的东西**：只在这次发布的文件清单里按相对路径查找。绝对路径、盘符、UNC、`..`、`.git`、指向目录外的符号链接都读不到，统一返回同一个错误，不透露目录外的任何信息。未到更新时间的本地修改也不会出现，要等每天本地时间 0 点的检查，或本机执行 `sundocs sync`。
- **不能修改**：没有写入、删除、新建、执行命令之类的工具；模型即使请求了其他工具名，也只会得到“不支持”的错误。MCP 端点同样只暴露 `search`、`list_files`、`read`。


## 复制控件

浏览器只在 HTTPS 或 localhost 下提供剪贴板接口。通过 `http://<局域网IP>` 访问时，SunDocs 注入的脚本会补上一个基于 `document.execCommand("copy")` 的兜底实现，"复制本页"和"复制 MCP"照常可用。

页面菜单里还有一项 **Copy MCP install prompt**。它复制一段英文说明，用户把它发给自己的 Cursor、Claude Code 或 Codex，对方会把当前站点的 `/mcp`（只读的 `search`、`list_files`、`read`）写进对应用户级配置。装好后要新开一个会话才能用。

## 飞书

1. 在飞书开发者后台创建企业自建应用，开通 `wiki:wiki`、`docx:document` 权限并发布版本。
2. 在目标知识空间的"设置 → 成员"中，把包含该应用机器人的群添加为成员，并给可编辑权限。
3. 打开目标根节点页面，从 URL `.../wiki/<token>` 中复制 token，填到 `FEISHU_ROOT_NODE_TOKEN`。
4. 设置 `FEISHU_ENABLED=true`，运行 `sundocs check`，看到"飞书自检通过"后重启 `sundocs start`。

同步时会在根节点下确保有一个标题为文档目录文件夹名的节点，文档树挂在它下面。被删除的页面仍移动到根节点下的"SunDocs 已删除"节点中，需要时可以手工清理。

## 修改前端

页面组件的源码在 `web\`（React + assistant-ui + DocSearch），构建产物 `sundocs\static\widget\` 已随仓库提交，只运行 SunDocs 时不需要 Node。修改源码后：

```powershell
$env:PATH = "$PWD\bin\node22;$env:PATH"
cd web
npm install      # 首次
npm test         # Vitest 单元测试
npm run build    # 输出到 ..\sundocs\static\widget\
```

产物通过 `/sun/static/` 提供，响应头为 `Cache-Control: no-cache`，构建后刷新页面即可生效，不必重启 SunDocs。

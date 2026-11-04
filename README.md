# SunDocs

本机文档目录 → 局域网文档站 + 问答 + 只读 MCP + 可选飞书。目录不必是 git 仓库。

![架构](diagrams/sundocs-architecture.png)

## 安装

1. Git + Python 3.11：`winget install --id Python.Python.3.11 -e --scope user`
2. [Caddy](https://caddyserver.com/api/download?os=windows&arch=amd64) → `bin\caddy.exe`
3. Node **22** 便携版 → `bin\node22`（勿用 Node 26）
4. Mintlify + sundocs：
   ```powershell
   $env:PATH = "$PWD\bin\node22;$env:PATH"
   npm i -g mint --prefix bin\mint --allow-scripts=keytar,sharp,esbuild,@scarf/scarf
   py -3.11 -m venv .venv
   .\.venv\Scripts\python -m pip install -e .
   [Environment]::SetEnvironmentVariable("PATH", "$env:PATH;$PWD\.venv\Scripts", "User")
   sundocs use D:\code\sundocs
   ```
5. `sundocs.env.example` → `sundocs.env`；管理员放行 **80**（不要放行 19731/19732）：
   ```powershell
   New-NetFirewallRule -DisplayName "SunDocs" -Direction Inbound -Protocol TCP -LocalPort 80 -Action Allow
   ```

## 使用

```powershell
sundocs check / start / start --background / stop / restart / status / sync
sundocs ensure                 # 没在跑就拉起
sundocs install-task           # 登录 + 每 5 分钟保活
sundocs uninstall-task
```

| 配置 | 说明 |
|------|------|
| `SUNDOCS_REPO_PATH` | 文档目录（读文件，不依赖 git） |
| 同步 | 启动时一次，默认每天 0 点；立刻更新用 `sync` |
| `docs.json` | `contextual.options`: `copy`/`view`/`mcp`；`sundocs.tabs`/`exclude` 管大导航 |

健康检查 `http://127.0.0.1:19731/sun/health` · 退出日志 `data\logs\lifecycle.log`

页面：Ask Assistant（Ctrl+I）、搜索（Ctrl+K）、分享短链、`/mcp` 只读、`/sun/chat`。

飞书：开 `wiki:wiki`/`docx:document`，根节点 token → `FEISHU_ROOT_NODE_TOKEN`，`FEISHU_ENABLED=true`，`sundocs check` 后重启。

## 改前端

```powershell
$env:PATH = "$PWD\bin\node22;$env:PATH"
cd web; npm install; npm test; npm run build   # → sundocs\static\widget\
```

产物已提交；只跑服务不必装 Node。`/sun/static/` 无缓存，刷新即可。

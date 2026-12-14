<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="80" height="80" />
  <h1>CurioTree · 好奇树</h1>
  <p>本地分支式 AI 学习应用 — 划选回答开分支追问，随时回到原文。</p>
  <p>
    <a href="#1-环境配置">环境配置</a> ·
    <a href="#2-启动服务">启动服务</a>
  </p>
</div>

---

## 1. 环境配置

首次使用或依赖更新后，在项目根目录执行：

### Windows（PowerShell）

```powershell
.\setup.ps1
codex login
```

<details>
<summary>未全局安装 <code>codex</code> 时使用内置程序登录</summary>

```powershell
.\.local\windows\node\node.exe .\app\backend\node_modules\@openai\codex\bin\codex.js login
```

</details>

### Linux / WSL2（Bash）

```bash
./setup.sh
codex login
```

> 若找不到 `codex` 命令，见[项目内 Codex 登录方法](app/backend/README.md#接入-codex)。

---

## 2. 启动服务

确保 `5173` 与 `8000` 端口空闲，在项目根目录执行：

### Windows（PowerShell）

```powershell
.\dev.ps1                 # 使用 Codex
.\dev.ps1 -Provider fake  # 模拟服务
```

### Linux / WSL2（Bash）

```bash
CURIOTREE_PROVIDER=codex ./dev.sh  # 使用 Codex
./dev.sh                           # 模拟服务
```

访问 [http://127.0.0.1:5173](http://127.0.0.1:5173)，按 `Ctrl+C` 停止服务。

开发脚本自动监听 `app/backend/src/` 下的 Python 文件。保存修改后，后端自动重启，Vite 保持运行。重载会短暂断开连接，并可能中断正在生成的回答。修改启动参数、环境变量或依赖后，请手动重启开发脚本。

> [!NOTE]
> Windows 平台脚本暂未经实际环境测试；同时在 Windows 与 WSL2 中使用时，请各自保留独立工作副本。

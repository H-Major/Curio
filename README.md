# CurioTree（好奇树）

CurioTree 是一款本地运行的 AI 学习应用。你可以在回答中划选感兴趣的内容，创建子分支继续追问，并随时回到原文。

## 快速开始

在项目根目录执行对应平台的命令。首次使用或依赖更新后先配置环境，日常使用直接启动即可。

| 平台 | 一键配置环境 | 使用 Codex 启动前后端 |
| --- | --- | --- |
| Windows 原生 PowerShell | `.\setup.ps1` | `.\dev.ps1` |
| Linux / WSL2 Bash | `./setup.sh` | `CURIOTREE_PROVIDER=codex ./dev.sh` |

启动后打开 [http://127.0.0.1:5173](http://127.0.0.1:5173)。请保持 5173 和 8000 端口空闲，按 `Ctrl+C` 停止前后端。

### Windows 原生 PowerShell

脚本面向 Windows x64 / ARM64、Windows PowerShell 5.1 或 PowerShell 7，尚未进行 Windows 兼容性验证。建议与 WSL2 分开使用不同工作副本，避免共用跨平台不兼容的虚拟环境和 Node.js 依赖。

```powershell
.\setup.ps1
```

脚本将 uv、Node.js 和 pnpm 安装到项目的 `.local\windows\`，同步 Python 3.12、前端依赖和 Codex ACP。首次使用且尚未登录 Codex 时，执行 `codex login`。如果系统没有全局 Codex 命令，可直接使用项目内的程序登录：

```powershell
.\.local\windows\node\node.exe .\app\backend\node_modules\@openai\codex\bin\codex.js login
```

登录后启动：

```powershell
.\dev.ps1
```

默认使用真实 Codex。若只需模拟服务，执行 `.\dev.ps1 -Provider fake`。

### Linux / WSL2

```bash
./setup.sh
```

启动前请确保已登录 Codex CLI。若尚未登录，可运行 `codex login`。如果系统找不到该命令，请参阅[项目内 Codex 登录方法](app/backend/README.md#接入-codex)。

```bash
CURIOTREE_PROVIDER=codex ./dev.sh
```

若只需模拟服务，执行 `./dev.sh`。

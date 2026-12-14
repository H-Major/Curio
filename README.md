# CurioTree（好奇树）

CurioTree 是一款本地运行的 AI 学习应用。你可以在回答中划选感兴趣的内容，创建子分支继续追问，并随时回到原文。

## 1. 环境配置

首次使用或依赖更新后，在项目根目录执行对应平台的配置脚本。

**Windows（PowerShell）**

```powershell
.\setup.ps1
```

首次使用请登录 Codex：`codex login`。若系统未安装全局 `codex` 命令，可使用项目内置程序登录：

```powershell
.\.local\windows\node\node.exe .\app\backend\node_modules\@openai\codex\bin\codex.js login
```

**Linux / WSL2（Bash）**

```bash
./setup.sh
```

首次使用请登录 Codex：`codex login`。若系统找不到该命令，请参阅[项目内 Codex 登录方法](app/backend/README.md#接入-codex)。

## 2. 启动服务

请保持 `5173` 和 `8000` 端口空闲，在项目根目录执行：

**Windows（PowerShell）**

```powershell
# 使用 Codex 启动
.\dev.ps1

# 仅使用模拟服务
.\dev.ps1 -Provider fake
```

**Linux / WSL2（Bash）**

```bash
# 使用 Codex 启动
CURIOTREE_PROVIDER=codex ./dev.sh

# 仅使用模拟服务
./dev.sh
```

启动后访问 [http://127.0.0.1:5173](http://127.0.0.1:5173)，按 `Ctrl+C` 停止前后端服务。

---

> **说明**：Windows 平台相关脚本与流程暂未经实际环境测试；如需同时在 Windows 与 WSL2 中使用，建议分开存放各自独立的工作副本。

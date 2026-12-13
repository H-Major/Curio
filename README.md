# CurioTree（好奇树）

CurioTree 是一款本地运行的 AI 学习应用。你可以在回答中划选感兴趣的内容，创建子分支继续追问，并随时回到原文。

## 快速开始

以下命令适用于 Linux 或 WSL2，请在项目根目录执行。

### 1. 一键配置环境

首次使用或依赖更新后运行：

```bash
./setup.sh
```

脚本会准备开发工具、安装前后端依赖和 Codex ACP 适配器，并检查运行环境。

### 2. 使用 Codex 一键启动前后端

启动前请确保已登录 Codex CLI。若尚未登录，可运行 `codex login`。如果系统找不到该命令，请参阅[项目内 Codex 登录方法](app/backend/README.md#接入-codex)。

```bash
CURIOTREE_PROVIDER=codex ./dev.sh
```

启动后打开 [http://127.0.0.1:5173](http://127.0.0.1:5173)。按 `Ctrl+C` 可同时停止前后端。

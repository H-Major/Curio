<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="80" height="80" />
  <h1>CurioTree · 好奇树</h1>
  <p>本地分支式 AI 学习应用 — 划选回答开分支追问，随时回到原文。</p>
  <p>
    <a href="#1-环境配置">环境配置</a> ·
    <a href="#2-启动服务与打开应用">启动服务与打开应用</a>
  </p>
</div>

---

## 1. 环境配置

所有环境配置与启动脚本按操作系统存放在 `scripts/linux/`、`scripts/macos/`、`scripts/windows/`。首次使用或依赖更新后，在项目根目录执行对应脚本（中国大陆网络可使用 `-cn` 镜像加速版）：

### Windows（PowerShell）

```powershell
.\scripts\windows\setup.ps1
# 或使用中国大陆镜像源加速下载：
.\scripts\windows\setup-cn.ps1
```

<details>
<summary>可选：首次启动前在 Windows 登录本机 CLI</summary>

```powershell
.\.local\windows\node\node.exe .\app\backend\node_modules\@openai\codex\bin\codex.js login
```

</details>

### macOS（Apple Silicon / Intel）

```bash
./scripts/macos/setup.sh
# 或使用中国大陆镜像源加速下载：
./scripts/macos/setup-cn.sh
```

### Linux / WSL2（Bash）

```bash
./scripts/linux/setup.sh
# 或使用中国大陆镜像源加速下载：
./scripts/linux/setup-cn.sh
```

首次启动时，CurioTree 会尝试复制本机 Codex CLI 已有的文件凭据。认证成功即可使用。若需登录，在电脑上打开 Local 地址，点击「登录 Codex」。按浏览器提示完成授权，页面会自动检测连接。若浏览器没有自动打开，可点击「手动打开登录页」。首次提问前在侧栏确认模型和思考强度。

在启动服务的电脑上打开「设置 → Codex 连接 → 退出登录」。确认后仅退出 CurioTree，按钮随即切换为「登录」。重启后仍保持退出，本机 CLI 可继续使用自己的登录凭据。

---

## 2. 启动服务与打开应用

### 方式一：双击一键打开 Web App（推荐）

完成环境配置后，可直接双击（或运行）对应脚本；若服务尚未启动会先在后台静默启动，随后自动打开浏览器：

- **Windows**：双击 `scripts\windows\open-curiotree.vbs`（无黑色终端弹窗）
- **macOS**：在 Finder 中双击 `scripts/macos/open-curiotree.command`
- **Linux / WSL2**：运行或双击 `./scripts/linux/open-curiotree.sh`

### 方式二：命令行启动与停止服务

确保 `5173` 与 `8000` 端口空闲，在项目根目录执行：

| 平台 | 前台启动 | 后台静默启动（无终端窗口） | 停止后台服务 |
| --- | --- | --- | --- |
| Windows | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Silent` | `.\scripts\windows\stop.ps1` |
| macOS | `./scripts/macos/dev.sh` | `./scripts/macos/dev.sh --silent` | `./scripts/macos/stop.sh` |
| Linux / WSL2 | `./scripts/linux/dev.sh` | `./scripts/linux/dev.sh --silent` | `./scripts/linux/stop.sh` |

前台启动时终端先显示 `Local:   http://127.0.0.1:5173/`，下一行起用 `Network:` 列出检测到的局域网 IPv4 地址。在同一局域网的手机或电脑上打开对应的 Network 地址。按 `Ctrl+C` 停止服务。

局域网访问沿用单用户模式，同一网络上能访问 5173 的设备共享学习记录和设置，请在可信网络中使用。Windows 上如防火墙拦截，可允许 Node.js 通过专用网络。WSL2 默认 NAT 下打印的是虚拟机地址，局域网访问请使用 Windows 原生启动器。

开发脚本自动监听 `app/backend/src/` 下的 Python 文件。保存修改后，后端自动重启，Vite 保持运行。重载会短暂断开连接，并可能中断正在生成的回答。修改启动参数、环境变量或依赖后，请手动重启开发脚本。

> [!NOTE]
> macOS 平台脚本暂未经实机环境完整验证；同时在 Windows 与 WSL2 中使用时，请各自保留独立工作副本。

---

## 许可证

本项目采用 [PolyForm Noncommercial License 1.0.0](LICENSE) 进行**源码可用（source-available）**授权，禁止商业使用；商业用途需另行取得授权。详见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。

Copyright 2026 H-Major

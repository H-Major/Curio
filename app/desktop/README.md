# Curio 桌面客户端

Windows 原生 x64 各版本统一使用 WebView2。macOS ARM64 在 macOS 14 及以上使用 WKWebView。独立窗口与浏览器连接同一台电脑的 Curio 服务。Linux、WSL2 和更早的 macOS 继续使用浏览器。

**Windows x64 和 macOS ARM64 安装版默认开启桌面窗口。** Windows 开窗失败时自动打开浏览器，macOS 安装版把开窗失败写入启动日志。macOS 源码版仍默认打开浏览器，可用 `./scripts/macos/dev.sh --open desktop` 显式开窗。参见[默认打开范围](../backend/src/desktop_launcher.py)。

安装包的 Windows 和 macOS 桌面入口复用随包 Python，GUI 依赖位于独立的 `desktop-site`。窗口继续通过私有标准流连接同机服务。与安装包有关的路径及平台实机验收见[三端打包方案](../../docs/系统设计/专题设计/三端打包发布方案.md#35-m1-验收记录)。

桌面窗口从 [assets/fonts](assets/fonts/) 离线加载 Geist、Noto Sans SC 和 JetBrains Mono，无需安装系统字体。缺失时沿用系统字体。更新时从[许可索引](../../THIRD_PARTY_NOTICES.md#字体与高亮资源)所列目录取得可变 TTF 和 OFL.txt，用临时环境中的 `fontTools.ttLib.woff2 compress` 转换，核对字重轴并同步 `license/assets/`。仅提交 WOFF2 和许可。

## 从仓库根目录开始

| 操作 | Windows PowerShell | macOS |
| --- | --- | --- |
| 准备环境 | `.\scripts\windows\setup.ps1` | `./scripts/macos/setup.sh` |
| 首次前台开窗 | `.\scripts\windows\dev.ps1 -Open desktop` | `./scripts/macos/dev.sh --open desktop` |
| 后台运行服务并开窗 | `.\scripts\windows\dev.ps1 -Silent -Open desktop` | `./scripts/macos/dev.sh --silent --open desktop` |
| 开发联调 | `.\scripts\windows\dev.ps1 -Mode development -Open desktop` | `./scripts/macos/dev.sh --mode development --open desktop` |
| 停止生产服务 | `.\scripts\windows\stop.ps1` | `./scripts/macos/stop.sh` |
| 停止开发服务 | `.\scripts\windows\stop.ps1 -Mode development` | `./scripts/macos/stop.sh --mode development` |

- 默认使用 HTTP 和 WS，仅连接本机，无需证书。生产窗口使用 `http://localhost:8000/app`，开发窗口使用 `http://curio-dev.localhost:8100/app`，端口以启动器输出为准。
- 需要 HTTPS 时，在启动前用 PowerShell 设置 `$env:CURIO_HTTPS = "on"`，macOS 使用 `export CURIO_HTTPS=on`。本机证书沿用[既有配置](../backend/README.md#自动管理本机证书)，局域网和公网仍需另行配置。切回本机 HTTP 时设为 `off`。切换前先停服，使用同一个实例即可保留账号、对话、文件与配置。两种协议的会话互不通用。
- 已安装旧版本时重跑对应配置脚本。大陆镜像可用 `setup-cn`。桌面依赖由单独的 `uv.lock` 和 `.venv` 管理。Windows 在开始菜单与桌面创建当前用户的快捷方式。Mac 在个人应用程序目录与桌面创建指向本地应用的符号链接，旧系统指向浏览器启动脚本。移动完整安装目录后重跑配置更新入口。
- 本机 HTTP 直接使用，可在「设置 → 本地访问密码」提前设密。共享电脑请启用 HTTPS，在本机设密后登录。生产和开发使用相同密码和业务数据，切换前先停当前模式。HTTPS 各站点和普通浏览器分别登录，窗口按「保持登录」选择恢复。
- 打开参数支持 `auto`、`desktop`、`browser` 和 `none`。`CURIO_NO_OPEN=1` 禁止自动打开。重复指定 `desktop` 会唤起同一窗口。窗口顶部融入工作区，macOS 左上角保留系统按钮。Windows 顶边和右上角沿用侧栏底色，最小化、最大化或还原、关闭按钮随主题切换。macOS 顶行与侧栏同色，红灯与下方 Curio 字标左对齐。两端多机标签均在对话面板上方与窗口按钮同行，随侧栏宽度移动。可在顶部空白处拖动或双击。不支持时保留系统标题栏，不添加 Curio 自定义菜单。设置侧栏底部的「在浏览器中打开」优先定位到当前项目或分支，浏览器历史可能记录其标识。
- Windows 安装版窗口就绪后，点 × 或按 Alt+F4 会隐藏到托盘。桌面进程继续占用内存，单击托盘图标、选择「打开 Curio」或再次双击快捷方式可回到原页面。要完全退出，请在托盘右键菜单选择「停止本机服务（退出 Curio）」。隐藏不会登出账号，离开共享电脑前请锁屏。源码版和 macOS 仍关闭窗口并退出桌面进程。
- 关窗后已受理的问答和已授权的远程访问继续。前台终端必须保持运行，Ctrl+C 会停服。需要退出终端时从一开始就用后台方式。仅本机未保存的输入、上传或录音仍有丢失风险。
- Windows 缺少 [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) 时请自行从微软安装。桌面启动失败会尝试系统浏览器。若浏览器也报告证书错误，按[本机证书说明](../backend/README.md#自动管理本机证书)检查，不能跳过证书校验。
- 窗口配置保存在 Windows 的 `%LOCALAPPDATA%\Curio\Desktop` 或 Mac 的 `~/Library/Application Support/Curio/Desktop` 下。Mac 网页数据由系统按实例及站点的独立标识管理。不要将这些数据随项目或备份迁移。

[实现与平台限制](../../docs/系统设计/专题设计/PyWebView桌面客户端.md) · [双端验证记录](../../docs/技术验证/PyWebView桌面客户端验证方案.md#记录和放行)

# PyWebView 桌面客户端

AC-49 · 2026-12-27 · **V1.0** · [产品行为](../../产品设计/PyWebView桌面客户端PRD.md) · [五项决定](../../docs-for-agents/开发计划.md#pywebview-桌面客户端) · [验收矩阵](../../技术验证/PyWebView桌面客户端验证方案.md#验收矩阵)

## 离线字体

[桌面入口](../../../app/desktop/start.py)从源码或安装根目录定位 `app/desktop/assets/fonts/`。启动回执发出后，[字体加载器](../../../app/desktop/src/curio_desktop/fonts.py)分块传入 WOFF2，在当前文档注册 data URL 字体。整页刷新后重新注册，旧批次不写入新文档。沿用现有 CSP，不开放文件 URL、端口或后端路由。

[共用样式](../../../app/frontend/src/style.css)仅在桌面标记下切换字体栈。JetBrains Mono 加载完成后，终端根据 `data-curio-mono` 或 `curio-mono-ready` 更新 xterm 的字体和单元格尺寸。网页、远程入口和中转站无需持有桌面字体。

## 服务与客户端

按[部署架构](../../产品设计/个人AI工作台PRD.md#用户目标)核对 Windows x64 和 macOS ARM64。Windows 各版本共用一个桌面放行条件，窗口依赖 WebView2，原生问答另外验收。

```text
启动器 ── 启动或复用 ── Curio 服务（生产进程或开发监护进程）
   └──── 请求打开 ──── 独立桌面进程（PyWebView 主线程）

桌面窗口 ─────┐
本机浏览器 ───┴── HTTP / WS 或 HTTPS / WSS ─ 本机监听 ─┐
远程浏览器 ────── HTTPS / WSS → 受控隧道 → 专用监听 ─┴─ 同一 FastAPI 与 Vue
```

仅支持本机 Windows、macOS 图形会话。浏览器、窗口都使用原有账号协议，服务独占数据库和任务。单实例约束针对 Curio 主窗口，系统渲染器可有自己的辅助进程。桌面不启动第二份 FastAPI、内置网页服务器或新 TCP 监听，不直接读写工作区、凭据或任务。

| 归属 | 设计职责 |
| --- | --- |
| [后端启动器](../../../app/backend/src/main.py)与[客户端分派](../../../app/backend/src/desktop_launcher.py) | 判定打开策略、取已核实的实际站点、唤起或创建窗口、处理首次失败。服务路径不导入 GUI 模块 |
| [桌面包](../../../app/desktop/README.md) | 以独立 `pyproject.toml`、`uv.lock` 和项目内环境承载窗口。入口主线程运行 GUI，集中管理单窗口、平台数据存储、导航、权限和本机控制通道 |
| [Vue 入口](../../../app/frontend/src/main.ts)与[工作区](../../../app/frontend/src/App.vue) | 复用认证、路由、操作与响应式布局。就绪状态、关闭保护和授权外链分别由入口、工作区和原有登录组件处理 |
| Windows、macOS 的 setup 与启动脚本 | 复用现有启动命令和工具链。普通源与大陆镜像均按锁定依赖准备桌面组件，失败单独报告。Linux、WSL2 不安装、不探测桌面依赖 |

独立目录避免修改窗口代码触发[后端源码重载](../../../app/backend/src/development_supervisor.py)。Windows 修改窗口代码后重新开窗，macOS 需重跑配置以重建 [Curio.app](../../../app/desktop/Curio.spec)。程序和图标生成在忽略的 `.local` 目录，版本跟随前端。[配置入口](../../../app/desktop/install.py)复用已有 Python 与 uv，锁文件与[第三方声明](../../../THIRD_PARTY_NOTICES.md#桌面客户端及打包工具)单独维护。

## 启动契约

Windows 与 macOS 使用以下启动参数。`--mode` 仍只控制生产和开发，独立 Mock 保持不变。`--silent` 或 `-Silent` 只将服务置于后台。停止命令、后台服务子进程及 `CURIO_NO_OPEN=1` 始终不打开任何客户端。无交互桌面时仅运行服务。其他请求按下表执行。

| `--open` 或 Windows `-Open` | 行为 |
| --- | --- |
| `auto`（省略） | Windows x64 默认优先桌面，启动失败自动打开浏览器。macOS 安装版默认开启桌面，开窗失败写入启动日志。macOS 源码版、Linux 与 WSL2 默认打开浏览器 |
| `desktop` | 在目标平台显式尝试桌面，满足引擎与隔离要求，启用 HTTPS 时需验证证书。失败时按各平台入口的规则处理 |
| `browser` | 直接调用现有系统浏览器路径，不创建或关闭桌面窗口 |
| `none` | 不创建客户端，不唤起已有窗口 |

Windows 由 [dev.ps1](../../../scripts/windows/dev.ps1) 解析并转交，macOS 沿用 [dev.sh](../../../scripts/macos/dev.sh) 透传。非法或重复的模式与打开参数在触及实例前拒绝。双击复用 [Windows 入口](../../../scripts/windows/open-curio.ps1) 和 [macOS 入口](../../../scripts/macos/open-curio.command) 的后台服务语义。命令示例为 `.\scripts\windows\dev.ps1 -Mode development -Open browser` 和 `./scripts/macos/dev.sh --open desktop`。

安装包使用[随包桌面入口](三端打包发布方案.md#32-逐文件改造矩阵)。Windows 和 macOS 通过带 `-I -B` 的内置 Python 运行桌面入口，独立加载同一安装目录中的 `desktop-site`。源码版继续由上表的配置脚本准备桌面依赖。

macOS 安装版的 Finder 入口交接给后台启动壳后退出。独立的窗口应用注册为 Curio，在 Dock 显示应用包的 `Curio.icns`。它使用内置 Python 的同一份标准库和隔离的桌面依赖。关窗后双击应用或点击保留在 Dock 的窗口图标，均由外层启动壳重新连接原实例。窗口应用保留原标识、路径和入口名，同位置重装或更新后从当前包定位启动壳，不记录旧版本的绝对路径。

1. **先确认服务。** 保留[启动互斥](三种运行模式.md#启动互斥)。前台由 `Session.publish` 首次就绪触发，后台由启动父进程触发，重复打开先核实活动服务。只使用模式、协议、服务启动标识、实际端口一致且对应协议探活成功的实例。已确认的同模式同协议启动中可合并打开意图，原服务锁仍拒绝二次启动。遇到停止、配置冲突或身份不明，遵守原拒绝规则。
2. **分开处理异常。** `background()` 先完成启动事务，再调用 `open_client()`，使窗口故障离开 `process.terminate()` 的回滚范围。前台 `on_ready` 不等待 GUI、浏览器或 IPC，后台父进程可在退出前短暂等候窗口回执。打开失败不得向[服务循环](../../../app/backend/src/listeners.py)抛错、终止服务或阻止停止和续签。
3. **只传必要信息。** 由 [local_hostname 与 local_origin](../../../app/backend/src/listeners.py) 组合站点，窗口固定打开 `/app`。生产默认 `http://localhost:8000/app`，开发默认 `http://curio-dev.localhost:8100/app`。`CURIO_HTTPS=on` 时相应使用 `https://`。浏览器根路径在 HTTP 下直达工作台，HTTPS 保留介绍页。两端共用[本机免登录与本地访问密码](个人AI工作台.md#身份和客户端)。禁止使用隧道端口、Vite 内部端口、任意传入网址或 `file://`。不向 GUI 继承服务密钥、供应商令牌、TLS 私钥配置或调试开关。
4. **交付窗口。** 已有窗口确认服务启动标识一致后，从最小化状态恢复并请求系统激活，保留原页面。窗口显示后向页面发送 `curio-activate` 事件，由有权限的本机工作区触发[客户端更新检查](客户端自动更新.md#发现正式版)。系统限制抢焦点时保留原窗口，不重复创建。新进程独立于终端和服务进程组，GUI 退出只清理自己的控制信息。

## 单窗口和故障恢复

复用服务的 `.launcher/runtime.json` 与服务锁，不复制启动状态。在实例私有 `.launcher/desktop/lock` 上另取[窗口锁](../../../app/desktop/src/curio_desktop/control.py)。锁由主窗口进程持有，当前启动标识区分唤起端点。未取到窗口锁的请求仅唤起或取消，不参与回退。

Windows 安装版在原生关闭回调中检查桌面就绪状态、安装包环境、同实例的启动器锁和服务运行状态。满足条件时取消销毁并隐藏，保留 WebView2、窗口锁与管道。隐藏和首次就绪分别记录，唤起只恢复并显示。托盘图标暂不可用时仍可双击快捷方式。加载失败、停服和换代由监视线程直接进入退出流程，需要确认时先显示隐藏窗口。

Windows 安装版和便携版在原生窗口首次显示前用 [AppUserModelID](https://learn.microsoft.com/zh-cn/windows/win32/shell/appids) 设置任务栏身份、名称和图标。通过任务栏固定或重开时使用同目录的 `Curio.exe`。窗口真正关闭时清除窗口属性。Shell 属性设置失败时继续显示窗口。

Windows 命名管道仅授权当前用户并拒绝远程连接。macOS 在当前用户独占的短路径目录创建 Unix 域套接字，复核对端 UID。连接本身只表示唤起，不接收命令、URL、脚本或文件。窗口定期核对服务启动标识与锁，短时读取失败再复核。退出不依赖历史 PID。

| 条件 | 处理 |
| --- | --- |
| 窗口正在准备 | 先隐藏原生空白页。Vue 挂载并标记 `starting` 后显示工作区底色，让依赖页面可见性的身份复核继续。只有初始化、登录或工作区进入 `ready` 后才确认启动成功。单独的 `loaded` 不算成功 |
| 缺依赖、引擎错误、导航失败、首屏前意外退出 | 取消本次窗口展示，若本次创建了进程则通过持有的进程句柄回收。确认服务启动标识未变且仍就绪后，回退到同一站点的 `/app` 一次。回退失败保留地址和恢复方式，不回滚服务 |
| 初始化无响应 | 首次等待回执上限为 25 秒，后续按两端冷启动校准。仅在能够排除迟到窗口后回退。已有页面的身份复核、业务慢请求或热重载不触发回退 |
| 用户关窗、已有窗口崩溃 | 主动关闭优先于启动回退，成功显示后不再自动开其他客户端。下次用户打开时重新确认实例 |
| 服务暂时 `ready=false` | 同一启动标识的开发重载保留窗口，复用页面重连机制。已打开的窗口不会触发第二次自启 |
| 明确停服或服务换代 | 所属窗口停止向旧站点发请求，按关闭保护处理本机未保存内容，再退出。服务异常退出时用控制锁与运行记录交叉核实，不自动附着同端口新服务 |

启动器用匿名管道一次性传入控制目录、模式、协议布尔值 `https`、实际端口和服务启动标识，按本次进程接收 `ready`、`activated` 或 `cancelled`。旧启动记录缺少 `https` 时仅按 HTTPS 处理。异常退出、无效回执或超时仅回收本次创建的客户端。启动者退出后窗口仍可接受唤起，停服不等待桌面进程。

## 站点与登录隔离

遵守[精确来源校验](../接口设计.md#运行模式与请求边界)。默认 HTTP 只连接本机站点并使用 WS，不申请或检查证书。macOS [应用配置](../../../app/desktop/Curio.spec)按 [Apple 的域名例外](https://developer.apple.com/documentation/bundleresources/information-property-list/nsapptransportsecurity/nsexceptiondomains)仅对 `localhost` 与 `curio-dev.localhost` 允许 HTTP。启用 HTTPS 时沿用[本机 HTTPS 生命周期](多用户管理与身份认证系统.md#本机-https-生命周期)，WebView 必须独立验证站点名、证书和 WSS，开发站另验域名解析。探针成功不能证明 WebView 信任证书。不得忽略证书错误、自动降级、修改 Host 或使用 PyWebView 自带的 SSL 服务器代替现有入口。

区分两个标识。服务启动标识只用于绑定这次进程。浏览数据使用当前系统用户、稳定实例位置和站点来源确定独立配置，站点含模式、协议、主机和实际端口。沿用[本机证书目录的路径规范化思路](../../../app/backend/src/local_https.py)，不复用密钥或证书文件。启动标识、窗口 PID 不能作为长期目录名。切换协议、端口或实例时可要求重新登录，不能把旧 Cookie 复制到新站点。[Cookie 本身不按端口隔离](https://www.rfc-editor.org/rfc/rfc6265#section-8.5)。

| 平台 | 实施与待验证点 |
| --- | --- |
| Windows | 安装和运行都要识别实际 [WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)，拒绝 MSHTML。缺失时配置脚本只提示一次官方安装链接，不主动安装（Q3 A）。按实例与站点指定 `%LOCALAPPDATA%\Curio\Desktop\profiles\…`，验证 [WebView2 用户数据目录](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/user-data-folder)实际生效 |
| macOS | 生成具备稳定应用标识、图标和[麦克风用途说明](https://developer.apple.com/documentation/avfoundation/requesting-authorization-to-capture-and-save-media)的轻量 `Curio.app`，由应用承载 GUI 进程。`~/Library/Application Support/Curio/Desktop/` 保存窗口几何信息，网页数据交由系统 WebKit 管理 |

**macOS 独立容器。** [PyWebView 6.2.1 Cocoa 源码](https://github.com/r0x0r/pywebview/blob/6.2.1/webview/platforms/cocoa.py#L548-L581)使用默认存储。[适配器](../../../app/desktop/src/curio_desktop/macos.py)在渲染器初始化事件中限定 Cocoa 模块使用的配置工厂，按 [WebKit 多配置接口](https://webkit.org/blog/14423/building-profiles-with-new-webkit-api/)将由实例和来源稳定派生的 UUID 对应存储绑定到建窗配置。导航前核实实际标识，不匹配即拒绝，不清除默认容器。macOS 14 以前继续使用浏览器（Q4 A）。此路径仍需 Mac 实机验证。

持久化窗口关闭 PyWebView 默认私密模式，保持登录仍由原会话 Cookie 有效期与用户选择决定。浏览数据只存当前系统用户的私有目录。禁止另存会话值、复制系统浏览器配置、将业务响应写入持久缓存或随实例备份迁移控制信息和浏览数据。原有全设备撤销、换库和换号清屏规则继续生效。

## 页面与系统交互

**一体化窗口顶部。** 保留系统窗口操作和关闭事件。macOS 使用[全尺寸内容视图](https://developer.apple.com/documentation/appkit/nswindow/stylemask-swift.struct/fullsizecontentview)和透明标题栏，隐藏窗口名。读取 AppKit 关闭按钮的左缘作为工作区侧栏内容起点，缩放按钮的右缘用于避让设备标签。保留原生按钮位置。测量不可用时，侧栏内容默认距左缘 16 px，标签区预留 84 px。

[macOS 适配](../../../app/desktop/src/curio_desktop/macos.py)在 `before_show` 清除 PyWebView 6.2.1 给标题栏容器设置的系统底色，由网页绘制顶行。透明标题栏会将空白处的点击传给 WKWebView。原生层排除系统按钮后，只在顶部 36 CSS 像素内查询鼠标按下位置的页面元素。空白背景由 AppKit 处理拖窗和双击，快速松开时只补一次位移。设备标签、控件和正文保留网页交互。调整[顶栏高度](../../../app/frontend/src/style.css)时同步核对原生命中边界。

Windows 的 [WinForms 窗框](../../../app/desktop/src/curio_desktop/windows_caption.py)清除 PyWebView 的 DWM 扩展边距，在支持的系统上隐藏外框描边。WebView2 让出右上角 200 × 36 逻辑像素及普通窗口顶部 4 逻辑像素的缩放区，由窗体以侧栏色填充。按钮绘制和命中共用按显示器 DPI 换算的边界，悬停底色在该边界内按[窗口样式](../UI设计规范.md#curio-桌面窗口)绘制。最大化按钮返回 `HTMAXBUTTON` 供系统贴靠识别。按下和松开命中同一按钮时发送对应的 `WM_SYSCOMMAND`，关闭仍走原有托盘和退出保护。还原时仅纠正 WinForms 在系统恢复尺寸后嵌套发起、恰好多算一份原生标题栏高度的调整。

顶部其余空白通过 [WebView2 拖动区](https://learn.microsoft.com/en-us/dotnet/api/microsoft.web.webview2.core.corewebview2settings.isnonclientregionsupportenabled)交给系统，标签、侧栏和调整宽度的手柄仍接收网页操作。高对比度或无法安装时保留标准窗框。

原生壳就绪后向主文档标记一体化模式，刷新后恢复。Windows 仅从同源 WebView2 接收 `curio-caption:#RRGGBB` 侧栏色，网页缩放时同步窗口按钮所需的 CSS 尺寸，不提供窗口操作接口。桌面多机直接复用窗口顶部，单机和多机的可用正文高度相同。介绍页只复用布局，不设置桌面身份。见[窗口交互](../UI设计规范.md#curio-桌面窗口)。

[AC-51 多机客户端](../前端架构设计.md#远程连接与中转服务)接入后，桌面仍只访问本机入口。机器快捷键只在桌面窗口启用，托盘隐藏保留所有标签，真正关闭合并检查未保存内容。大版本不符时仅通过明确点击的[一次性网页交接](../接口设计.md#门户与本机网关)唤起系统浏览器，校验当前所配站点 origin 与精确 `/connect` 路径，不将外站载入桌面窗口。

macOS 的 [WKWebView 配置](../../../app/desktop/src/curio_desktop/macos.py)使用 `WKInactiveSchedulingPolicyNone`，让已发出的草稿保存、会话切换和审批请求在窗口暂时失活时仍可处理回执。页面可见性变化仍由工作区管理订阅暂停和恢复。

- **页面就绪与关闭。** Vue 通过固定标记和关闭事件提供页面状态与未保存提示，不传正文或账号凭据。从 [App.vue](../../../app/frontend/src/App.vue) 的身份页与工作区挂载条件取值。[原生客户端](../../../app/desktop/src/curio_desktop/window.py)只在受控主文档读取页面状态。原生窗口按需读取当前路由和已验证的登录链接，不能据此授予权限。[PyWebView API](https://pywebview.flowrl.com/api/) 的 `evaluate_js` 使用 `eval`。使用固定的 `run_js` 表达式读取标记，保留[现有 CSP](../../../app/backend/src/entry.py)，不开放通用 Python 调用。
- **本机未保存内容。** 复用[草稿同步](../前端架构设计.md#草稿隔离与跨刷新恢复)和[编辑器脏状态](../../../app/frontend/src/composables/useSourceDrafts.ts)。[热刷新保护](../../../app/frontend/src/composables/useLauncherUpdates.ts)把后台生成也算忙碌，不能原样用于关窗。真正退出时先取消本次原生关闭事件，异步完成必要同步或确认后仅放行对应窗口的一次关闭。无需保护时直接关闭。关闭、崩溃或重连都不得补发结果未知的写操作。
- **导航。** 使用 [WebView2 导航事件](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security)或 WKWebView 导航代理逐次检查主文档与重定向的精确来源。禁用文件 URL 和远程调试。只将用户主动打开、符合现有链接策略的外链交给系统处理，阻止任意协议、脚本弹窗和跨站顶层跳转。保留受控的站内附件预览、Blob 和下载，禁止将 Blob 或本机路径交给外部浏览器。
- **第三方授权。** 浏览器保留[预开空白页逻辑](../../../app/frontend/src/components/settings/connections/loginWindow.ts)。窗口内跳过空白弹窗，在现有连接面板取得已校验的正式授权链接后交由系统浏览器处理，必要时沿用[手动打开或设备码入口](../../../app/frontend/src/components/settings/connections/SubscriptionLogin.vue)。继续由原发起账号核验授权结果，不在窗口代理中记录链接、回调或令牌。参见 [RFC 8252](https://www.rfc-editor.org/rfc/rfc8252#section-6)。
- **文件与输入。** 显式启用文本选择、缩放和受控下载。保持[选区](../../../app/frontend/src/engine/selection.ts)、[附件拖放](../../../app/frontend/src/composables/useAttachmentDrop.ts)、[回答文件下载](../../../app/frontend/src/components/attachments/AnswerDownload.vue)与[语音采集](../../../app/frontend/src/lib/speech/capture.ts)的权限和上下文。麦克风仅在用户开始听写时申请，拒绝或不支持时保留文字输入。全局快捷键不得拦截输入法候选、编辑器或终端操作。
- **浏览器并用。** Windows 和 macOS 不创建自定义菜单。仅桌面端的[设置侧栏](../../../app/frontend/src/components/settings/SettingsLayout.vue)底部提供「在浏览器中打开」。两端通过已有新窗口事件接收固定同源链接 `/app#curio-open-browser`，只响应用户点击。窗口从当前主文档读取位置，复核实例后尽量直达当前项目或分支，其他页面打开工作区（Q5 B）。只允许固定的 `/app` 或经[现有路由规则](../../../app/frontend/src/router/identity.ts)校验后重新构造的项目、分支路径。剔除查询、片段、草稿标识及认证材料，浏览器自行鉴权。禁止把当前窗口的完整 URL 直接交给系统。

## 实施顺序

| 阶段 | 交付与退出条件 |
| --- | --- |
| D0 双端原型 | 用临时实例验证可信 HTTPS、开发域名、WSS、Vue 就绪与原生关闭事件。优先验证 macOS 数据容器和导航代理的接入时点，以及 Windows 引擎识别。记录依赖版本和无法支持的组合，暂不切默认入口 |
| D1 启动与回退 | 分离服务启动和打开客户端的异常处理，统一参数、前后台、重复打开。注入窗口早退和超时后服务仍可用 |
| D2 窗口管理 | 同实例只出现一个窗口。完成唤起、最小化恢复、跨屏位置记忆、关闭保护和按代次退出 |
| D3 平台接入 | 按 Q3、Q4 接入运行环境和隔离存储，核对登录保持与撤销。禁止把无法证明隔离的组合纳入桌面默认范围 |
| D4 页面兼容 | 联调导航、授权、附件、语音、快捷键与 Q5 的浏览器入口，保持浏览器、远程页面及热更新行为 |
| D5 环境与入口 | 在当前用户开始菜单或应用程序目录和桌面生成入口（Q2 B）。配置可重复执行，只更新属于本安装的文件，不覆盖已有同名应用。同步真实命令和依赖说明 |
| D6 平台验收 | 按 [DW-01～16](../../技术验证/PyWebView桌面客户端验证方案.md#验收矩阵)记录分项结果，桌面验收通过即独立默认启用（Q1 A）。回退时仅切回浏览器，保留服务、数据和现有窗口中的未保存内容 |

## 与原生执行并行开发

以合入时的版本分支为准，先复核 [Windows 配置](../../../scripts/windows/setup.ps1)、[启动参数](../../../scripts/windows/dev.ps1)、[运行模式](三种运行模式.md)与安装路径。桌面依赖独立准备，不替换 AC-47 的环境探测、用户权限或工具链。对接改动只做增量合并。

保留 [Windows 原生适配](Windows原生适配.md)对[受管执行](../../../app/backend/src/isolation/platforms/__init__.py)与[管理员开发项目](../../../app/backend/src/development/host.py)的独立决定。合并时若另一分支已更新开关或证据，先按最新记录核对，不用本设计起草时的状态覆盖。DW 与 WIN 证据分别归档。

# Curio 前端

[PyWebView 桌面入口](../desktop/README.md)复用 `/app` 和现有身份守卫。`App.vue` 通过 `data-curio-page` 区分已挂载和可用，原生窗口在挂载后显示，避免隐藏状态暂停账号核验。`Workspace.vue` 处理 `curio-check-close` 事件，检查未保存内容。Windows 和 macOS 桌面窗口在设置侧栏底部提供「在浏览器中打开」，网页版隐藏。官方发行包的本机管理员可在该入口下方进入「检查更新」。独立页和本机浏览器的「本地访问密码」页复用 [ClientUpdateCard](src/components/settings/ClientUpdateCard.vue)，仅独立页进入时主动检查。`data-curio-chrome` 标记一体化窗口布局，桌面多机共用 [MachineStrip](src/remote/MachineStrip.vue)，介绍页模拟系统圆点，设备标签跟随内存目录。`data-curio-desktop` 仅影响交互，不参与鉴权。外部授权仍通过当前连接面板校验链接。见[平台交互边界](../../docs/系统设计/专题设计/PyWebView桌面客户端.md#页面与系统交互)。

> [个人 AI 工作台](../../docs/产品设计/个人AI工作台PRD.md)内部保留唯一所有者身份与共享体验用户。两类工作区各自保存对话和草稿。公网访问仍使用配置好的站点认证。

基于 Vue 3（Composition API + `<script setup>`）+ TypeScript + Pinia + Vue Router + Tailwind CSS v4 + `shadcn-vue` + Lucide + Vite 构建。

[体验入口](src/lib/experience.ts)只在介绍页接受专用片段，清理地址后准备，点击才兑换。管理员在独立的[体验模式](src/components/settings/DemoSettings.vue)中勾选模型、开启体验、复制或重置链接。仅向完全可信的熟人分享。持有链接的人可进入同一体验区，使用管理员的额度并修改共享内容。AI 在本机运行，系统提示词无法保证文件隔离。体验者查看[管理功能预览](src/components/settings/DemoPreview.vue)时无需管理接口。联调共享内容和在线撤权请使用[隔离的真实后端](../../docs/技术验证/体验模式验证方案.md#本地验证记录)，Mock 仅供单浏览器演示。

[切换 Harness 自动分支](../../docs/产品设计/切换Harness自动分支PRD.md)通过普通输入框选择下一问目标。提交与回执见 [useHarnessSwitch](src/composables/useHarnessSwitch.ts)，阅读缓存见 [useSwitchHistory](src/composables/useSwitchHistory.ts)。手动子首问仍保留独立草稿。

## 远程连接

[多机工作区、门户、兼容包与浏览器验证](REMOTE.md)记录 AC-51 一期三个构建入口、通信归属及实测范围。安装端从「切换电脑 → 添加连接」直接进入本机远程连接设置。安装端与网页门户使用同一[中转账号表单](src/remote/RelayAccountForm.vue)，用户名和密码仅用于中转站，与本地访问密码互相独立。

## 快速启动

```bash
cd app/frontend
pnpm install
```

### 1. Mock 模式启动（无需后端，模拟 HTTP 与 WS）

开发服务只监听回环，使用模拟身份和个人工作台。使用独立浏览器配置，避免把真实资料或密钥输入 Mock。

```bash
pnpm dev
```

Mock 模式内置丰富演示与验证场景：
- 默认项目含多棵树。支持项目和整树操作，Mock 使用浏览器数据和模拟时间。迁移、持久清理、多页面同步和恢复崩溃测试需关闭 Mock 接入隔离后端。
- 7 层递归对话树（含侧栏无限缩进横向滚动与超 4 层折叠面包屑）、重叠锚点角标、历史只读版本及「原文定位失效」降级示例；
- 不同分支预置多档实时余量（正常 `68%`、`< 20%`、`< 10%`、`0%` 及「暂不可用」）；
- 在输入框中输入特定关键词可触发协议边界场景：`[审批]`（先选手动审批，验证单次授权与超时）、`[断网]`（`SEARCH_UNAVAILABLE`）、`[断连]`（`CODEX_UNREACHABLE`）、`[模型不可用]`（三项恢复操作）、`[超限]`（`422 INPUT_TOO_LONG`）；在分支首问页输入 `[摘要失败]` 可触发 `202 preparing -> failed (SUMMARY_FAILED)` 并保留草稿。

仅使用 Vite 打印的回环地址。开发服务器不读取公网名单，拒绝公网和局域网 Host、转发头、跨站来源与业务接口。常规开发保留回环 HMR，无后端代理。禁止将开发端口配置为隧道上游。

### 2. 生产构建与后端联调

使用[平台启动脚本](../backend/README.md#一行命令启动前后端)启动。所有平台默认 `CURIO_HTTPS=off`，浏览器通过 `http://localhost:8000/` 访问，按启动器输出的实际端口连接。本机 HTTP 使用同源 WS，无需证书。根路径直达工作台，收到匿名 `local_auto` 后以防伪令牌自动申请本机会话。HTTPS 和独立 Mock 保留介绍页。设置 `CURIO_HTTPS=on` 后，页面和实时连接改用 HTTPS 与 WSS。远程访问还需单独配置专用上游，不能映射本机管理入口、Vite 或预览服务。生产模式修改应用后重新构建并重启，失败时无开发入口回退。

手工验证构建时运行 `VITE_USE_MOCK=false pnpm build`。自定义 `--outDir` 使用新空目录。拒绝 Mock、跨源 API 基址和意外文件。[构建清单](productionReceipt.ts)在最终输出目录生成 `curio-build.json`，包含版本、Mock 标记和除自身外每个产物的 SHA-256。清单用于同版与完整性检查，构建目录本身须由可信用户控制。

桌面窗口的[三款离线字体](../desktop/assets/fonts/)仅由原生窗口注册，网页和远程构建不引用这些文件。官网字体许可证随产物分发。新增公开资源时同步登记文件名和服务类型，由构建清单与后端共同校验。[前端公开资源](publicAssets.json) · [后端产物校验](../backend/src/frontend_build.py)

介绍页默认中文，优先沿用已保存的语言选择，右上角 GitHub 左侧切换语言。新增介绍文案时将中文原文和英文补入[词表](src/components/intro/en.json)，用 [useDisplayText](src/lib/displayText.ts) 在显示时翻译，避免把译文用作状态或列表标识。偏好仅保存在浏览器的 `curio.intro.language`，不影响工作台。

中转介绍页首屏左侧下载，右侧远程连接。登录页的「返回官网」与品牌链接共用 [portalLinks](src/lib/projectLinks.ts) 返回对应首页。改动后核对[官方和自建站往返路径](../../docs/系统设计/专题设计/中转服务器.md#介绍页独立发布)。

介绍页、登录与本地设密页共用 [GitHub 项目与部署指南地址](src/lib/projectLinks.ts)。页眉、页尾和普通首屏的下载按钮跳至页内 `#download`。公开发行后在 `projectLinks.ts` 的 `downloadRelease` 同步可下载版本号与预发布状态，核对十一个附件名。下载表按 Windows、Linux、macOS 分行，按 x86_64 和 ARM64 分列。v0.5.13 及以前提供六条链接，其余五个按钮禁用。页尾的 GitHub 指南使用[部署链接](src/components/intro/DeploymentLink.vue)。仅体验链接的首屏主按钮「立即体验Curio」调用 `demo.enter`。

#### 前端演示模式

[介绍页](src/components/views/IntroductionPage.vue)使用[独立画框](src/components/intro/DemoWorkspace.vue)按需挂载[正式工作区组件](src/demo/DemoStage.vue)。每个画框自带视口、内存路由和 Pinia。只传合成场景，不接入登录、真实目录、模型、文件系统或终端。设备偏好不落盘。这个模式没有单独的登录入口或运行参数。

- 更新应用界面时改正式组件。介绍页重新构建发布后同步。添加演示时在[合成数据](src/demo/fixtures.ts)和[内存传输](src/demo/transport.ts)提供必需数据，不能回退到真实请求。
- 在[双端时间线](src/components/intro/previewTour.ts)编排操作，在[控件定位](src/demo/targets.ts)映射实际元素。设备边框、遮罩、镜头缩放和平移留在画框外。切换设备会重建视口，减少动态效果时展示静态结果。
- 在本目录运行 `pnpm build:portal`，再运行 `python3 -m http.server 4397 --bind 127.0.0.1 --directory portal-dist`，访问 [本地介绍页](http://127.0.0.1:4397/)。只预览首页，远程连接需要真实中转站。独立发布仍走 [原流程](REMOTE.md)，不要直接上传本地预览产物。

[星空背景](src/components/intro/IntroSky.vue)按视口播放。首屏文案、按钮和开发者卡片只在首次挂载时入场，不加 `data-scene`。工作区图示由[卡片播放逻辑](src/components/intro/cardMotion.ts)在完整可见时触发，完全离开后才允许重播。减少动态效果时保留静态内容。

首屏和页尾共用[作者署名](src/components/intro/IntroAuthor.vue)、[作者资料](src/lib/projectLinks.ts)与[本地头像](src/components/intro/author.jpg)，只在点击时前往 GitHub。

「开箱即用」与「一键导入本机配置和已有项目」在中英文页面各占一行。标题下的四款 [Harness](src/components/intro/harnesses.ts) 使用统一的[图标](src/assets/icons/README.md)。标题下的列表在窄屏排为两行两列，宽屏保持四列。列表下的连接方式和适配进展按同一字号连续排列。其后为[首次使用演示](src/components/intro/FirstUseShowcase.vue)，可用 `#first-use` 直达。手机和电脑共用同一桌面窗口和播放步骤，按实际控件位置移动镜头，鼠标和窗口一起缩放。桌面画框最大宽 768 px，空间充足时用较远的镜头，结尾展示完整工作区。手机保留局部特写，结尾聚焦左栏与会话。调整[示例项目和会话](src/demo/firstUse.ts)时，同步核对[导入列表、侧栏和对话](src/demo/FirstUseScene.vue)中的会话标识、标题和轮数，确认中英文停帧都能看清选中行及完整问答。正式欢迎页与演示共用[检测卡片](src/components/views/FirstUseHarnesses.vue)。[提问选项面板](src/demo/ModelScene.vue)仅供 Windows 安装向导离线截图使用。

首屏下方的三句短问与「来试试 Curio！」是静态双语文案。短问使用本地的 Resource Han Rounded CN Regular，邀请语使用 Noto Sans SC Medium。修改问句时，用 FontTools 的 `pyftsubset` 从 [Resource Han Rounded CN v0.990](https://github.com/CyanoHao/Resource-Han-Rounded/releases/tag/v0.990) 的 Regular 字体重新提取三句中英文的 WOFF2 子集。修改邀请语时可用 Google Fonts CSS2 的 `text` 参数更新子集。随后的[多端互联](src/components/intro/DeviceShowcase.vue)、[跨设备收发](src/components/intro/AgentShowcase.vue)、[右侧栏](src/components/intro/ToolsShowcase.vue)共用[指针定位与播放控制](src/components/intro/tour.ts)。[故事数据](src/components/intro/conversation.ts)分别提供实机预览的搜索联调、选机时的鸟鸣地图与录音分析、三位 Agent 合作的月球短剧和远程工具中的像素潜艇游戏。跨设备收发特写通过 [agents 演示步骤](src/components/intro/previewTour.ts)展示音效师与科学顾问的往来，窄屏按侧栏滑动时长等待目标就位再点击。这三段特写在标题下显示简短说明，通过独立的 `data-scene` 标识绑定播放状态，离开画面时清理定时器。示例项目配色用于文件夹、拖动预览、引用和收发对象。工作区演示和特写通过 [SessionNote](src/components/workspace/SessionNote.vue) 显示工作区的折叠气泡，引用标签与问题文字共用气泡，设备名和模型图标位于项目色标签内。右侧栏使用 [RightSidebar](src/components/workspace/RightSidebar.vue) 和 [Workbench](src/components/development/Workbench.vue) 展示合成项目。

[启动区](index.html)在移动端显示 Curio 图标和字标，桌面保留原底色。[入口处理](pageShell.mjs)供 Vite 和公网开发版共用，内嵌 [favicon.svg](public/favicon.svg) 并将打包样式表放到启动区之后，首屏无需等待应用资源。

[页面壳](src/App.vue)只经 [auth Store](src/stores/auth.ts) 请求 `GET /api/v1/auth/session`，不从旧设置、项目或其他业务接口取得身份。网络失败时手动重试。身份未确认前不挂载[工作区](src/Workspace.vue)，不读取偏好、启动 WebSocket、订阅版本通知或加载私人数据。

回归运行 `pnpm test tests/components/identityShell.test.ts tests/launcherBundle.test.mjs tests/viteProxy.test.ts`，覆盖匿名直达、重试、开发入口和正式构建。

### 3. 真实后端热更新联调

从仓库根目录按[三端命令](../../README.md#开发联调与演示)启动。Linux 示例为 `./scripts/linux/dev.sh --mode development`。默认访问 `http://curio-dev.localhost:8100/`，设置 `CURIO_HTTPS=on` 后用同一主机的 HTTPS 地址。手机访问还需[显式配置专用隧道](../backend/README.md#开发模式公网联调)并登记 HTTPS 域名。切换协议或运行模式时[先停后启](../../docs/系统设计/专题设计/三种运行模式.md#切换模式)。同一实例保留本地访问密码、对话、文件和设置，站点变化后可能需要重新登录。

[模式配置](vite.config.ts)只允许[内部入口](development.mjs)启动真实联调。本机 Vue 和样式由 Vite 原位热更新，业务与 HMR 连接都跟随页面协议。Vite 仅监听随机回环端口，两个模式均核验本次启动密钥。HTTPS 模式额外核验临时服务证书。公网从[内存构建](developmentAccess.mjs)按需加载分块，复用带指纹的文件。登录后通过同源 `/__dev/hmr` 接收构建版本，新版本就绪时[等待登录、输入和同步](src/lib/developmentReload.ts)再刷新。结果未确认的写入请先核对。配置、依赖或环境改动需完整重启。

`pnpm dev` 固定为 Mock，可与真实联调并行。设置 `VITE_USE_MOCK=false` 不会改变独立 Vite 的模式。

### 浏览器设备偏好

按内部用户 ID 保存，工作区位置再按库代次区分。停止读取和导入旧共享键。

### 认证与管理客户端

[IdentityClient](src/api/auth.ts)按浏览器标签页创建，先调用 `check()` 获取同源会话。匿名表单和管理写入均使用防伪头，登录后另带当前会话 ID。[管理接口](src/api/admin.ts)以角色、权限和入口筛选操作，写入携带读取时的对象修订或域名原值。退出或换号后丢弃原有管理对象和迟到响应。写入结果不明时重新读取，禁止自动重发。

运行 `pnpm test tests/stores/identity.test.ts` 验证[个人工作台接口](../../docs/系统设计/接口设计.md#个人工作台接口变更) 的请求、授权失效和会话竞态。[合成服务](src/api/mock/identity.ts)只在内存中演示账号状态，一次 `browser()` 对应一台设备，同一返回值可模拟多个标签。它没有真实身份或部署能力，密码强度、限流、数据库事务、DNS 与 Cookie 安全均需以后端和实机验证。

### 登录、设置和跨页恢复

[身份路由](src/router/identity.ts)仅保留合法的项目、分支和草稿目标。[本地访问页](src/components/auth/AccessPage.vue)只用于 HTTPS 密码登录和首次在本机设置密码，不需要邮箱。旧的注册和找回链接按当前身份进入登录、设密或工作区，丢弃附带参数。登录页的「忘记密码」展开[离线重置指引](../backend/README.md#离线重置本地访问密码)。本机 HTTP 保持免登录，已认证会话的 `setup_required` 为真时可在「本地访问密码」提前设密。HTTP 改密须校验原密码。HTTPS 改密只填两次新密码。管理写入结果不明时先核对状态，避免重复写入。

[工具权限](src/components/settings/ApprovalSettings.vue)沿用已保存的手动选择，缺省、新建体验会话及恢复默认时使用自动审批。首次进入和首问无需选择。主动从手动改回自动时确认，下一次发送生效。管理员跨设备沿用，体验用户仅限当前登录。

[会话状态](src/stores/auth.ts)在隐藏、离线、历史恢复和跨标签变更时先遮蔽工作区，同一会话核验成功后保留输入。切号、撤权与换库时清理旧订阅和请求，重新加载首页。浏览器 Web Locks 串行化同源续期，令牌和私人表单不写入设备存储。管理与工作区的失效恢复见[前端设计](../../docs/系统设计/前端架构设计.md)。

用上文同版正式构建，在 Linux 或 WSL2 准备 Chromium、Playwright 1.48.0 与 NSS 的 `certutil` 后运行下列回归。脚本创建临时数据根、浏览器配置与独立证书库，使用回环 HTTPS、WSS、模拟隧道、合成身份与 Fake，不要求真实域名、账号或密码。浏览器视口模拟不能替代真机测试。

```bash
# 从 app/backend 执行
# HTTP 专项无需 certutil，无证书或隧道
PYTHONPATH=src:tests uv run --frozen --with playwright==1.48.0 python ../../tests/account_browser.py --http
# HTTPS 及受控隧道专项
for suite in account_browser management_browser demo_browser resume_browser connections_browser; do
  PYTHONPATH=src:tests uv run --frozen --with playwright==1.48.0 python "../../tests/$suite.py" || exit 1
done
```

[冷启动验证](../../tests/persistent_browser.py)使用独立 Chromium 用户目录和真实进程退出，覆盖保持登录、一次静默续期、轮换后重启、注销及取消保持登录。[受控切换](../../tests/cutover_browser.py)覆盖保护切换、匿名拒绝、两类工作区的三台设备和恢复外层保护。两组的准备、命令和范围见[浏览器记录](../../docs/docs-for-agents/开发日志/2026-12-20-37-受控入口切换演练.md)。

在安装了 Bubblewrap 的 Linux 或 WSL2 上，准备同版 Playwright 的 WebKit 和系统依赖后，从 `app/backend` 运行 `PYTHONPATH=src:tests uv run --frozen --with playwright==1.48.0 python ../../tests/webkit_browser.py`。[WebKit 回归](../../tests/webkit_browser.py)在独立挂载空间校验错误 CA 被拒和临时 CA 受信，复用完整账号流程。检查站内写入的精确 Origin 和 Referer 边界。不要使用忽略证书错误的选项，也不修改主机证书库。

## 一键启动与远程反馈

生产模式由[启动器](../backend/README.md#一行命令启动前后端)按协议提供同源构建。代码变更后重启，生产不开放更新通知。

## 端口映射与连接复用

旧 Vite 代理方案已退役。禁止映射本机管理入口、Vite 或 Mock 端口。远程入口须按[部署设计](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口)保持原始 Host 与 HTTPS/WSS。

## Harness 设置

工作台遵循[平级 Harness 契约](../../docs/系统设计/接口设计.md#平级-harness-契约)，请求带 `X-Harness-Contract: 2`。[设置 Store](src/stores/settings.ts) 按服务端注册表顺序展示全部工具。新会话优先沿用项目最近选择，项目无记录时使用账号预选，失效时保留原选择。从未选择过 Harness 时先进入[首次选择页](src/components/views/FirstUsePage.vue)，逐项查看检测结果，整轮完成后选择并保存初始组合。同一会话恢复时保留已完成的检测和当前选择。首次页不提供配置入口。无可选项时管理员可直接进入工作区，再从设置配置，不保存空组合。主动改选由 rememberChoice 立即保存，不要求发送。根首问、续问受理或子节点创建成功后，按需在后台同步[各 Harness 的默认组合](../../docs/产品设计/Harness平级插件架构PRD.md#各-harness-的默认组合)。

所有注册程序共用[同一面板](src/components/settings/AccountHarnessPanel.vue)。程序管理只管程序。Harness 名称旁的「启用」是唯一开关，直接使用个人连接接口，不再额外读取或写入全局策略。尚未选定程序时点击「启用」会展开程序选择区，自动检查失败后也可从这里选择已有程序。未安装或缺组件时隐藏「检查更新」，具备条件时「一键安装」和「使用已有程序」并列，后者仅供本机管理员。配置完成后点「管理」查看维护详情。只有管理员能启停服务、维护连接。体验者只使用获准的组合。停用保留配置和历史，断开清除本人对应的连接与凭据，外部账号不变。

- [Harness 设置回显](../../docs/系统设计/前端架构设计.md#全屏设置页)按会话和 Harness 复用程序状态与连接列表，模型直接读取工作区目录。切换时合并在途请求。重启或整页刷新后先显示能力响应中的只读摘要，再按区复核。
- [个人连接](src/components/settings/connections/PersonalConnections.vue)按后端支持情况显示登录或密钥入口。多连接的名称可留空，确认前按连接方式或提供商显示建议名。需要修复时直接操作，其他维护入口在「管理连接」中。模型详情只展示原生 ID、思考强度和已知窗口。打开页面或选择模型复用已有目录，实际交付失败后说明原因。管理和使用本人连接时不区分设备。所有插件的旧连接、本机导入和内网连接均无需跨设备放行。
- [编辑器](src/components/settings/connections/ConnectionEditor.vue)只接受获批端点 ID。请先核对地址再提交新密钥。切换目标、遮蔽、取消或离开时会清除输入。授权链接仅限[官方入口](src/lib/personal.ts)，在原窗口确认登录结果，五分钟内有效，服务方可缩短有效期。DeepSeek 订阅登录仅支持本机入口。Codex 的「添加连接」可选择订阅或单独计费的 OpenAI API Key，替换和断开不会自动改投旧会话。OpenCode 自定义替换按[个人连接契约](../../docs/系统设计/接口设计.md#93-现有路由收口)说明继承范围及匿名行为。
- Codex 本机订阅登录在最终确认时[预留窗口](src/components/settings/connections/loginWindow.ts)，清除 opener 后由[事务面板](src/components/settings/connections/useSubscription.ts)核验并打开官方链接。面板保留相同的手动链接，轮询不重复弹窗。公网入口和手动设备代码模式不预留窗口。独立 Mock 模拟端口占用，禁止自动打开真实授权页。详见[交互规范](../../docs/系统设计/UI设计规范.md)。
- [模型设置](src/components/settings/connections/PersonalModels.vue)依赖本人当前能力目录。[模型列表](src/components/settings/connections/ModelCatalog.vue)按能力[分组和筛选](src/components/settings/connections/ModelGroups.vue)，支持按名称、原生 ID 和连接搜索，调整展示范围与默认组合、配置档位和验证工具。默认及新增模型全选，隐藏只影响问答和标题。摘要独立按支持范围列出模型。目录可见不代表有余额。验证前需确认可能产生的费用，不使用项目资料。凭据、授权码不进入偏好或设备存储。
- [偏好](src/types/api.ts)按 `harness_preferences[id]` 存储默认组合和隐藏列表。保存带当前设置修订号，冲突重读并保留本次修改，由本人核对后再提交。[程序面板](src/components/settings/ProgramPanel.vue)按组件显示版本和管理方式。按钮与确认框共用[版本文案](src/lib/versions.ts)。无审核包时隐藏「一键安装」，本机管理员仍可选「使用已有程序」。
- 新增适配器时，在[后端注册表](../backend/src/harness_plugins/registry.py)声明受审表单和能力。在仓库根运行 `uv run --frozen --project app/backend python app/frontend/generate_harness_index.py` 同步[客户端索引](src/lib/harnessIndex.json)，加 `--check` 验证。登录地址只取受审索引。页面以服务端裁剪后的能力和操作权限为准。
- 在 `app/frontend` 运行 `pnpm test tests/harnessContract tests/components/accountPrograms.test.ts`。契约测试遍历生成索引，并注入一个测试插件，覆盖设置、使用入口、偏好冲突、权限和安装状态。[账号模拟数据](src/api/mock/accountHarness.ts)只用于隔离测试。
- 运行 `pnpm test tests/stores/personalConnections.test.ts tests/components/{accountPrograms,personalConnections,harnessModels}.test.ts tests/harnessContract`。上文 [connections_browser](../../tests/connections_browser.py) 通过合成授权驱动验证账号、跨设备和页面交互。真实程序、服务商与平台资格须另按[工作台验证方案](../../docs/技术验证/个人AI工作台验证方案.md#验收矩阵) 验收。

## 安全设置

[API Key 管理](src/components/settings/ApiKeySettings.vue)的供应商列表末尾可选自定义服务，按协议匹配 Harness，自动获取模型或手填 ID。[连接详情](src/components/settings/connections/ConnectionEditor.vue)仍可管理地址与模型。[公网访问](src/components/settings/PublicAccess.vue)保留站点配置。只有本机管理员能修改。HTTPS 登录后在[本地访问密码](src/components/settings/MyAccount.vue)查看本人会话和退出设备。设置导航按[服务端权限](src/components/modals/SettingsModal.vue)筛选。体验区不提供绑定目录、主机文件管理、Git 或终端。敏感设置仅展示脱敏预览，所有操作仍由后端鉴权。

保存前校验对象修订，冲突后重读。[会话](src/types/auth.ts)只兼容读取固定为 `false` 的 `user_access_enabled`。安全日志保留对旧版事件的解释。工作台不读取沙箱状态，不加载成员管理或相关组件。

## 校验与构建命令

日常从仓库根目录[按改动选测](../../CONTRIBUTING.md#验证与检查)。设置按需选用[账号连接](tests/components/personalConnections.test.ts)或[插件契约](tests/harnessContract/account.test.ts)。

```bash
pnpm typecheck   # Vue + TypeScript 类型检查
pnpm lint        # ESLint 检查
pnpm test        # Vitest 单元测试与组件/Store 集成测试
pnpm build       # 生产构建（输出至 dist/）
```

## 项目导航

登录后 `/app` 显示[新会话首页](../../docs/产品设计/项目与多树管理PRD.md#新会话首页)，默认选中独立「新聊天」，保留最近项目及其访问位置。发送首问或添加资料时才新建或复用会话。刷新分支或草稿的具体地址仍打开对应内容。空项目直接复用首页。首页、侧栏新建时的等待页、空会话和子分支首问共用[居中布局](src/components/workspace/FirstQuestionLayout.vue)。首问进入消息流后，同一输入框回到底部。主对话各栏的发送跟随、阅读和来源定位统一由[对话视口](src/composables/useConversationViewport.ts)处理。键盘与正文同时变化时按[自然滚动设计](../../docs/系统设计/专题设计/对话自然滚动.md)分别测量。

[独立聊天](../../docs/产品设计/多项目左侧栏PRD.md#独立聊天)从侧栏「新聊天」进入，桌面在顶部，窄屏在「设置」正上方。[会话打开流程](src/composables/useSessionOpening.ts)复用未发首问，目录中的 `chat_draft` 只用于定位和继续输入。首问受理后选中对应聊天。项目组下方始终保留「聊天」，按 10 条独立展开。[移至项目](src/components/layout/ChatProjectMenu.vue)列出全部未归档项目。归档前保存已编辑草稿，在「设置 → 已归档项目和聊天」中可恢复。详见[前端状态与导航](../../docs/系统设计/前端架构设计.md#独立聊天)。

[文件与会话拖放](src/composables/useAttachmentDrop.ts)按对话面板接收。含发送框的视图在包住正文和输入区的共同祖先上标记 `data-attachment-pane`，将左右侧栏和分隔条留在外部。窗口级拦截只阻止浏览器打开文件。新视图复用 `Composer` 的附件上传和会话引用流程。

[工作区触摸手势](../../docs/产品设计/移动端适配PRD.md)由 [useSidebarSwipe](src/composables/useSidebarSwipe.ts) 和 [AppShell](src/components/layout/AppShell.vue) 处理。单指从正文或首问留白右滑打开左侧栏，在项目、会话、行尾按钮或遮罩上左滑收起。宽屏点按固定，滑出仅临时覆盖。[useSidebarLayout](src/composables/useSidebarLayout.ts) 按窗口宽度计算抽屉宽度、右缘渐隐和总行程。抽屉[导航正文](src/style.css)默认为 16 px，窄屏底部「新聊天」和「设置」使用 18 px 文字和 20 px 图标，独立于首问标题，侧滑聚焦容器，Tab 导航保留按钮轮廓。调整方向判定时请同时核对[正文翻页](src/composables/useMessagePages.ts)。

窄屏聊天正文和首问留白可左滑打开右侧栏。[Workspace](src/Workspace.vue) 通过 [useRightSidebar](src/composables/useRightSidebar.ts) 复用侧滑判定，[Sheet](src/components/ui/Sheet.vue) 接收跟手进度，完成打开后挂载资料或工具内容。右滑可关闭抽屉。

[多项目侧栏](../../docs/产品设计/多项目左侧栏PRD.md)的两级「＋」分别创建项目和项目内的会话。每组首批显示 6 项，后续每次多显示 6 项。根以下不分页。[列表偏好](src/composables/useSidebarLists.ts)和树开合随账号、库在本机保存。展开其他项目只读取目录，展开根时按需读取树结构与子草稿索引。总标题靠左，箭头紧跟文字。文件夹图标表示项目开合状态，项目内会话按字号缩进。侧栏选中行两端为半圆，桌面与抽屉共用[行边距与标题起点](src/style.css)。桌面悬停或键盘聚焦显示行尾操作，触屏常显。根会话与子分支的[长名称](src/components/layout/SidebarTitle.vue)都随剩余空间渐隐，悬停可看全文。右键或点击「…」打开管理菜单。

[useWorkspace](src/composables/useWorkspace.ts) 校验直达链接与归属后再切换对话。项目入口为 `/projects/:projectId`，原分支地址不变。项目和根按服务端返回的顺序展示。浏览、翻批、折叠都不会切换正文或置顶。[目录回归](tests/stores/catalog.test.ts)和[跨项目交互](tests/components/projectSidebar.test.ts)覆盖摘要、导航与首问暂存。

更新前后端后刷新旧标签页。工作台恢复订阅前先确认当前登录会话和个人工作区身份。恢复个人备份后工作区代次变化，页面重新初始化。

## 目录说明

- `src/components/ui/`：`shadcn-vue` 基础原语（仅通过语义化 CSS 变量定制）
- `src/components/{layout,workspace,modals,views}/`：视图与业务组件层（仅依赖 Store 与引擎，不直连通信层）
- `src/stores/`：Pinia 登录状态 `auth` 和六个业务模块（`project`、`tree`、`branch`、`run`、`usage`、`settings`）
- `src/api/`：HTTP 客户端、WS 管理器及可切换 Mock 适配器（`src/api/mock/`）
- `src/engine/`：纯 TypeScript 富文本渲染与选区/锚点高亮引擎（零 Vue/Pinia 依赖）
- [回答右键菜单](src/components/workspace/AnswerBranchMenu.vue)和划词浮条共用[首问页](src/components/workspace/ChildPane.vue)和新建树输入框。双层左侧保留来源。仅划词显示引文。[首问状态](src/composables/useChildDrafts.ts)按回答版本与来源隔离，保存文字、上传或重点，空白离开即清理。回归见[两类入口](tests/components/answerBranches.test.ts)和[草稿生命周期](tests/stores/childDrafts.test.ts)。
- `tests/`：前端单元测试（引擎、Store 协议、核心 UI 规范）

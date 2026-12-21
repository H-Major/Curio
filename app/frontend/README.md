# CurioTree 前端

> 按[账号版设计](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md)接入认证、分权设置、个人工作区及个人连接页面。外部认证必须保留。

基于 Vue 3（Composition API + `<script setup>`）+ TypeScript + Pinia + Vue Router + Tailwind CSS v4 + `shadcn-vue` + Lucide + Vite 构建。

## 快速启动

```bash
cd app/frontend
pnpm install
```

### 1. Mock 模式启动（无需后端，模拟 HTTP 与 WS）

开发服务只监听回环。使用独立浏览器配置，避免把真实资料或密钥输入 Mock。

```bash
pnpm dev
```

Mock 模式内置丰富演示与验证场景：
- 默认项目含多棵树。支持项目和整树操作，Mock 使用浏览器数据和模拟时间。迁移、持久清理、多页面同步和恢复崩溃测试需关闭 Mock 接入隔离后端。
- 7 层递归对话树（含侧栏无限缩进横向滚动与超 4 层折叠面包屑）、重叠锚点角标、历史只读版本及「原文定位失效」降级示例；
- 不同分支预置多档实时余量（正常 `68%`、`< 20%`、`< 10%`、`0%` 及「暂不可用」）；
- 在输入框中输入特定关键词可触发协议边界场景：`[审批]`（工具单次授权与超时）、`[断网]`（`SEARCH_UNAVAILABLE`）、`[断连]`（`CODEX_UNREACHABLE`）、`[模型不可用]`（三项恢复操作）、`[超限]`（`422 INPUT_TOO_LONG`）；在分支首问页输入 `[摘要失败]` 可触发 `202 preparing -> failed (SUMMARY_FAILED)` 并保留草稿。

仅使用 Vite 打印的回环地址。开发服务器不读取公网名单，拒绝公网和局域网 Host、转发头、跨站来源与业务接口。常规开发保留回环 HMR，无后端代理。禁止将开发端口配置为隧道上游。

### 2. 生产构建与后端联调

在独立数据目录和受信任本机 HTTPS 下使用[平台启动脚本](../backend/README.md#一行命令启动前后端)。后端单进程提供页面、HTTP API 和 WebSocket。浏览器只访问同源路径。公网只允许经专用上游，不能映射本机管理入口、Vite 或预览服务。旧 Vite 生产入口与自动更新事件流停用。修改应用后重新构建并重启，失败时无开发入口回退。

手工验证构建时运行 `VITE_USE_MOCK=false pnpm build`。自定义 `--outDir` 使用新空目录。拒绝 Mock、跨源 API 基址和意外文件。[构建清单](productionReceipt.ts)在最终输出目录生成 `curiotree-build.json`，包含版本、Mock 标记和除自身外每个产物的 SHA-256。清单用于同版与完整性检查，构建目录本身须由可信用户控制。

[页面壳](src/App.vue)只经 [auth Store](src/stores/auth.ts) 请求 `GET /api/v1/auth/session`，不从旧设置、项目或其他业务接口取得身份。网络失败时手动重试。身份未确认前不挂载[工作区](src/Workspace.vue)，不读取偏好、启动 WebSocket、订阅版本通知或加载私人数据。

回归运行 `pnpm test tests/components/identityShell.test.ts tests/launcherBundle.test.mjs tests/viteProxy.test.ts`，覆盖匿名直达、重试、开发入口和正式构建。

### 3. 真实后端热更新联调

从仓库根目录按[三端命令](../../README.md#开发联调与演示)启动。Linux 示例为 `./scripts/linux/dev.sh --mode development`。本机访问 `https://curiotree-dev.localhost:8100/`，手机通过[8001 专用隧道](../backend/README.md#开发模式公网联调)访问登记的 HTTPS 域名。开发与生产[先停后启](../../docs/系统设计/专题设计/三种运行模式.md#切换模式)，登录会话按站点校验，原账号和工作区共用，写入和删除会保留。

[模式配置](vite.config.ts)只允许[内部入口](development.mjs)启动真实联调。FastAPI 转发 Vite 模块和 HMR，业务请求与生产共用相对路径及同源 WebSocket。Vue 和样式通常原位更新，整页更新时[等待登录、输入和同步](src/lib/developmentReload.ts)。结果未确认的写入请先核对再手动刷新。本机和已登录的公网页面会连接各自同源的 `/__dev/hmr`，公网登录前仅提供[独立编译的认证页面](developmentAccess.mjs)。配置、依赖、环境或公网登录页改动需完整重启。

`pnpm dev` 固定为 Mock，可与真实联调并行。设置 `VITE_USE_MOCK=false` 不会改变独立 Vite 的模式。

### 迁移浏览器设备偏好

同一浏览器、同一来源升级时，仅初始管理员登录后自动迁入旧外观、输入和布局。最近位置、树展开与全景图按当前库中可见的目标逐项核对。已有偏好保持不变，只有新键写入并读回成功才移除旧键。禁用浏览器存储时本页仍可用，刷新后不会保留修改。

浏览器按协议、主机和端口隔离存储。若旧版仍在本机 HTTP 运行，可在停机升级前手动导出外观、输入和布局。

1. 在使用旧版的浏览器中确认当前页确为自己的旧版本机站点，主机仅允许 `localhost`、`127.0.0.1` 或 `[::1]`。检查仓库内的[导出脚本](../../scripts/legacy-ui-export.js)，通过浏览器开发者工具的代码片段功能运行它。若安全策略禁止运行，跳过此可选步骤。无需放宽策略、恢复旧站或关闭身份保护。
2. 在本机保存 `curiotree-ui.json`。脚本不联网、不修改旧存储，不导出最近项目、树或草稿标识、正文、附件、连接或凭据。不同浏览器和来源需分别处理。
3. 用初始管理员登录新版 HTTPS，在「设置 → 外观 → 导入旧版设备偏好」选择该文件。文件仅在本页校验和读取，保留已有偏好。重新打开工作区使布局生效，确认结果后移除导出文件。

使用 `pnpm test tests/stores/devicePreferences.test.ts` 回归[设备偏好分区](src/lib/devicePreferences.ts)、导入导出、工作区撤权清理和迟到响应。

### 认证与管理客户端

[IdentityClient](src/api/auth.ts)按浏览器标签页创建，先调用 `check()` 获取同源会话。匿名表单和管理写入均使用防伪头，登录后另带当前会话 ID。[管理接口](src/api/admin.ts)以角色、权限和入口筛选操作，写入携带读取时的对象修订或域名原值。退出或换号后丢弃原有管理对象和迟到响应。写入结果不明时重新读取，禁止自动重发。

运行 `pnpm test tests/stores/identity.test.ts` 验证 [§9](../../docs/系统设计/接口设计.md#9-多用户身份与授权) 的请求、授权失效和会话竞态。[合成服务](src/api/mock/identity.ts)只在内存中演示账号状态，一次 `browser()` 对应一台设备，同一返回值可模拟多个标签。它没有真实身份或部署能力，密码强度、限流、数据库事务、DNS 与 Cookie 安全均需以后端和实机验证。

### 登录、设置和跨页恢复

[身份路由](src/router/identity.ts)仅保留合法的项目、分支和草稿目标。登录、注册、恢复及本机初始化用[独立页面](src/components/auth/AccessPage.vue)。修改密码、注销设备和管理操作按[权限矩阵](../../docs/产品设计/多用户管理与身份认证系统PRD.md#3-角色权限矩阵)显示。管理员登录后直接确认操作，改密只填两次新密码。普通用户按需验证当前密码后再确认。发码等请求结果不明时先恢复连接、复核身份、核对记录，丢失的码要先作废。网络错误与退出登录分开提示。

登录页的「忘记密码」始终提供[管理员离线重置指引](../backend/README.md#离线重置唯一管理员密码)。只有开放普通用户访问时，恢复页才显示普通用户的定向恢复码表单。

[会话状态](src/stores/auth.ts)在隐藏、离线、历史恢复和跨标签变更时先遮蔽工作区，同一会话核验成功后保留输入。切号、撤权与换库时清理旧订阅和请求，重新加载首页。浏览器 Web Locks 串行化同源续期，令牌和私人表单不写入设备存储。管理与工作区的失效恢复见[前端设计](../../docs/系统设计/前端架构设计.md#多用户身份与设置)。

用上文同版正式构建，在 Linux 或 WSL2 准备 Chromium、Playwright 1.48.0 与 NSS 的 `certutil` 后运行下列回归。脚本创建临时数据根、浏览器配置与独立证书库，使用回环 HTTPS、WSS、模拟隧道、合成身份与 Fake，不要求真实域名、账号或密码。浏览器视口模拟不能替代真机测试。

```bash
# 从 app/backend 执行
for suite in account_browser management_browser resume_browser connections_browser; do
  PYTHONPATH=src:tests uv run --frozen --with playwright==1.48.0 python "../../tests/$suite.py" || exit 1
done
```

[冷启动验证](../../tests/persistent_browser.py)使用独立 Chromium 用户目录和真实进程退出，覆盖保持登录、一次静默续期、轮换后重启、注销及取消保持登录。[受控切换](../../tests/cutover_browser.py)覆盖保护切换、匿名拒绝、三账号和恢复外层保护。两组的准备、命令和范围见[浏览器记录](../../docs/docs-for-agents/开发日志/2026-12-20-37-受控入口切换演练.md)。

在安装了 Bubblewrap 的 Linux 或 WSL2 上，准备同版 Playwright 的 WebKit 和系统依赖后，从 `app/backend` 运行 `PYTHONPATH=src:tests uv run --frozen --with playwright==1.48.0 python ../../tests/webkit_browser.py`。[WebKit 回归](../../tests/webkit_browser.py)在独立挂载空间校验错误 CA 被拒和临时 CA 受信，复用完整账号流程。检查站内写入的精确 Origin 和 Referer 边界。不要使用忽略证书错误的选项，也不修改主机证书库。

## 一键启动与远程反馈

生产模式以[受信 HTTPS](../backend/README.md#一行命令启动前后端)提供同源构建。代码变更后重启，生产不开放更新通知。

## 端口映射与连接复用

旧 Vite 代理方案已退役。禁止映射本机管理入口、Vite 或 Mock 端口。远程入口须按[部署设计](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口)保持原始 Host 与 HTTPS/WSS。

## Harness 设置

账号版遵循[平级 Harness 契约](../../docs/系统设计/接口设计.md#平级-harness-契约)，请求带 `X-Harness-Contract: 2`。[设置 Store](src/stores/settings.ts) 按服务端注册表顺序展示全部工具。新会话优先沿用上次根首问工具，失效时保留原选择。无记录且仅一项可用时预选该项，多项时等用户选择。首页未选定前只保留文字，侧栏「＋」可复用或打开待选空根。只有首问受理才更新上次工具。首次需要本人确认完整组合。

所有注册程序共用[账号版面板](src/components/settings/AccountHarnessPanel.vue)。管理员调整全局开关并管理程序。打开全局开关时，后端同时为操作者本人启用。前端只提交一次全局变更，再读取个人状态。全局停用保留个人开关。未安装或缺组件时隐藏「检查更新」，具备条件时「一键安装」和「使用已有程序」并列，后者仅供本机管理员。配置完成后点「管理」查看维护详情。所有账号均可在获准范围内启停自己的服务、维护本人连接。停用保留配置和历史，断开清除本人对应的连接与凭据，外部账号不变。

- [个人连接](src/components/settings/connections/PersonalConnections.vue)按后端支持情况显示登录或密钥入口。多连接的名称可留空，确认前按连接方式或提供商显示建议名。需要修复时直接操作，其他维护入口在「管理连接」中。未通过隔离验证的组合保持不可用。旧连接原有的本机限制需逐项确认放开，不能授权其他 CurioTree 账号使用。
- [编辑器](src/components/settings/connections/ConnectionEditor.vue)只接受获批端点 ID。请先核对地址再提交新密钥。切换目标、遮蔽、取消或离开时会清除输入。授权链接仅限[官方入口](src/lib/personal.ts)，在原窗口确认登录结果，五分钟内有效，服务方可缩短有效期。DeepSeek 订阅登录仅支持本机入口。Codex 的「添加连接」可选择订阅或单独计费的 OpenAI API Key，替换和断开不会自动改投旧会话。OpenCode 自定义替换按[个人连接契约](../../docs/系统设计/接口设计.md#93-现有路由收口)说明继承范围及匿名行为。
- Codex 本机订阅登录在最终确认时[预留窗口](src/components/settings/connections/loginWindow.ts)，清除 opener 后由[事务面板](src/components/settings/connections/useSubscription.ts)核验并打开官方链接。面板保留相同的手动链接，轮询不重复弹窗。公网入口和手动设备代码模式不预留窗口。独立 Mock 模拟端口占用，禁止自动打开真实授权页。详见[交互规范](../../docs/系统设计/UI设计规范.md#多用户身份与设置)。
- [模型设置](src/components/settings/connections/PersonalModels.vue)依赖本人当前能力目录。[模型列表](src/components/settings/connections/ModelCatalog.vue)按能力[分组和筛选](src/components/settings/connections/ModelGroups.vue)，支持按名称、原生 ID 和连接搜索，调整展示范围与默认组合、配置档位和验证工具。默认及新增模型全选，隐藏只影响问答和标题。摘要独立按支持范围列出模型。目录可见不代表有余额。验证前需确认可能产生的费用，不使用项目资料。凭据、授权码不进入偏好或设备存储。
- [偏好](src/types/api.ts)按 `harness_preferences[id]` 存储默认组合和隐藏列表。保存带当前设置修订号，冲突重读并保留本次修改，由本人核对后再提交。[程序面板](src/components/settings/ProgramPanel.vue)按组件显示版本和管理方式。按钮与确认框共用[版本文案](src/lib/versions.ts)。无审核包时隐藏「一键安装」，本机管理员仍可选「使用已有程序」。
- 新增适配器时，在[后端注册表](../backend/src/harness_plugins/registry.py)声明受审表单和能力。在仓库根运行 `uv run --frozen --project app/backend python app/frontend/generate_harness_index.py` 同步[客户端索引](src/lib/harnessIndex.json)，加 `--check` 验证。登录地址只取受审索引。页面以服务端裁剪后的能力和操作权限为准。
- 在 `app/frontend` 运行 `pnpm test tests/harnessContract tests/components/accountPrograms.test.ts`。契约测试遍历生成索引，并注入一个测试插件，覆盖设置、使用入口、偏好冲突、权限和安装状态。[账号模拟数据](src/api/mock/accountHarness.ts)只用于隔离测试。
- 运行 `pnpm test tests/stores/personalConnections.test.ts tests/components/{accountPrograms,personalConnections,harnessModels}.test.ts tests/harnessContract`。上文 [connections_browser](../../tests/connections_browser.py) 通过合成授权驱动验证账号、跨设备和页面交互。真实程序、服务商与平台资格须另按 [MU-07](../../docs/技术验证/多用户管理与身份认证系统验证方案.md#场景与断言) 验收。

下述单用户连接组件只用于独立 Mock 与兼容回归，不能作为账号版授权入口。

- 旧 Codex [连接](src/components/modals/CodexConnectionSettings.vue)使用[本机接口](src/types/codex.ts)。旧[模型设置](src/components/modals/CodexModelSettings.vue)也只用于单用户兼容回归。
- [旧 OpenCode 面板](src/components/modals/opencode/OpenCodeSettings.vue)的局域网共享与本机导入已停用。所有用户仅用本人连接，旧连接跨设备按[接入设计](../../docs/系统设计/专题设计/OpenCode接入与设置.md)重新确认。
- [旧 Antigravity](src/components/modals/antigravity/AntigravitySettings.vue)和 [DeepSeek Harness](src/components/modals/dsh/DshSettings.vue)的远程程序与连接共管已退役。[单用户版本组件](src/components/modals/ProgramVersions.vue)不提供账号版操作授权。

## 安全设置

[用户管理](src/components/settings/UserManagement.vue)与[安全](src/components/settings/PolicyPanel.vue)提供普通访问和沙箱互锁提示与跳转，只供管理员使用。[公网访问](src/components/settings/PublicAccess.vue)仅限本机管理员。[我的账号](src/components/settings/MyAccount.vue)列出本人会话。设置入口按[服务端权限](src/components/modals/SettingsModal.vue)筛选，保存前校验对象修订，冲突后重读。所有资源的权限和归属仍由后端判定。

## 校验与构建命令

日常从仓库根目录[按改动选测](../../CONTRIBUTING.md#验证与检查)。在前端目录可直接运行 `pnpm test tests/components/appearance.test.ts`。按行为选择[外观与品牌](tests/components/appearance.test.ts)、[使用量](tests/components/usage.test.ts)、[工作区](tests/components/uiCompliance.test.ts)、[旧版设置](tests/components/legacySettings.test.ts)或[账号连接](tests/components/personalConnections.test.ts)。[单用户 Mock 共用场景](tests/legacyHarness.ts)由 Antigravity 和 dsh 组件测试分别调用，账号版继续使用[插件契约](tests/harnessContract/account.test.ts)。

```bash
pnpm typecheck   # Vue + TypeScript 类型检查
pnpm lint        # ESLint 检查
pnpm test        # Vitest 单元测试与组件/Store 集成测试
pnpm build       # 生产构建（输出至 dist/）
```

## 项目导航

登录后根地址 `/` 显示[新会话首页](../../docs/产品设计/项目与多树管理PRD.md#新会话首页)，只恢复最近有效项目。发送首问或添加资料时才新建或复用会话。刷新分支或草稿的具体地址仍打开对应内容。首页、侧栏新建时的等待页、空会话和子分支首问共用[居中布局](src/components/workspace/FirstQuestionLayout.vue)。首问进入消息流后，同一输入框回到底部。

[useWorkspace](src/composables/useWorkspace.ts) 校验直达链接与归属后再切换对话。项目入口为 `/projects/:projectId`，保留原分支地址。`project` 按库保存访问位置，管理目录版本、归档和撤销。`tree` 按 ID 合并拓扑请求，展开只取节点结构。侧栏只允许一个根节点展开，跨树导航自动收起原根，后代开合状态独立保留。[NodeMenu](src/components/layout/NodeMenu.vue) 提供根操作。[useProjectSort](src/composables/useProjectSort.ts) 处理项目菜单中的上移和下移。右键项目行与点击「…」共用同一菜单。根节点按服务端返回的最近使用顺序展示，收到目录变更后刷新。协议回归见 [catalog.test.ts](tests/stores/catalog.test.ts)。

更新前后端后刷新旧标签页。账号版恢复订阅前先确认当前登录会话和个人工作区身份。恢复个人备份后工作区代次变化，页面重新初始化。

## 目录说明

- `src/components/ui/`：`shadcn-vue` 基础原语（仅通过语义化 CSS 变量定制）
- `src/components/{layout,workspace,modals,views}/`：视图与业务组件层（仅依赖 Store 与引擎，不直连通信层）
- `src/stores/`：Pinia 登录状态 `auth` 和六个业务模块（`project`、`tree`、`branch`、`run`、`usage`、`settings`）
- `src/api/`：HTTP 客户端、WS 管理器及可切换 Mock 适配器（`src/api/mock/`）
- `src/engine/`：纯 TypeScript 富文本渲染与选区/锚点高亮引擎（零 Vue/Pinia 依赖）
- [回答右键菜单](src/components/workspace/AnswerBranchMenu.vue)和划词浮条共用[首问页](src/components/workspace/ChildPane.vue)和新建树输入框。双层左侧保留来源。仅划词显示引文。[首问状态](src/composables/useChildDrafts.ts)按回答版本与来源隔离，保存文字、上传或重点，空白离开即清理。回归见[两类入口](tests/components/answerBranches.test.ts)和[草稿生命周期](tests/stores/childDrafts.test.ts)。
- `tests/`：前端单元测试（引擎、Store 协议、核心 UI 规范）

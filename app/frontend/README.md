# CurioTree 前端

> 这里的启动和权限说明对应现行单用户实现。[账号版设计](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md)尚未实施，开发时按其入口与授权约束替换旧流程。

基于 Vue 3（Composition API + `<script setup>`）+ TypeScript + Pinia + Vue Router + Tailwind CSS v4 + `shadcn-vue` + Lucide + Vite 构建。

## 快速启动

```bash
cd app/frontend
pnpm install
```

### 1. Mock 模式启动（无需后端，模拟 HTTP 与 WS）

复制 `.env.example` 为 `.env.local`（默认 `VITE_USE_MOCK=true`），或直接在命令中注入环境变量：

```bash
VITE_USE_MOCK=true pnpm dev
```

Mock 模式内置丰富演示与验证场景：
- 默认项目含多棵树。支持项目和整树操作，Mock 使用浏览器数据和模拟时间。迁移、持久清理、多页面同步和恢复崩溃测试需关闭 Mock 接入隔离后端。
- 7 层递归对话树（含侧栏无限缩进横向滚动与超 4 层折叠面包屑）、重叠锚点角标、历史只读版本及「原文定位失效」降级示例；
- 不同分支预置多档实时余量（正常 `68%`、`< 20%`、`< 10%`、`0%` 及「暂不可用」）；
- 在输入框中输入特定关键词可触发协议边界场景：`[审批]`（工具单次授权与超时）、`[断网]`（`SEARCH_UNAVAILABLE`）、`[断连]`（`CODEX_UNREACHABLE`）、`[模型不可用]`（三项恢复操作）、`[超限]`（`422 INPUT_TOO_LONG`）；在分支首问页输入 `[摘要失败]` 可触发 `202 preparing -> failed (SUMMARY_FAILED)` 并保留草稿。

### 2. 对接真实本地后端

```bash
VITE_USE_MOCK=false pnpm dev
```

开发模式下 Vite 默认监听 `5173`（可通过 `CURIOTREE_FRONTEND_PORT` 覆盖），并将 `/api` 与 `/api/v1/ws` 代理至 `127.0.0.1:${CURIOTREE_PORT:-8000}`（也可通过 `VITE_API_BASE_URL` 自定义基址）。

根目录一键启动器会自动探测可用前后端端口并注入环境变量（默认 `8000` / `5173`，被占用时自动顺延），使用浏览器当前地址建立同源 HTTP 和 WebSocket 连接。局域网设备可打开启动时打印的 Network 地址。单独运行 `pnpm dev` 使用 Vite 的本机监听配置。

### 一键启动与远程反馈

[启动器](dev-server.mjs)默认准备真实后端模式的页面。首次启动或输入变更后在独立进程构建，按[输入指纹与清单](launcherBundle.mjs)复用 `app/dist/frontend/` 下的完整版本。入口重新验证，带指纹资源可长缓存。独立的 `pnpm dev` 与 `pnpm build` 继续用于开发和常规构建。

- 启动器运行期间监听 `src/`、`public/` 和 `index.html`。连续保存合并处理。构建期间仍可使用旧页面和同源代理。构建失败查看前端日志，修复保存后自动重试。启动器自身、构建配置、依赖和环境变更需要重启。
- 新资源通过校验后，可见页面收到同源版本通知，自动重新加载当前网址。后台标签页在切回时核对。输入法组合、未同步草稿、上传、待确认发送、可见回答生成和设置或弹窗操作结束后再刷新。已保存的草稿按原规则恢复。
- 反向代理应允许 `GET /__curiotree/updates` 的事件流及时转发，禁用该路径的缓存和响应缓冲。通知只包含版本标识，沿用前端端口和域名校验。详见[运行中更新](../../docs/系统设计/专题设计/远程访问延迟反馈.md#运行中更新)。

Windows 启动脚本先用 `--prepare` 完成构建准备，再以 `--prepared` 复检并启动，避免把首次构建时间计入监听探测。启动时缺少可用构建，服务暂用同一域名检查和代理保护下的开发入口，后台构建成功后自动切回。排查使用 `pnpm test tests/launcherBundle.test.mjs tests/launcherUpdates.test.ts tests/viteProxy.test.ts`。

[延迟反馈](../../docs/系统设计/专题设计/远程访问延迟反馈.md)按操作耗时显示，无需开关。导航和新建在本地立即响应，未绑定的文字及未确认的请求只保留在当前页面。发送结果未知时先核对，用户明确选择后才能用原请求重试。复现导航、草稿、发送和流式场景可运行 `pnpm test Latency`。

### 公网域名

一键启动与 `pnpm dev` 使用[同一个插件](vitePublicDomains.ts)。公网请求在 Vite 缓存和 WebSocket 升级之前匹配[精确名单](https://vite.dev/config/server-options.html#server-allowedhosts)。只在有公网热更新连接或版本订阅时监听名单变更。转发时保留公网 Host，回环隧道也设为远端。启用真实后端并保持 `VITE_API_BASE_URL` 为空，浏览器自动使用同源 API 和 WSS。手动指定 `CURIOTREE_DATA` 时前后端应使用同一绝对路径，放在 Web 根目录外。Mock 模式仅在内存中演示编辑，不修改主机配置。

本机入口见[公网域名面板](src/components/modals/PublicDomainSettings.vue)。回归使用 `pnpm test tests/components/publicDomains.test.ts tests/viteProxy.test.ts`。

### 端口映射与连接复用

UU 等工具只需转发前端端口，保持两端端口相同。[启动器](dev-server.mjs)和 `pnpm dev` 共用 [Vite 配置](vite.config.ts)。普通 `/api` 响应按 [RFC 9110 §7.6.1](https://www.rfc-editor.org/rfc/rfc9110.html#section-7.6.1) 去掉上游逐跳头和 `Connection` 点名的字段，再流式转发。Node 按客户端请求决定能否复用连接，开发服务器的 [HTTP 空闲超时](https://nodejs.org/api/http.html#serverkeepalivetimeout)设为 60 秒。`/api/v1/ws` 独立处理协议升级。原有会话 Cookie、Origin 和来源检查保持不变。

在 Linux 客户端一次运行以下命令，两个接口应依次输出 `200 new=1` 和 `200 new=0`。第二个 0 表示复用了前一条 TCP 连接。浏览器打开页面后，侧栏应显示「在线」。[回归测试](tests/viteProxy.test.ts)可用 `pnpm test tests/viteProxy.test.ts` 单独运行。

```bash
curl --noproxy '*' --http1.1 -sS --max-time 15 -w '%{http_code} new=%{num_connects}\n' \
  -o /dev/null http://127.0.0.1:5173/api/v1/projects \
  -o /dev/null http://127.0.0.1:5173/api/v1/capabilities
```

## Codex 设置

「设置 → Harness 设置 → Codex」同页展示[连接](src/components/modals/CodexConnectionSettings.vue)和[模型](src/components/modals/CodexModelSettings.vue)。前者与 OpenCode 连接区统一布局与视觉风格，共用单色官方图标[HarnessIcon](src/components/modals/HarnessIcon.vue)，通过[本机接口](src/types/codex.ts)管理已验证程序、ACP 连接组件和登录。程序路径仅保存在当前本机表单与后端本机偏好中。[连接区](src/composables/useCodexConnection.ts)只在可见时查询状态，[下载进度](src/components/modals/ProgramProgress.vue)按实际字节更新。后者管理默认组合及模型展示范围。「模型与搜索」中的快捷入口定位到模型区。没有可用服务时，空白会话提供各 Harness 的连接入口。参见[专项测试](tests/components/codexConnection.test.ts)。

## OpenCode 设置

「设置 → Harness 设置 → OpenCode」同页展示连接、提供商和模型。[独立面板](src/components/modals/opencode/OpenCodeSettings.vue)按需加载，三个分区共享程序路径和检测进度，连接区与 Codex 共用单色官方图标[HarnessIcon](src/components/modals/HarnessIcon.vue)。[提供商](src/components/modals/opencode/ProviderSettings.vue)分别控制启停和局域网授权。[本机导入弹窗](src/components/modals/opencode/LocalProviderDialog.vue)按需读取候选项，只提交所选标识。手动输入的密码仅在本机表单提交时传给[专用接口](src/types/opencode.ts)。[模型目录](src/components/modals/opencode/ModelCatalog.vue)从完整能力中按提供商分组，各 OpenCode 模型选择器统一读取 `settings.modelsFor('opencode')`。Mock 只模拟状态，调试时勿填真实凭据。详见[接入设计](../../docs/系统设计/专题设计/OpenCode接入与设置.md)。

## Antigravity 设置

[独立面板](src/components/modals/antigravity/AntigravitySettings.vue)同页展示连接和模型两个分区。[程序与连接](src/types/antigravity.ts)和 [DeepSeek Harness](src/types/dsh.ts) 均可从任意工作台设备管理。服务电脑负责程序检测和配置导入。远端沙箱暂停时，`paused_models` 仅用于模型偏好，不加入问答能力。见[远端组件测试](tests/components/remoteHarnessManagement.test.ts)。提交或离开表单会清空密钥。切换模型时保留服务端给出的连接标识，各选择器统一读取 `settings.modelsFor('antigravity')`。在模型区验证工具前须确认会发一次样例。Mock 只供测试，勿输入真实凭据。见[组件测试](tests/components/antigravity.test.ts)。

## 程序版本

四个内置 Harness 的连接区共用[版本区](src/components/modals/ProgramVersions.vue)和[任务类型](src/types/versions.ts)。打开有管理权限的 Harness 页时通知后端检查版本，轮询仅取状态。首次安装失败可按后端返回的原因和尝试记录展示备用版。更新和恢复仅提交当前按钮绑定的操作标识。外部 Codex 配合应用内安装的 ACP 时，在高级设置管理组件。见[组件测试](tests/components/programVersions.test.ts)。

## 安全设置

[SecuritySettings](src/components/modals/SecuritySettings.vue) 位于「Harness 设置」与「局域网访问」之间。本机按需读取[安全状态](src/types/sandbox.ts)，保存「自动 / 关闭」及下载线路，关闭面板停止轮询。局域网端只显示管理位置。能力变动通过 `capabilities.changed` 通知，使用服务端按来源返回的 `available` 更新模型和额度。切换沙箱不改变原有授权、勾选和默认模型。组件回归见 [security.test.ts](tests/components/security.test.ts)。

## 校验与构建命令

```bash
pnpm typecheck   # Vue + TypeScript 类型检查
pnpm lint        # ESLint 检查
pnpm test        # Vitest 单元测试与组件/Store 集成测试
pnpm build       # 生产构建（输出至 dist/）
```

## 项目导航

根地址 `/` 始终显示[新会话首页](../../docs/产品设计/项目与多树管理PRD.md#新会话首页)，只恢复最近有效项目。发送首问或添加资料时才新建或复用会话。刷新分支或草稿的具体地址仍打开对应内容。首页、侧栏新建时的等待页、空会话和子分支首问共用[居中布局](src/components/workspace/FirstQuestionLayout.vue)。首问进入消息流后，同一输入框回到底部。

[useWorkspace](src/composables/useWorkspace.ts) 校验直达链接与归属后再切换对话。项目入口为 `/projects/:projectId`，保留原分支地址。`project` 按库保存访问位置，管理目录版本、归档和撤销。`tree` 按 ID 合并拓扑请求，展开只取节点结构。侧栏只允许一个根节点展开，跨树导航自动收起原根，后代开合状态独立保留。[NodeMenu](src/components/layout/NodeMenu.vue) 提供根操作。[useProjectSort](src/composables/useProjectSort.ts) 处理项目菜单中的上移和下移。右键项目行与点击「…」共用同一菜单。根节点按服务端返回的最近使用顺序展示，收到目录变更后刷新。协议回归见 [catalog.test.ts](tests/stores/catalog.test.ts)。

更新前后端后刷新旧标签页。断线后先通过项目列表重新取得本机会话并校验库身份，再恢复 WebSocket 订阅。整库恢复会改变库身份，页面重新初始化。

## 目录说明

- `src/components/ui/`：`shadcn-vue` 基础原语（仅通过语义化 CSS 变量定制）
- `src/components/{layout,workspace,modals,views}/`：视图与业务组件层（仅依赖 Store 与引擎，不直连通信层）
- `src/stores/`：Pinia 六个模块（`project`、`tree`、`branch`、`run`、`usage`、`settings`）
- `src/api/`：HTTP 客户端、WS 管理器及可切换 Mock 适配器（`src/api/mock/`）
- `src/engine/`：纯 TypeScript 富文本渲染与选区/锚点高亮引擎（零 Vue/Pinia 依赖）
- [回答右键菜单](src/components/workspace/AnswerBranchMenu.vue)和划词浮条共用[首问页](src/components/workspace/ChildPane.vue)和新建树输入框。双层左侧保留来源。仅划词显示引文。[首问状态](src/composables/useChildDrafts.ts)按回答版本与来源隔离，保存文字、上传或重点，空白离开即清理。回归见[两类入口](tests/components/answerBranches.test.ts)和[草稿生命周期](tests/stores/childDrafts.test.ts)。
- `tests/`：前端单元测试（引擎、Store 协议、核心 UI 规范）

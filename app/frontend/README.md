# CurioTree 前端

> 正在按[账号版设计](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md)分阶段实施。M0 构建提供匿名外壳，登录和工作区联调在 M4 接入。外部认证必须保留。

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

在独立数据目录和受信任本机 HTTPS 下使用[平台启动脚本](../backend/README.md#一行命令启动前后端)。后端单进程提供页面、HTTP API 和 WebSocket。浏览器只访问同源路径。公网只允许经专用上游，不能映射本机、开发或预览服务。旧 Vite 生产入口与自动更新事件流停用。修改应用后重新构建并重启，失败时无开发入口回退。

手工验证构建时运行 `VITE_USE_MOCK=false pnpm build`。自定义 `--outDir` 使用新空目录。拒绝 Mock、跨源 API 基址和意外文件。[构建清单](productionReceipt.ts)在最终输出目录生成 `curiotree-build.json`，包含版本、Mock 标记和除自身外每个产物的 SHA-256。清单用于同版与完整性检查，构建目录本身须由可信用户控制。

[页面壳](src/App.vue)只经 [auth Store](src/stores/auth.ts) 请求 `GET /api/v1/auth/session`，不从旧设置、项目或其他业务接口取得身份。网络失败时手动重试。身份未确认前不挂载[工作区](src/Workspace.vue)，不读取偏好、启动 WebSocket、订阅版本通知或加载私人数据。

回归运行 `pnpm test tests/components/identityShell.test.ts tests/launcherBundle.test.mjs tests/viteProxy.test.ts`，覆盖匿名直达、重试、开发入口和正式构建。

### 认证与管理客户端

[IdentityClient](src/api/auth.ts)按浏览器标签页创建，先调用 `check()` 获取同源会话。匿名表单和管理写入均使用防伪头，登录后另带当前会话 ID。[管理接口](src/api/admin.ts)以角色、权限和入口筛选操作，写入携带读取时的对象修订或域名原值。退出或换号后丢弃原有管理对象和迟到响应。写入结果不明时重新读取，禁止自动重发。

运行 `pnpm test tests/stores/identity.test.ts` 验证 [§9](../../docs/系统设计/接口设计.md#9-多用户身份与授权) 的请求、授权失效和会话竞态。[合成服务](src/api/mock/identity.ts)只在内存中演示账号状态，一次 `browser()` 对应一台设备，同一返回值可模拟多个标签。它没有真实身份或部署能力，密码强度、限流、数据库事务、DNS 与 Cookie 安全均需以后端和实机验证。

以下工作台功能在 M1 仍可用独立 Mock 验证。旧设置中的主机和远程权限以[新权限矩阵](../../docs/产品设计/多用户管理与身份认证系统PRD.md#3-角色权限矩阵)为准。

## 一键启动与远程反馈

账号版启动器以[受信 HTTPS](../backend/README.md#一行命令启动前后端)提供同源构建。代码变更后重启，生产不开放更新通知。

## 端口映射与连接复用

旧 Vite 代理方案已退役。禁止映射本机或开发端口。远程入口须按[部署设计](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口)保持原始 Host 与 HTTPS/WSS。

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

更新前后端后刷新旧标签页。账号版恢复订阅前先确认当前登录会话和个人工作区身份。恢复个人备份后工作区代次变化，页面重新初始化。

## 目录说明

- `src/components/ui/`：`shadcn-vue` 基础原语（仅通过语义化 CSS 变量定制）
- `src/components/{layout,workspace,modals,views}/`：视图与业务组件层（仅依赖 Store 与引擎，不直连通信层）
- `src/stores/`：Pinia 登录状态 `auth` 和六个业务模块（`project`、`tree`、`branch`、`run`、`usage`、`settings`）
- `src/api/`：HTTP 客户端、WS 管理器及可切换 Mock 适配器（`src/api/mock/`）
- `src/engine/`：纯 TypeScript 富文本渲染与选区/锚点高亮引擎（零 Vue/Pinia 依赖）
- [回答右键菜单](src/components/workspace/AnswerBranchMenu.vue)和划词浮条共用[首问页](src/components/workspace/ChildPane.vue)和新建树输入框。双层左侧保留来源。仅划词显示引文。[首问状态](src/composables/useChildDrafts.ts)按回答版本与来源隔离，保存文字、上传或重点，空白离开即清理。回归见[两类入口](tests/components/answerBranches.test.ts)和[草稿生命周期](tests/stores/childDrafts.test.ts)。
- `tests/`：前端单元测试（引擎、Store 协议、核心 UI 规范）

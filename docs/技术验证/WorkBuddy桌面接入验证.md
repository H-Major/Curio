# WorkBuddy CN 与 WorkBuddy Code CN 桌面接入验证

2026-12-31 · Windows x64 · 首轮 Curio 基线 `c8b2ba2f`，普通版复验基线 `1a6f9e28`。从 WSL 调度原生 Windows 进程。两款桌面程序均在运行，使用各自安装包内的 Electron 和 SDK，未另装 CLI。前期验证与[Code CN 接入结果](#code-cn-接入结果)分列。

## 结论与范围

| 检查 | WorkBuddy CN | WorkBuddy Code CN |
| --- | --- | --- |
| 安装和版本 | 5.13.2，内置 CLI 2.185.0，`@genie/agent-harness` 0.2.0-beta.16 | 5.1.1，编辑器版本 1.122.1，`@tencent-ai/agent-harness` 0.2.0-snapshot-714220af… |
| 空配置 SDK | 建会通过，21 个模型选项，8 个思考选项 | 同样通过 |
| 默认受管登录 | `authenticated: false` | `state: unauthenticated` |
| 桌面产品和本机授权 | 双端登录后复验，两种独立 SDK 配置均未识别普通版登录 | 已识别 IDE CN 本机授权，确认账号和产品 |
| 真实问答 | 普通版桌面 UI 使用 `hy4.1-flash` 成功。独立 SDK 未获身份，未发送 | `hy4.1-flash` 一问成功，收到正文、用量与成功终态 |

空配置下两端都能将 `default-model` 改为 `fast-model`，并将 `thought_level` 改为 `low`。两次修改均查到对应回执。未登录也能返回这些值。Code CN 登录后也有 21 个模型选项，但默认值变为 `auto`，出现具体模型 ID。不要用目录长度、会话创建成功或相同 SDK 名字判断身份、产品和可计费能力。

## 程序入口

Windows 卸载登记和正在运行的程序可交叉核实安装位置。启动器、WorkBuddy 版本目录主程序与 Code CN 主程序的 Authenticode 均为有效腾讯签名。本次未验证整组文件的受管副本和替换检测。

| 产品 | 相对入口和本次观察 |
| --- | --- |
| WorkBuddy CN | 从安装根的 `versions/<版本>/WorkBuddy-app.exe` 启动，SDK 入口为同版本 `resources/app.asar/node_modules/@genie/agent-harness/lib/public.js`。仅加载解包目录缺少 `ws`，SDK 的独立启动器还会寻找未随包提供的原生组件。精简 CLI 能查版本，直接用 `--acp` 未收到握手回包。 |
| WorkBuddy Code CN | 从安装根的 `WorkBuddy Code CN.exe` 启动，SDK 位于 `resources/app/extensions/genie/harness/node_modules/@tencent-ai/agent-harness/lib/public.js`。产品版本取 IDE 的 `genieVersion`。另有 [IDE 公开的会话接入](https://www.codebuddy.cn/docs/ide/release-notes/release-notes) 和独立 Harness 的 stdio 入口，三种方式要分别取证。 |

本次让每个签名主程序在自己的子进程中以 `ELECTRON_RUN_AS_NODE=1` 加载同包 SDK。未接管桌面现有会话。Code CN 的 `agent-harness --acp-version v1 --strict-mcp-config` 用空客户端能力初始化返回 `-32602`。声明表单和 URL 交互后可以建会。v1 的 `authMethods` 为空，不能据此判断登录。见[官方 ACP 说明](https://www.codebuddy.cn/docs/cli/acp)。发布版需要在代理内实现相应处理或明确拒绝交互，不能只为通过握手虚报能力。

## 本机登录与产品

独立 SDK 探测采用受管认证（managed），由厂商组件管理授权。SDK 未指定 Product 时默认使用独立 CodeBuddy 产品及其登录范围。不能用另一款应用的账号补缺。仅核对来源标记和 SDK 状态，不打开、输出或复制凭据内容。终止临时连接用 `client.close()` 和 `harness.close()`，不调用退出账号。

### WorkBuddy Code CN

1. 用同版 IDE 生成的 `resolved` Product，校验 schema、版本、SaaS 部署、CN 服务地址、认证 ID 和解析后的发行范围 `codebuddycn`。安装包模板里的 `uriScheme` 是占位值。以随包 `ide-cli/harness-runtime.mjs` 和 `ide-cli/shared-auth.mjs` 的产品校验与来源选择规则为准，不能按时间单独挑最新文件。
2. 在专用子进程启动时，由受控启动器把该作用域的已有本机来源通过 SDK 支持的 `CODEBUDDY_AUTH_FILE_PATH` 指定给 managed 模式。本次使用临时 `configDir`，未注入 Key 或令牌。未证明它是唯一可行的配置。实际接入由宿主推导和核验来源，前端和项目参数不得指定路径。发现退出标记先停止。
3. `createHarness` 接收同产品的 `host` 和 `productConfig`，`createClient` 使用 `account.mode=managed`。连接后 `auth.status()` 返回已认证，`account.read()` 有非空 ID，`product.read()` 为 ready、CodeBuddy 5.1.1、SaaS。本次 CN 环境枚举为 `internal`，仅按该版产品定义解释。选择模型后再次核对账号一致。
4. 同版 SDK 的 `docs/product.md`、`docs/authentication-guide.md`、`docs/acp-v1-air-managed-auth.md` 分别说明产品、账号及启动配置。真实测试在 IDE 运行时完成，尚未证明退出 IDE 后产品快照的可获得性、续期、切号及撤权行为。

### WorkBuddy CN

首轮测试中，5.13.2 的桌面产品认证类型为 `account-scoped-external-link`。使用随包桌面产品配置构造的样本和对应 SDK 受管来源，状态仍为 `authenticated: false`。样本显式指定了 `external`，未验证这与当前桌面解析结果一致。另测桌面配置目录也未取得登录。之后再检时出现退出标记，未执行后续请求。没有调用登出，无法据此判定标记成因或断言所有版本都无法复用。

复核同版 `app.asar` 的 `main/server.js`，`workbuddy-daemon` 创建客户端时将 `account.mode` 和 `product.mode` 均设为 `external`，由宿主提供账号和产品。这里的 `external` 指管理方式，与产品的 `networkEnvironment` 相互独立。单独加载同一个 SDK 不会自动取得该宿主的授权。正式接入还需验证厂商支持的授权交接。另有[开放平台本地助理 API](https://open.workbuddy.cn/docs/openapi)，需要第三方应用与 OAuth 授权，不能据此宣称可以直接沿用桌面登录。

### 普通版复验与退出排查

2026-12-31，以下时间均为 UTC+8，桌面日志的 UTC 时间已换算。首轮之后本人确认两个客户端均已重新登录。只对普通版启动独立 SDK，未另启 Code SDK。观察程序仅核对两端的登录标记变化与认证事件。

| 时间 | 操作与观察 |
| --- | --- |
| 13:43～13:46 | 普通版报告已登录并上线，Code CN 也报告已认证。两端无退出标记。 |
| 13:46:22～13:46:35 | 使用普通版同包 SDK、临时 `configDir` 与受管来源。根据随包产品的 `internalDomain` 核对 CN 地址，修正首轮样本为 `networkEnvironment=internal`。依次导入、创建、连接、调用 `auth.status()` 和 `account.read()`，返回 `authenticated: false`、`unauthenticated`，无账号 ID。关闭客户端及 Harness。 |
| 13:47 | Code CN 自身再次报告已认证。 |
| 13:48:41～13:48:54 | 在普通版桌面空白新任务中只发一次合成问题，要求不用工具、只返回 216 加 127 的结果。界面显示 Hy4.1 flash、回答 `343`、完成 12 秒、消耗 0。运行日志确认 `hy4.1-flash` 和任务完成。此项只证明桌面本身可用，不计作独立 SDK 推理。 |
| 13:50:18～13:50:31 | 保持同一 CN 产品配置，改用普通版原生配置目录，不指定来源路径。依次检查同样的两个接口，结果仍为未登录。两次均未通过 SDK 发送推理请求，未调用登出。 |

截至 13:52:31，距首次 SDK 启动约 6 分钟、第二次关闭约 2 分钟。两端登录来源的修改时间均未改变，未观察到新退出标记或认证失效事件。此次没有复现启动、查状态或关闭 SDK 导致的掉线。没有覆盖独立 SDK 获得有效授权后推理或续期的并发行为，无法排除其他时机的冲突。

首轮的 `401 / invalid_token / session expired` 说明当时的授权已失效，不能确定由哪个动作引起。同一时间的 `refresh failed` 来自扩展目录 `ExtensionCatalog`，与账号续期无直接对应。复验时渲染日志里的数字 401 是 `windowElapsedMs` 耗时，不能按 HTTP 状态计数。

## 一次真实问答

Code CN 在临时空工作目录中新建独立会话，禁用用户和项目设置来源，仅允许显式 MCP，未传入服务器，表单、URL 和审批请求均配置为取消。合成问题要求不使用工具，只返回 271 加 146 的数字结果。只发送一次。

| 阶段 | 本次证据 |
| --- | --- |
| 选择 | 从 `session.new` 的 `configOptions` 取 `model`，通过 `session.setConfigOption` 指定 `type=id`、`value=hy4.1-flash` 并核对 `currentValue`。证明 SDK 选择，未独立核实供应商内部路由。 |
| 受理 | 先订阅 `session/update`，再提交带唯一 `idempotencyKey` 的 `session.prompt`，收到 `messageId`。 |
| 正文 | 首个正文片段约 3.0 秒，收到一次片段和一次完整消息，结果为 `417`。另有思考事件，无工具调用。 |
| 结束 | 约 3.2 秒收到 `state_update` 的 `idle / end_turn`，关联请求 ID 与受理回执一致。收到用量、跟踪标记和费用，最终观测为 0 credits。仅为该次 SDK 回执，未核账，不能推广为免费。 |

复验按同包 `docs/acp-v2.md` 和 [代理终态映射](../系统设计/专题设计/ACP协议代理.md#异步问答与终态)记录。一次真实成功不能覆盖中途停止、错误终态、重连、附件、原生工具、其他模型、平台和版本。未运行 Curio 构建、应用集成或正式版本验收。

## Code CN 接入结果

2026-12-31 · [任务记录](../docs-for-agents/开发日志/2026-12-31-38-WorkBuddyCodeCN接入.md)。仅注册 [WorkBuddy Code CN](../../app/backend/src/harness_plugins/workbuddy_code_cn/spec.py)，ID 为 `workbuddy-code-cn`。普通 WorkBuddy 没有注册，也不作为备用账号。可参考[官方安装说明](https://www.codebuddy.cn/docs/ide/Getting-Started/Installation)和[官方 ACP 文档](https://www.codebuddy.cn/docs/cli/acp)。

### 接入方式

1. 在运行后端的同一系统、同一用户下安装并登录 Code CN。沿用[程序发现及自动启用](../系统设计/专题设计/Harness自动接入与依赖托管.md#桌面端程序来源)。未发现时在程序面板选择安装目录，macOS 选应用包。程序校验和账号有效性分别判定，明确停用不自动重开。
2. [安装识别与副本](../../app/backend/src/harness_plugins/workbuddy_code_cn/desktop.py)核对 `buddycn`、`codebuddycn`、`genieVersion` 及扩展内的 `@tencent-ai/agent-harness`。把产品基线、运行所需的 Node 包文件和 Curio 桥接脚本纳入同一摘要。用 Curio 的 Node 执行该副本，离线版本探测只加载 SDK。无需启动 GUI 或在系统安装独立 CLI。IDE 自身维护安装包，Curio 不发布它。
3. [原生来源](../../app/backend/src/harness_plugins/workbuddy_code_cn/account.py)仅取 CN 作用域。IDE 必须已生成匹配版本及构建提交的 resolved 产品快照。用户目录中的产品信息仅用于目录相关字段，服务地址、认证参数、工具和指令由导入的产品基线决定。未匹配时先打开对应版本 IDE，再重新扫描。独立登录、Key、手动复制、切到其他发行版均不在本次范围。
4. [驱动](../../app/backend/src/isolation/workbuddy_code_cn/__init__.py)通过受管 ACP 代理和 [SDK 子进程](../../app/backend/src/harness_plugins/workbuddy_code_cn/bridge.mjs)执行。SDK 自行使用登录状态。为附件读取工具声明 `type: "stdio"`，符合内置 SDK 的建会协议。发送前复核账号摘要、程序、会话模式和实际选择。目录使用会话回执，思考强度优先使用各模型自己的显式档位。每轮独立创建会话，历史由 Curio 重建，取消时先请求 SDK 停止再回收进程树。只开放本次授权的附件读取入口，未开放通用命令、搜索、委托、项目开发和原生 Fork。

### 分项证据

| 条件 | 已验证 | 保留项 |
| --- | --- | --- |
| Windows x64，IDE 5.1.1 | 在临时实例目录使用 Curio 的 Node 22.22.2、签名检查、SDK 私有副本和 ACP 代理。识别本机授权和 21 个选项。以 `hy4.1-flash` 询问 517 加 235，约 3.5 秒返回 `752`，一段正文与完整事件去重，收到用量和 `end_turn`。此前另一次调用在提交后遇到协议解析失败，未确认结果，未重放。 | 初次复制数千个文件较慢，本机约 67 秒完成捕获，重验原件及副本约 10 秒。未对已安装的 Curio 成品做替换或整包验收。 |
| 本地受控样本 | [三端路径、目录与会话](../../app/backend/tests/test_workbuddy_code_cn.py)覆盖安装目录、自动启用、本机同步、模型和档位、HTTP 首问、流式去重、取消、错误终态、换号及退出标记。设置页验证本机刷新和隐藏无效操作。 | macOS ARM64 见[真机复验](#macos-arm64-复验)。Linux x64 使用布局样本。Windows 取消、附件、换号与续期未用真实账号验收。 |
| 发布与资格 | [插件契约](Harness插件契约测试方案.md#桌面-sdk-补充样本)按桌面安装来源独立验证。推荐包审核标记为不支持。 | 无独立推荐包，无新增签名执行资格。开启强制验收的实例仍受原资格约束。 |

**登录观察**　Code CN 问答完成后，另一款桌面应用曾记录 401、会话过期及退出。没有调用登出。未确定与本次请求的因果关系，也未证实跨产品并发登录稳定。此后只用受控样本验证，不能依此判断厂商账号策略。

### 最小复验

在仓库根目录运行以下命令。使用临时安装、合成账号及模拟 SDK，不访问真实模型。真实验证另用本人授权的 Code CN 账号，记录版本、实际模型、重复事件与停止原因，结果未知的提问不得重放。

```bash
uv run --frozen --project app/backend pytest -q app/backend/tests/test_workbuddy_code_cn.py
pnpm --dir app/frontend exec vitest run tests/components/personalConnections.test.ts -t workbuddy-code-cn
```

### macOS ARM64 复验

2026-12-31 · WorkBuddy Code CN 5.1.1 · Curio 隔离实例 · [任务记录](../docs-for-agents/开发日志/2026-12-31-78-macOS真机缺陷修复.md)。

基线 `116a8a5e` 已同步真实账号及 19 个模型。发送时附件 MCP 描述缺少 `type: "stdio"`，SDK 在 `session.new` 拒绝参数。初验中，只在临时实例补齐该字段后，用 `hy4.1-flash` 得到 `443` 和正常终态。正式修复的受控 HTTP 首问回归同时覆盖缺字段失败和补齐后正常结束。

正式修复版已通过 SDK 建会和模型选择。独立 SDK 诊断复现供应商认证错误 `provider_authentication_failed`，IDE 自身的问答也返回 HTTP 401。IDE 保持显示已登录。另发合成问题仍未收到正文和正常终态。正式修复版的真实回答目前受供应商认证错误阻塞。未实测真实附件读取、表单或取消。

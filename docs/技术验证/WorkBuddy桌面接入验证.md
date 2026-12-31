# WorkBuddy CN 与 WorkBuddy Code CN 桌面接入验证

2026-12-31 · Windows x64 · Curio 基线 `c8b2ba2f`。从 WSL 调度原生 Windows 进程。两款桌面程序均在运行，使用各自安装包内的 Electron 和 SDK，未另装 CLI。仅为技术验证，Curio 尚未注册这两个插件。

## 结论与范围

| 检查 | WorkBuddy CN | WorkBuddy Code CN |
| --- | --- | --- |
| 安装和版本 | 5.13.2，内置 CLI 2.185.0，`@genie/agent-harness` 0.2.0-beta.16 | 5.1.1，编辑器版本 1.122.1，`@tencent-ai/agent-harness` 0.2.0-snapshot-714220af… |
| 空配置 SDK | 建会通过，21 个模型选项，8 个思考选项 | 同样通过 |
| 默认受管登录 | `authenticated: false` | `state: unauthenticated` |
| 桌面产品和本机授权 | 初次检查未识别，随后观察到退出标记 | 已识别 IDE CN 本机授权，确认账号和产品 |
| 真实问答 | 未取得有效身份，未发送 | `hy4.1-flash` 一问成功，收到正文、用量与成功终态 |

空配置下两端都能将 `default-model` 改为 `fast-model`，并将 `thought_level` 改为 `low`。两次修改均查到对应回执。未登录也能返回这些值。Code CN 登录后也有 21 个模型选项，但默认值变为 `auto`，出现具体模型 ID。不要用目录长度、会话创建成功或相同 SDK 名字判断身份、产品和可计费能力。

## 程序入口

Windows 卸载登记和正在运行的程序可交叉核实安装位置。启动器、WorkBuddy 版本目录主程序与 Code CN 主程序的 Authenticode 均为有效腾讯签名。本次未验证整组文件的受管副本和替换检测。

| 产品 | 相对入口和本次观察 |
| --- | --- |
| WorkBuddy CN | 从安装根的 `versions/<版本>/WorkBuddy-app.exe` 启动，SDK 入口为同版本 `resources/app.asar/node_modules/@genie/agent-harness/lib/public.js`。仅加载解包目录缺少 `ws`，SDK 的独立启动器还会寻找未随包提供的原生组件。精简 CLI 能查版本，直接用 `--acp` 未收到握手回包。 |
| WorkBuddy Code CN | 从安装根的 `WorkBuddy Code CN.exe` 启动，SDK 位于 `resources/app/extensions/genie/harness/node_modules/@tencent-ai/agent-harness/lib/public.js`。产品版本取 IDE 的 `genieVersion`。另有 [IDE 公开的会话接入](https://www.codebuddy.cn/docs/ide/release-notes/release-notes) 和独立 Harness 的 stdio 入口，三种方式要分别取证。 |

本次让每个签名主程序在自己的子进程中以 `ELECTRON_RUN_AS_NODE=1` 加载同包 SDK。未接管桌面现有会话。Code CN 的 `agent-harness --acp-version v1 --strict-mcp-config` 用空客户端能力初始化返回 `-32602`。声明表单和 URL 交互后可以建会。v1 的 `authMethods` 为空，不能据此判断登录。见[官方 ACP 说明](https://www.codebuddy.cn/docs/cli/acp)。发布版需要在代理内实现相应处理或明确拒绝交互，不能只为通过握手虚报能力。

## 本机登录与产品

采用各产品提供的受管认证（managed），由厂商组件管理授权。SDK 未指定 Product 时默认使用独立 CodeBuddy 产品及其登录范围。不能用另一款应用的账号补缺。仅核对来源标记和 SDK 状态，不打开、输出或复制凭据内容。终止临时连接用 `client.close()` 和 `harness.close()`，不调用退出账号。

### WorkBuddy Code CN

1. 用同版 IDE 生成的 `resolved` Product，校验 schema、版本、SaaS 部署、CN 服务地址、认证 ID 和解析后的发行范围 `codebuddycn`。安装包模板里的 `uriScheme` 是占位值。以随包 `ide-cli/harness-runtime.mjs` 和 `ide-cli/shared-auth.mjs` 的产品校验与来源选择规则为准，不能按时间单独挑最新文件。
2. 在专用子进程启动时，由受控启动器把该作用域的已有本机来源通过 SDK 支持的 `CODEBUDDY_AUTH_FILE_PATH` 指定给 managed 模式。本次使用临时 `configDir`，未注入 Key 或令牌。未证明它是唯一可行的配置。实际接入由宿主推导和核验来源，前端和项目参数不得指定路径。发现退出标记先停止。
3. `createHarness` 接收同产品的 `host` 和 `productConfig`，`createClient` 使用 `account.mode=managed`。连接后 `auth.status()` 返回已认证，`account.read()` 有非空 ID，`product.read()` 为 ready、CodeBuddy 5.1.1、SaaS。本次 CN 环境枚举为 `internal`，仅按该版产品定义解释。选择模型后再次核对账号一致。
4. 同版 SDK 的 `docs/product.md`、`docs/authentication-guide.md`、`docs/acp-v1-air-managed-auth.md` 分别说明产品、账号及启动配置。真实测试在 IDE 运行时完成，尚未证明退出 IDE 后产品快照的可获得性、续期、切号及撤权行为。

### WorkBuddy CN

5.13.2 的桌面产品认证类型为 `account-scoped-external-link`。使用随包桌面产品配置构造的样本和对应 SDK 受管来源，状态仍为 `authenticated: false`。样本显式指定了 `external`，未验证这与当前桌面解析结果一致。另测桌面配置目录也未取得登录。之后再检时出现退出标记，未执行后续请求。没有调用登出，无法据此判定标记成因或断言所有版本都无法复用。

下一次在桌面已确认登录后，先核对本版实际解析的 Product 和官方可用的账号交接方式。若账号由宿主提供，需厂商支持的授权交接，不能把令牌提取当作受管复用。另有[开放平台本地助理 API](https://open.workbuddy.cn/docs/openapi)，需要第三方应用与 OAuth 授权，不能据此宣称可以直接沿用桌面登录。

## 一次真实问答

Code CN 在临时空工作目录中新建独立会话，禁用用户和项目设置来源，仅允许显式 MCP，未传入服务器，表单、URL 和审批请求均配置为取消。合成问题要求不使用工具，只返回 271 加 146 的数字结果。只发送一次。

| 阶段 | 本次证据 |
| --- | --- |
| 选择 | 从 `session.new` 的 `configOptions` 取 `model`，通过 `session.setConfigOption` 指定 `type=id`、`value=hy4.1-flash` 并核对 `currentValue`。证明 SDK 选择，未独立核实供应商内部路由。 |
| 受理 | 先订阅 `session/update`，再提交带唯一 `idempotencyKey` 的 `session.prompt`，收到 `messageId`。 |
| 正文 | 首个正文片段约 3.0 秒，收到一次片段和一次完整消息，结果为 `417`。另有思考事件，无工具调用。 |
| 结束 | 约 3.2 秒收到 `state_update` 的 `idle / end_turn`，关联请求 ID 与受理回执一致。收到用量、跟踪标记和费用，最终观测为 0 credits。仅为该次 SDK 回执，未核账，不能推广为免费。 |

复验按同包 `docs/acp-v2.md` 和 [代理终态映射](../系统设计/专题设计/ACP协议代理.md#异步问答与终态)记录。一次真实成功不能覆盖中途停止、错误终态、重连、附件、原生工具、其他模型、平台和版本。未运行 Curio 构建、应用集成或正式版本验收。

## 正式接入前

建议以两个独立产品分别核验，通过[桌面 SDK 与同系列产品](../系统设计/专题设计/Harness平级插件架构.md#桌面-sdk-与同系列产品)共用协议转换。优先复核 IDE 关闭后的冷启动与原生来源撤销，确认 WorkBuddy 自有登录交接，再按[第五插件演练](Harness插件契约测试方案.md#3-第五插件演练)确定注册改动。暂不增加程序、自动扫描、连接选项或托管包。

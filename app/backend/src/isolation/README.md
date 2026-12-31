# 个人工作台原生进程与出站

[AC-50](../../../../docs/系统设计/专题设计/个人AI工作台.md) · [程序管理](../account_programs/README.md) · [连接和主密钥](../personal_credentials/README.md)。包名沿用原有导入路径。Curio 不再创建 Bubblewrap、AppContainer 或 App Sandbox。原生程序以部署系统账号的权限工作，临时目录、工具审批和体验提示词都不能提供操作系统隔离。

## 平台执行接口

- [平台选择](platforms/__init__.py)分别判断机器和发布资格。Linux / WSL2 和 Windows 为 x86_64，macOS 为 ARM64。Windows 不检查系统代际或版本类型。Windows x64 与 macOS ARM64 的原生问答和开发项目均已启用，不改变程序核准及任务授权。新平台只需补充主机身份、进程组、IPC 与程序包信息，业务规则继续使用公共插件与 ACP。
- [原生进程](platforms/native/)共用启动、输出上限、进程树回收和临时配置。管理、登录、验收与体验使用按调用创建的 HOME。工作目录由服务端准备。运行环境不默认继承个人授权变量。
- macOS 的[进程回收](platforms/native/processes.py)按子进程对象记录成功发出组终止信号或组已消失的结果。取消、关闭和最终回收共用此记录，仍须排空管道并等待退出。首次发送失败时保留异常及重试机会。
- [读取器](platforms/native/reader.py)接收经过 [ReaderBroker](../reader_broker.py) 核对的原件副本。受并发、时间和资源限制，退出后删除副本。可选格式工具缺失仅影响对应读取能力。
- 在普通聊天和开发项目中保留交付目录和输入语义。受管协议适配器通过 [Network](egress.py) 注册服务，按调用分配端口和 TLS 身份。代理约束适用于经过这些服务的流量。直接使用本机工具时程序自身可能联网。

## 运行条件

服务以普通系统账号运行，保留程序来源、版本证据、连接身份和文件权限检查。程序选择和自动验收独立于系统沙箱。各主机实际验收情况见 [PW-01～14](../../../../docs/技术验证/个人AI工作台验证方案.md)。

## 调用路径

[Driver](driver.py) 核对任务、执行资格和授权。已获执行权限的管理员普通正文调用[原生会话](../development/personal.py)，显式开发项目另核对目录绑定。体验、辅助与受管问答通过[统一 ACP 客户端](../acp_proxy/client.py)及具体适配器准备本轮协议。[体验系统指令](../harness_plugins/experience.py)写入模型的系统字段，不能代替站点授权。

[OpenCode 的可选恢复](opencode/history.py)只取既定数据库和 WAL，使用 `Image.volatile` 在正常退出后一次读回，不能同时声明凭据输出或读取器。合计至多 1792 KiB，超出即丢弃。每次恢复仍创建新隔离区，重新签发本轮许可。客体工作目录变化时，先由[只处理副本的管理进程](opencode/history.py)按[原生会话迁移流程](../../../../docs/系统设计/专题设计/ACP协议代理.md#opencode-示例)核对位置并迁移。管理进程不连接模型，不继承附件、工具或工作目录授权。分叉在无模型出口的隔离区完成，正式出站前由[历史核对](opencode/transcript.py)验证每条问答。禁止从原生存储恢复令牌、工具权限或其他账号的状态。

1. [个人 Provider](../workspaces/provider.py) 读取本人目录，在本机和公网入口按相同规则绑定模型和来源。[任务票据](../workspaces/tasks.py)分别冻结回答、标题等目标，按 Harness 在整机轮转。答题设备退出只关闭自己的交付。强制撤权按目标阻止新工作、关闭工具、停止进程并废弃迟到结果。
2. [凭据服务](../personal_connections/service.py)在工作区内取得授权。检测、登录、刷新、工具核对也占用程序名额。重新读取当前程序和许可，仅向本次调用交付必要材料。换号须重新绑定。额度读数仅留在[本人内存](../workspaces/meters.py)，按连接、来源、身份、程序及端点版本分开，缺失或过期显示未知。
   - 工作区按需提交所选 Harness 和模型进行[只读额度查询](../workspaces/usage_watch.py)，无须提供分支 ID。读取节点用量和建立实时订阅只使用缓存，不定时轮询。不延长会话，不发模型问题，不为缺失数据触发登录。仅在还有空闲名额时查询当前授权的 Codex 订阅、OpenCode Go 或 [Antigravity Google 订阅](../../../../docs/系统设计/专题设计/Harness接入与会话管理.md#google-订阅额度隔离)。交互操作优先，设备或入口失效时废弃迟到结果。
   - Codex 的 [report](codex/__init__.py) 不启动 CLI，直接通过受控出口和 `METADATA`（符合策略时走加密解析）发送单次 `GET /backend-api/wham/usage`，复用 [quota.py](codex/quota.py) 校验账号归属与窗口并裁剪私有字段；遇到 401/403 返回 `LOGIN_REQUIRED`，不盲目重放或轮换刷新令牌。问答期间的 `quota/status_update` 增量推送继续由 `quota.project` 过滤，允许增量报文省略 `state`。
   - Antigravity 的 [report](antigravity/__init__.py) 对私有连接运行 `login --status` 核对身份，原生连接沿用 [Native.execution](../personal_connections/native.py) 已复核的本次快照。独立进程运行 `agy usage --json`（子进程时限 60 秒，仍受整次 75 秒联网预算和撤权约束），只允许 [Google 状态与目录出口](antigravity/google.py)，不回收该进程写入的文件。一次调用可返回[两组额度](../harness_plugins/antigravity/quota.py)（`gemini` / `orchestrator` 归入 Gemini 组，`claude` / `gpt` 归入另一组），同连接两组并发共用一次调用。
   - 同池合并查询，完整结果复用 5 分钟，缺项或失败后 10 秒内限制重复查询。已知重置点优先，历史值只可保留到重置点。详见[低开销余量刷新](../../../../docs/系统设计/后端架构设计.md#低开销余量刷新)。仅完整有效声明可移除窗口，增量不得清空其他窗口。账号或目标授权变更后重查。
3. [Process](process.py) 为每次受管调用申请[原生会话](platforms/native/session.py)，解析已核准的程序路径，在独立临时目录准备配置。POSIX 使用进程组和资源限额，Windows 将启动器加入 Job 后才创建 CLI。
4. [进程回收](platforms/native/processes.py)处理取消和结束。Windows 的[受管会话](platforms/native/session.py)停止监听后并发等候实际连接关闭。TLS 握手时发生重置可能导致关闭通知永远不来。仅对已撤权并开始关闭的回环连接限定 1 秒确认时间，超时后中止剩余传输。进程树回收仍须完成，详见[重置对照](../../../../docs/docs-for-agents/开发日志/2026-12-27-25-Codex工具发现与审批.md#握手中断后的回收)。关闭 Job 后，子进程可能仍在释放文件。清理遇到占用、访问被拒或目录非空时，在工作线程[有限重试](platforms/native/scratch.py)。经本地路径校验后使用扩展路径清理深层目录。目录被替换时停止，后续调用仍须独占新建。启动时仅回收属于当前系统账号、标记匹配且原进程已退出的临时目录。详见[复验记录](../../../../docs/docs-for-agents/开发日志/2026-12-27-23-Windows原生进程回收.md)。
5. [出站代理](egress.py)按协议检查经过它的请求，使用临时回环端口、按次授权的 CONNECT 和固定上游。程序自行发起的网络连接不受系统沙箱约束。管理员个人工具与扩展的网络行为须另行核对。
6. [Codex](codex/__init__.py)、[OpenCode](opencode/__init__.py)、[Antigravity](antigravity/__init__.py)、[DeepSeek Harness](dsh/__init__.py) 分别确定身份、目录、拨号、合成验证与问答。附件只走本轮 [ReaderBroker](../reader_broker.py) 令牌。搜索依本轮许可。禁止把私人上游的原始响应体、凭据、文件路径或异常文本作为客户端错误。
7. [本轮调度](operations.py)按授权提供计算和分派。[原生命令](platforms/native/__init__.py)以本轮工作目录为起点。通过环境变量 CURIO_INPUTS 读取输入 JSON，附件副本位于 ../inputs，成果写入 outputs。个人工具路径另见[全会话原生执行](../../../../docs/系统设计/专题设计/全会话原生执行.md#当前实现与限制)。

每个模型使用本人目录中的上下文窗口。若进程报告的有效窗口更小，后续预算按较小值计算，既有 80% 系数和全局上限不变。按不透明模型选择、身份、连接与程序和端点版本记录读数，禁止在共享额度池里复用另一模型的窗口。撤权及工作区关闭清除对应缓存。

**阻止重复计费**　每轮先绑定首问和本轮允许的资料，按协议校验工具续轮、原始历史和调用回执。适配器发出请求前登记规范内容，拒绝重复、错轮和越界的外呼。具体规则见[Codex](codex/transport.py)、[OpenCode](opencode/transcript.py)、[Antigravity](antigravity/gemini.py)及 [dsh](dsh/runtime.py)。所有适配器保留重放检测，按防重记录内存约束，不限制每轮模型请求次数或 Token。跨轮按授权重建上下文。交给驱动后即使没有首段回复，遇到会话丢失或上下文不足也[禁止再次自动递交](../../tests/test_isolated_authority.py)。

## 模型能力与附件

各适配器按本人连接、程序指纹和当前目录判断能力。测试中的型号仅用于模拟上游。草稿按本机已支持的格式上传，发送时逐项核对原生图片、读取授权和本轮搜索。只有需要读取器的资料才要求读附件与搜索可同时使用。 [策略](decisions.py)按本轮通道和授权判断，未知能力允许直接尝试。由[实际回执](turn.py)分开记录读、搜和同一轮的组合，主动诊断只作补充。

- [WorkBuddy Code CN](workbuddy_code_cn/__init__.py) 通过私有 Node 子进程运行 IDE 的 SDK，使用原生 CN 登录，仅交付当前提问和受控附件。SDK 按同版产品配置访问上游，未走其他适配器的 HTTP 转发器。见[调用边界](../../../../docs/技术验证/WorkBuddy桌面接入验证.md#接入方式)。
- Antigravity 取 ACP 选项与本人目录交集。[Gemini Key](antigravity/gemini.py) 只接受安全的单段模型 ID，保留 CLI 协议别名。[Google 订阅](antigravity/subscription.py)以本进程取得的项目和可用模型为准，拒绝附加点数。agy 适配器从 `groupedModels` 读取分组和 `thinkingSuffix`，只保留 ACP 支持且在本人 `models` 目录中有效的具体档位。公共层始终接收模型 ID 与独立强度。发送时核对实际的完整 ID，未指定强度时使用目录中记录的默认值。非分组模型仍按原 ID 核对。两者都在本地响应 CLI 标题请求，按批准的工具调用单独放行搜索。
- [DeepSeek Harness](dsh/runtime.py) 发现时使用本人目录中首个兼容协议的条目启动 ACP，实际问答绑定已选模型。它与 Antigravity 使用原生默认 Agent，允许本轮清单。自定义 dsh 连接不能使用官方搜索。
- [OpenCode](opencode/runtime.py) 从目录读取工具支持和思考档位来源。受管 OpenAI 连接在目录明确声明无函数工具时可使用同一官方来源的 /v1/chat/completions。仍核对模型、请求参数、正文和工具回执，单轮协议由首个有效请求固定。仅缺少来源的旧记录沿用兼容判断。原生档位即便与备用档位同名，也保留提供商参数。

[Google 授权](antigravity/google.py)区分原设备的一次性授权码和带 state 的完整链接。在固定交换出口核验客户端、授权码、回调和 S256。无选单退出仍须证明授权交换成功，并在新的临时会话复核身份。管理员本机 Google OAuth 续订允许原授权省略 `scope`，保持原请求并校验字段集合。显式范围仍按允许列表核对。新版空标记只允许位于 `.gemini/antigravity-unified-session`，不遍历其他配置或系统钥匙串。实测见 [Windows 订阅复验](../../../../docs/技术验证/Windows原生适配验证方案.md#专业版订阅复验)。

## Codex 工具审批

受管 ACP 2.14.1 在[启动时](codex/authorization.py)按已有只读范围指定权限预设。[原生会话](codex/__init__.py)读取实际选择并绑定，若组织策略不提供这一预设，拒绝替代模式。旧目录绑定可能需要重新检查连接。管理员普通聊天和开发项目的程序启动策略独立。

明确标记为 MCP 工具审批且只提供调用编号时，核对同一活动会话的工具开始事件。只关联当前开放的 runtime 工具，不从标题推断权限。经原有[审批规则](../harness_plugins/permissions.py)处理，重复、结束或失效的申请不能再获得同一授权。[操作回执](operations.py)与 [Responses 续轮核验](codex/transport.py)仍验证调用和参数。详见[复验记录](../../../../docs/docs-for-agents/开发日志/2026-12-27-25-Codex工具发现与审批.md)。

## Codex 联网搜索

登录、添加 API Key 和「检查个人连接」按完整 ID 取本人目录和 ACP 选项交集。[能力识别](codex/capabilities.py)使用无登录材料的临时配置读取已核准 CLI 的 `debug models --bundled`，每次刷新一次，沿用程序探测的 12 秒上限，最多 4 MiB。必需授权与 ACP 精确选中均通过后，内置资料单项缺失可标为未确认，图片仍要求目录及 ACP 正面支持。已声明的禁用、冲突和未知工具格式不得突破。整个资料探测失败保留原快照。

[出口](codex/transport.py)过滤普通请求的工具列表。遇到开发者 `additional_tools` 时丢弃整项，按本轮授权重建搜索和附件工具发现声明，禁止混用顶层工具或透传本地执行器。续轮仍校验提示词、图片、工具返回、调用配对和重放。`configuration_update` 只可重复已声明档位，档位与用户选择不一致时拒绝转发。用[原生用例](../../tests/check_isolated_codex.py)配合合成上游验证两种协议。

## Codex 本机网页登录

1. [个人登录事务](../personal_connections/login.py)将浏览器偏好与已认证入口、本人会话、程序和连接修订号绑定。只有本机入口可以使用[网页登录驱动](codex/browser.py)。先独占 IPv4 回环 `127.0.0.1:1455`，仅绑定冲突时自动回退到原 `login --device-auth`，不探测、不终止占用者。远程、旧客户端和手动设备代码请求不绑定端口。
2. 由 [Curio](codex/browser.py)创建本次授权事务，按[固定声明](../harness_plugins/codex/spec.py)生成 URL，独立生成随机 state 和 [S256 PKCE](https://www.rfc-editor.org/rfc/rfc7636#section-4) 挑战。校验值只留在服务内存。CLI 与服务共用本机网络，只有服务端绑定回调端口。
3. [回环监听](loopback.py)只收 Host 和路径精确匹配的 GET，拒绝转发头、重复参数和不匹配的 state。最多同时处理 8 个连接，请求头限 8 KiB、3 秒。单次有效回调后停止监听，回调页禁止缓存、清除地址栏查询并尝试关闭。确认用户取消时终止授权。超时、撤权、错误和显式取消均清理监听与授权事务。
   Codex 兼容原有回调。若成功或拒绝响应带有 `iss`，按 [RFC 9207](https://www.rfc-editor.org/rfc/rfc9207#section-2.4) 将解码后的值与预置的 [OpenAI 签发方](https://auth.openai.com/.well-known/openid-configuration) `https://auth.openai.com` 逐字比较。空值、重复、错配及未知参数均返回 400，不消费当前事务。签发方不能改变出站目的地。DeepSeek 回调不接受此字段。
4. 浏览器回调只提供授权码。服务端在固定端点按次核对授权码、挑战、回调和公开客户端标识，单次换取令牌。从本次响应取得账号提示，再经[固定账号接口](codex/authorization.py)复核同一身份和路由。拒绝不匹配或需重定向的账号。
5. 通过模型目录和本人授权复核后才发布连接。取消、超时或失败均释放监听，不重放授权码。独立续签仍使用 CLI 轮转，浏览器授权成功不能替代续签验收。

## 继承主机代理

受管路径的登录、刷新、目录、额度、问答、工具和连接绑定的自定义服务，通过 [exchange](egress.py) 使用同一个[代理选择规则](proxy.py)。只有后端读取服务启动环境和 Windows、macOS 固定代理。所有账号共用这一网络配置，每个请求独立建连。不运行自动配置脚本。入站请求头、Curio 个人设置、项目文件和 CLI 都不能修改它。沙箱继续清空宿主变量并设置内部 `NO_PROXY=*`，仅通过私有通道访问适配器。程序安装、沙箱组件下载和入站隧道各自维持原规则。

| 启动终端的环境变量 | 行为 |
| --- | --- |
| `HTTPS_PROXY`、`ALL_PROXY`、`HTTP_PROXY` | 按左列顺序选第一个非空值，同名小写形式优先。未配置时，Windows 读取手动固定代理，macOS 读取手动 HTTPS 代理，Linux / WSL2 直连。接受 `http://主机:端口`、`https://主机:端口` 和省略协议的 HTTP 地址，默认端口分别为 80、443。代理须支持 [HTTP CONNECT](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.3.6)。不支持 SOCKS、PAC、额外路径、查询或片段 |
| `NO_PROXY` / `no_proxy` | 逗号分隔，按原目标域名匹配，可附端口。域名或前导点匹配本域与子域，`*.example.org` 只匹配子域，`*` 全部直连。域名解析结果不参与排除，不按 IP 或 CIDR 改道。排除只改变传输路径，仍执行目标检查 |

可信的服务启动环境可以指定回环或内网代理。仅在 HTTPS 代理或实际回环的 HTTP 代理上，才允许用 URL 中的用户名和密码发送 Basic 代理认证。特殊字符需百分号编码。认证头只出现在外层 CONNECT，禁止写入业务请求、子进程、日志或备份。只应使用可信代理，代理可见目标地址、端口和连接元数据。不要将带凭据的配置提交仓库。

每次连接先完成[目标校验](../../../../docs/系统设计/专题设计/Harness接入与会话管理.md#隔离与网络)。CONNECT 只提交固定的公网 IP 和端口，代理无法通过重新解析目标域名改变获准地址。进入隧道后按原域名建立 TLS，业务 Host 仍为原服务。HTTPS 代理自身的证书也单独验证。两层都使用 certifi 根证书，不采信环境中的 CA 覆盖。建连和 TLS 握手遵循[运行时限](../harness_plugins/activity.py)与本次调用剩余预算。仅接受合规的 200 响应，拒绝跳转、夹带明文和超过 32 KiB 的应答头。配置无效、代理认证失败、外层 TLS 失败或 CONNECT 被拒均中止，不改用其他代理或直连。

### 代理的虚拟地址

- [代理选择](proxy.py)先匹配 NO_PROXY，再选环境变量。Windows 没有可用环境变量时读取当前用户 Internet Settings 的 ProxyEnable、ProxyServer 和 ProxyOverride，支持通用地址及分协议的 HTTPS 项。排除项按原域名、端口、通配符和本地短名称处理。不发现 PAC、不写注册表。通过代理名的双栈连接只竞争 TCP 建连，完成一条隧道后才发送业务请求。
- macOS 从 Python 的 SystemConfiguration 桥接模块 `_scproxy` 读取当前网络的 HTTPS 项、短主机名排除开关和域名通配符。仅对原始主机名匹配，不为 IP 网段规则发起额外 DNS 查询。仅配置 PAC 或 SOCKS 时不会自动选择 HTTP 代理。
- [系统解析](../identity/policy.py)返回的所有地址都在 `198.18.0.0/15` 或 `2001:2::/48` 时，判为 Fake-IP 占位结果。支持 IPv4、IPv6 和两类占位地址共存。占位不代表公网或获准内网，不拨号也不混入公网缓存。真实公网、其他非公网和占位混合仍拒绝。
- 目标与解析服务必须选中同一代理。[映射解析](proxy_dns.py)经该代理向下述固定加密解析服务查询原域名 A 和 AAAA。整组验证通过后固定公网地址，保留原域名 TLS。数字字面量、局域网后缀、排除项和无代理情形不启用。不会因拒绝、超时或错误而改用直连。该查询仅发送域名和记录类型。
- 受管 HTTPS 请求在代理已连接、目标 TLS 握手失败且业务请求还未发送时，只可再试同一次已核验解析中的一个不同地址。重新核对授权、代理、排除项、地址和有效期。明确拒绝和已发送的业务请求不重试。
- 受管计时检查遇到代理连接中断或 TLS 握手被重置时，对失败的建连等待 300 毫秒后再试一次。加密 DNS 传输中断或解析服务返回 502、503、504 时，仅重试失败的记录类型，最多两次，分别等待 300 和 800 毫秒。沿用本次检查的总时限，重试前核对授权、目标和代理，DNS 查询还核对解析器代理。证书或解析结果无效、代理拒绝、登录失效或路由改变时停止。已提交的令牌交换和模型请求不重放。
- [DeepSeek Harness 的模型目录 GET](dsh/account.py)在代理路径有外层计时器时使用该检测预算。直连、其他操作及缺少外层计时器的调用使用 8 秒上限。
- [agy 本机订阅](antigravity/google.py)在启动状态命令前为固定的 Google 令牌服务准备 DNS，在开启受管 ACP 前为模型目录域名准备 DNS。身份核验覆盖目录检测和真实问答前的复核。仅在代理无需认证且系统返回 Fake-IP 时，复用[短期映射](proxy_dns.py)完成加密解析。解析最多等待 30 秒，并遵循调用方的剩余预算。实际请求复核授权、域名、代理和地址时效，登录结果由 agy 核实。
- 受管计时检查遇到 Fake-IP 目标的 TLS 出错时，先按原有验证规则尝试至多一个备用公网地址。握手中断耗尽后继续向检查层报告临时错误。收到上游响应后，失败按原请求状态记录。
- 无认证代理的有效结果限当前事件循环内复用，按目标域名、端口和代理区分，最多 256 条，不超过 DNS TTL 与 60 秒。复用前复核当前路由、授权及地址；代理含凭据时不缓存，管理员新增端点总是重新验证。Codex 的固定元数据 GET 使用下述独立策略。
- [命令网络](platforms/public_web.py)只在已有工作区授权下使用同一代理连接已核实的数字地址。命令端自行完成目标 TLS；受限进程不读取宿主代理认证。原生绑定中的本地或内网地址仍走原路径。

### OpenCode 本机内网连接

仅允许本机管理员从 [OpenCode 本机候选](../personal_connections/local.py)选择已配置的兼容服务。导入后本人各设备都可调用，由服务电脑访问目标。地址必须是符合端点格式的 HTTPS 域名，证书须通过原域名校验。手填连接和共享端点仍按整组公网地址校验。

1. 点击批准时用服务电脑的系统 DNS 解析。仅接受非宿主的 RFC 1918 地址（10/8、172.16/12、192.168/16）和合规公网地址。只要有内网 IPv4，就提示批准内网服务。回环、本站、链路本地、映射地址及其他不合规结果整组拒绝。
2. 确认导入时复核候选和内网地址集合。内网服务只经后端直连。若启动环境启用代理，请将该域名追加到生效的 `NO_PROXY` 或 `no_proxy` 并重启。不要关闭其他服务的代理或绕过证书检查。
3. 每次调用前重查授权和解析。内网地址集合必须与批准时一致，只拨本次返回的内网数字地址，禁止改用同域公网地址。变化时重新读取并批准。搜索服务仍走独立公网校验。见[审批与权限测试](../../tests/test_local_connections.py)及[出站测试](../../tests/test_isolation_egress.py)。

### Codex 订阅的备用解析

除上述虚拟地址以外，仅为 [Codex](codex/authorization.py) 的两个订阅域名及固定 API 域名注册[加密解析](proxy_dns.py)。后端经业务请求所用的同一代理查询 [Cloudflare DNS over HTTPS](https://developers.cloudflare.com/1.1.1.1/encryption/dns-over-https/make-api-requests/dns-json/)（`1.1.1.1:443`，按 `cloudflare-dns.com` 验证证书）。[OpenCode 的官方 OpenAI 连接](opencode/network.py)也为同一个固定 API 域名启用下述握手失败恢复。只查询固定域名的 A 和 AAAA，独立构造请求，不带业务头、授权码或令牌。将 `cloudflare-dns.com` 加入生效的 `NO_PROXY` 名单可禁止此查询，不会直连解析器。

- 服务端自行构造的 `chatgpt.com` 订阅模型目录、账号核验和额度 GET，在目标与解析器使用同一代理且策略允许时，直接使用上述加密解析。解析器被排除或入口策略禁止访问解析器时使用系统解析。发起查询前确定来源，拒绝混合公网与非公网的结果，不从中挑选可用地址，不在解析失败后切换来源。这些请求不复用之前的备用地址。
- 其他订阅请求和官方 API Key 请求先完整验证系统解析结果。仅在 `auth.openai.com`、`chatgpt.com` 或 `api.openai.com` 的 CONNECT 成功后目标 TLS 握手失败，尚未交付业务数据时，才可在原建连时限内经同一代理备用解析。最多换一个地址，仅在系统首地址相同且仍合规时复用已验证的备用地址，进程内保留时间取 DNS TTL 与 60 秒的较小值。

两组记录都要通过名称、类型和非本机公网地址校验。仅同一计时操作中目标域名、代理配置、解析方式及系统首地址（如有）一致的并发请求可以合并在途查询。查询完成或取消即移除任务。每个请求在拨号前复核权限和公网地址，各自建立隧道并验证原域名的证书。业务请求只发送一次。其他服务、直连和自定义端点不启用此 TLS 失败后的备用机制。见[代理回归](../../tests/test_egress_proxy.py)。

## 连接检查的计时边界

Codex 复检先核对凭据与当前连接的身份，按[续签规则](../personal_credentials/README.md#个人连接与原生登录)确定本次使用的凭据。订阅复检在同一执行名额和同一在线时限内并行读取本人模型目录、核验固定账号路径。每项各一次 GET。只有目录明确返回 401 才可能提前续签，必须先停止并回收旧凭据的核验任务。两项都成功且再次通过授权校验后，才开始本地能力核验和 ACP 初始化。任一步失败都不能发布新的模型能力。API Key 只读目录，交互式登录沿用独立的授权顺序。

与[网页登录](#codex-本机网页登录)共用账号校验逻辑，分别发起核验。每次只保留与该凭据匹配的唯一账号及允许的路由字段。当前目录进程对同一路径的无参数、无请求体 GET 可读取这份结果，仍逐次检查授权。禁止跨连接、进程、问答、额度查询或下次复检复用。检查不发送问题。

[检查计时器](../personal_connections/timing.py)按整次操作累计。排队、远端交互、解析和发布默认共用 30 秒。只允许本地复核程序和本地进程初始化另计，分别累计最多 45、30 秒。一次刷新中的所有连接共享预算，前端最多等待 115 秒，覆盖三段累计耗时和传输余量。Antigravity 订阅保留独立的 75 秒联网预算，前端连接检查最多等待 160 秒；`POST /usage/quota` 前端按插件区分时限（Antigravity 95 秒、其余 45 秒）。这些上限不改变子进程、TLS、会话或重新验证密码各自的期限。每一阶段按单调时钟和系统时间中先到的期限停止，关闭、退出及策略变更仍立即撤权。

程序复核期间禁止上游连接。需要 Node 的组合并行复核[程序与运行时](../account_programs/selection.py)，每次都校验各自内容。一次复核至多增加一个读文件线程，任一侧失败也先等另一侧停止再释放占用。冷启动期间若 CLI 提前触发上游通信，建立连接前即恢复计入联网时限。既有问答、工具验证和设备码登录不借用连接检查预算。提交前按需续签仍有 25 秒，前后两次程序复核另共用至多 90 秒，无额外初始化预算。测试见[时限及中断](../../tests/test_connection_timing.py)。

dsh v1 的订阅授权没有刷新接口。执行时仍在连接锁内检查占用、身份、修订和密文引用，读取本次凭据。[生成入口](dsh/__init__.py)在驱动完整复核当前程序、依赖和 Node 后，同一次调用内核对授权的身份、发行方、格式和版本，再允许启动进程。凭据不合规须重新登录。没有令牌交换、自动重试或可跨调用复用的校验结果。检查见[连接绑定](../../tests/test_personal_connections.py)及[程序和凭据的拒绝顺序](../../tests/test_isolated_dsh.py)。

## 隔离验收

在 `app/backend` 使用专用临时 HOME、独立数据和临时密钥。保留用户总线和已锁定的依赖。先按[程序验证](../../../../docs/技术验证/Harness版本管理验证.md#多用户版增量验证)准备已核验的绝对路径。不得指向生产数据或登录目录。以下变量均为测试机本地值，未提供真实程序时须明确记录未执行。首次登录、续签、工具与流式回复使用合成上游。选择生产适配器和正式 HTTP 接口，不能用 Fake 的结果替代。

```bash
export CURIO_MU_REQUIRE_NATIVE=1
export CURIO_TEST_CODEX="$TEST_CODEX" CURIO_TEST_CODEX_ACP="$TEST_ACP"
export CURIO_TEST_NODE="$TEST_NODE" CURIO_TEST_OPENCODE="$TEST_OPENCODE"
export CURIO_ISOLATED_AGY="$TEST_AGY" CURIO_TEST_DSH="$TEST_DSH"
uv run --frozen pytest -q -rsf tests/test_isolated_process.py tests/test_isolation_egress.py tests/test_egress_proxy.py tests/test_isolated_authority.py tests/test_connection_timing.py
uv run --frozen pytest -q -rsf tests/test_isolated_codex.py tests/check_isolated_codex.py tests/test_isolated_antigravity.py tests/check_isolated_accounts.py
uv run --frozen pytest -q -rsf tests/test_opencode_transcript.py tests/check_isolated_opencode.py tests/check_account_opencode.py tests/check_opencode_methods.py
uv run --frozen pytest -q -rsf tests/test_isolated_dsh.py tests/check_account_dsh.py tests/check_dsh_subscriptions.py
uv run --frozen env PYTHONPATH=src:tests python tests/check_isolated_dsh.py "$TEST_DSH"
```

[直接调用夹具](../../tests/reviewed_program.py)核验 CLI、Node 和 ACP 的实际内容及平台组合，缺少程序的严格验收应失败。Codex、OpenCode、Antigravity 的主机与托管版本各运行一次适用组。dsh 主机路径要求经复核的 npm 树和 Node。官方 wheel 走[独立验收](../../../../scripts/harness/README.md#5-单独审核-deepseek-harness)，经签名安装后只映射已核对的入口和助手，无需主机 Node。保留每组的具体版本、用例数量和退出状态。直接协议测试和账号链路互相补充。

- 用[双账号测试](../../tests/check_isolated_accounts.py)复核 Codex 订阅与独立 Key、Google 订阅与 Gemini Key。生成请求须绑定本人，跨用户回填、身份变化和撤权后继续调用均应失败。
- 用[OpenCode 各登录方式](../../tests/check_opencode_methods.py)和[提供商路由](../../tests/check_isolated_opencode.py)复核两人的凭据与回复、匿名出站、模型档位及私有目录。旧服务地址必须重新批准。
- 用[dsh 双订阅与自定义端点](../../tests/check_dsh_subscriptions.py)复核本机回环、确认人、授权码、余额和同名模型的两种协议。官方 Key 由[停用测试](../../tests/check_account_dsh.py)独立覆盖。

[浏览器实测](../../../../tests/isolated_browser.py)要求关闭 Mock 的构建、独立 NSS 信任库及同一测试机的 OpenCode。沿用[前端联调说明](../../../frontend/README.md#登录设置和跨页恢复)，额外设置上述 `CURIO_TEST_OPENCODE`。覆盖管理员选择程序、普通用户在窄屏添加连接、本人在另一窗口确认默认模型、增量和终态、管理页隐私及全局停用。第二次提问到达合成提供方时保持请求未完成。此时管理员全局停用，真实请求须取消，两台已订阅该分支的浏览器应各收到一次相同的取消终态，停止按钮均消失。管理员不收到该分支事件。程序回归不能替代真实上游、实际隧道、物理设备及部署资源验证。

协议复核可对照 [OpenCode 设备授权](https://github.com/anomalyco/opencode/blob/v2.6.3/packages/core/src/console-access.ts)、[额度](https://github.com/anomalyco/opencode/blob/v2.6.3/packages/core/src/usage-limits.ts)、[Exa 搜索](https://github.com/anomalyco/opencode/blob/v2.6.3/packages/core/src/plugin/websearch/exa.ts)、[Responses 流](https://developers.openai.com/api/reference/resources/responses/streaming-events)、[Messages 流](https://platform.claude.com/docs/en/build-with-claude/streaming)、[Interactions 流](https://ai.google.dev/gemini-api/docs/streaming)及 [Zstandard 解压边界](https://python-zstandard.readthedocs.io/en/latest/decompressor.html)。版本变更后重跑协议和跨用户用例。

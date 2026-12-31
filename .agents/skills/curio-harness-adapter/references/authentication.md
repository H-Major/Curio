# 认证与账号

先区分 [Curio 站点身份](../../../../docs/产品设计/个人AI工作台PRD.md#身份与能力)、运行服务的系统账号和外部服务商身份。站点由唯一管理员管理，体验会话按共享体验授权取用已开放的模型。管理员可为同一 Harness 配置多条使用不同服务商账号的连接。

## 选对登录事务

本机 Codex 由 [browser.py](../../../../app/backend/src/isolation/codex/browser.py) 独占 1455 回环端口。服务端生成 state 和 S256 挑战，核对签发方、回调与单次交换，再由 [verified_route](../../../../app/backend/src/isolation/codex/authorization.py) 核实账号和固定路由。令牌里的账号提示不能单独作为授权依据。CLI 与服务在同一网络栈，不能再各自绑定同一端口。远程和端口冲突沿用设备码。验证见[浏览器回调](../../../../app/backend/tests/check_isolated_accounts.py)，独立续签另验。

沿[个人路由](../../../../app/backend/src/personal_connections/routes.py) → [登录事务](../../../../app/backend/src/personal_connections/login.py) → [受管驱动](../../../../app/backend/src/isolation/driver.py)追踪登录。先判断用户在哪台设备发起、提供方如何确认、连接按什么身份计费。现有 `routes` 只适用于匹配的协议。

| 模式 | 可复用入口 | 边界 |
| --- | --- | --- |
| `device` | [Codex 设备授权](../../../../app/backend/src/isolation/codex/authorization.py)及[本机浏览器](../../../../app/backend/src/isolation/codex/browser.py) | 区分用户设备与服务电脑。回环受限时提供适用的设备码入口，不能对公网开放回调端口 |
| `provider` | [OpenCode](../../../../app/backend/src/isolation/opencode/device.py) | Console 要能确认账号和组织。匿名、工作区、供应商与自定义服务各自检查身份和目标 |
| `key` | [授权码共用层](../../../../app/backend/src/isolation/authorization_code.py)和 [Google 策略](../../../../app/backend/src/isolation/antigravity/google.py) | 在声明中固定授权主机、路径和 HTTPS 回调。`check_request` 限客户端、字段与范围，`check_extra` 约束额外响应。一次事务内用 `complete` 校验完整链接和 state，在令牌出口用 `consume` 核对授权码、客户端、回调和 S256 PKCE |
| `oauth_key` | [dsh 账号](../../../../app/backend/src/isolation/dsh/account.py) | 本机回环授权后由用户确认身份。v1 无刷新接口，不能由登录事务的到期时间推测令牌期限 |

[Google](../../../../app/backend/src/isolation/antigravity/google.py) 允许原设备回填官方页面显示的授权码或完整回调。完整链接按原规则校验 state，直接授权码只在发起登录的事务中接收一次。两种输入都必须经原 S256 交换和新进程身份复核。收到空会话标记要核对新旧位置，不能放宽到任意文件。

[本机 agy](../../../../docs/技术验证/Antigravity接入验证.md#本机登录识别)由经核验的程序自行使用系统登录。仅在原生复用开启时执行状态复核。标准目录和空标记均只用于发现，每次刷新及实际调用均重查身份，不复制授权文件、不读取系统凭据、不回退到 Key 或其他订阅。此来源仅管理员本人可用。

[Windows Codex 本机复用](../../../../app/backend/src/personal_connections/windows_codex.py)按真实句柄复核标准沙箱组、两名本机成员和继承只读权限。不能把该规则用于个人导入或通用存储。配置不存在和有效空 TOML 都使用默认配置。若宿主 CLI 刚续订，核实下一次取用读取同账号新访问令牌，原登录文件没有被 Curio 改写。见[本机复用对照](../../../../docs/docs-for-agents/开发日志/2026-12-27-25-Codex工具发现与审批.md#本机订阅复用)。验证只记录来源类型、结果与请求次数。

## 桌面产品的受管登录

1. 先看厂商 SDK 的默认产品与桌面端是否一致。分别核对产品版本、部署、服务地址、认证范围和账号归属。确认是 SDK 自行管理登录，还是宿主负责交接。未解析的范围占位符、同系列程序的有效登录和缓存目录都不能证明目标产品可用。
2. 对照空配置、默认受管来源、同产品明确授权的本机来源。让受信程序自己加载授权，使用支持的状态和账号接口，隔离其他 Key、配置、插件和工作目录。不读取凭据内容，不在报告中记录账号标识。探测前后检查退出与切号，关闭连接不用登出。明确撤权时停止该来源，未知状态单列。
3. 核对本版状态枚举和旧版布尔兼容字段。区分未登录、无需登录、状态未知和已登录。已登录还要在本次验证中核对账号一致、产品就绪、模型选择和真实回执。正常发送仍遵循缓存契约，不把验证流程加到每轮请求。见 [WorkBuddy 系列样本](../../../../docs/技术验证/WorkBuddy桌面接入验证.md#本机登录与产品)。

[Code CN 原生来源](../../../../app/backend/src/harness_plugins/workbuddy_code_cn/account.py)使用 `host_login=True` 和空密钥。按平台定位 IDE 公共数据目录，仅传递厂商受管登录路径。核对已解析的发行范围、构建提交和版本。产品快照只提供目录信息，认证与目标取自已验证安装。账号证明在[接收提问的同一进程](../../../../app/backend/src/harness_plugins/workbuddy_code_cn/bridge.mjs)内核对，不额外启动第二次轮转。

## 接入后逐项核查

[AC-46](../../../../docs/产品设计/Harness自动接入与依赖托管PRD.md#5-已确认的决定) 在同机首次部署和升级后自动接入有效来源，包括已有配置里的 HTTP 服务。复核 [Native.bootstrap / change](../../../../app/backend/src/personal_connections/native.py) 的主机、所有者和停用记录。单条开关按 `origin` 处理，问答仍绑定已核实身份后的连接 ID。Codex 同一文件同时有订阅与 Key 时分别检查，两个授权不可混用。

- **写入**　用[类型化请求与身份复核](../../../../app/backend/src/personal_connections/profiles.py)创建 `Profile`，凭据单独传给[本人凭据库](../../../../app/backend/src/personal_credentials/README.md)。`login_id`、发起设备、账号与程序不能串用。取消、撤权、过期或身份改变后丢弃迟到结果。禁止把授权链接、令牌和未脱敏响应放入日志、测试样本或任务记录。
- **轮转**　走[同身份轮转](../../../../app/backend/src/personal_connections/rotation.py)，仅有变更时返回新凭据。区分已撤销与临时故障，未能确认时暂停该次外发。检查并发复检与问答不能重复兑换。留意宿主目前对 `oauth_key` 的跳过逻辑，新协议需要刷新时不能照搬。
- **自定义服务**　[连接表单](../../../../app/frontend/src/components/settings/connections/ConnectionEditor.vue)直接提交 `base_url`。[custom_target](../../../../app/backend/src/personal_connections/profiles.py) 为新地址分配连接专用端点标识，旧 `endpoint_id` 仍按共享记录处理。注意区分地址绑定、实际模型连接与 OpenCode 内网导入授权。用[个人连接测试](../../../../app/backend/tests/test_personal_connections.py)核对直填、旧连接撤销和目标替换。
- **本机连接标识**　来源键用稳定的程序配置键或记录 ID，避免取展示名、截断字符串或密钥。重命名时核对连接 ID、目录修订与停用状态。变更来源格式先审查 [Native.load](../../../../app/backend/src/personal_connections/native.py) 的停用记录处理。

- **本机来源**　区分一次[导入副本](../../../../app/backend/src/personal_connections/local_sources.py)和管理员本人的[原生来源](../../../../app/backend/src/personal_connections/native_sources.py)。已有可用本机登录时直接使用，不要求再次导入或弹出风险确认。Harness 的「连接」区统一展示两类来源，原生来源标为「自动同步本机」，按来源启停，保留「重新扫描本机账号」和 Harness 开关。默认发现由后端 `native.bootstrap` 负责，不在页面挂载时写入授权。旧版停用后由管理员刷新并确认恢复。仅在本机管理员选择「添加连接 → 复制本机已有账号」后加载导入候选。用[连接组件用例](../../../../app/frontend/tests/components/personalConnections.test.ts)核对单连接已有配置、来源停用与公网入口。核对[授权范围](../../../../docs/系统设计/专题设计/管理员本机原生复用.md)、来源停用、切换体验身份和退出。[host_default](../../../../app/backend/src/workspaces/provider.py) 只为管理员自动选择，保留明确选择和[体验授权](../../../../docs/产品设计/个人AI工作台PRD.md#可信熟人体验模式)。
- **设置回访**　[设置快照](../../../../app/frontend/src/components/settings/connectionSnapshots.ts)按当前页面、登录会话和 Harness 复用程序状态与两路连接列表。切换时在途读取和刚完成的结果按[首屏规则](../../../../docs/系统设计/前端架构设计.md#全屏设置页)复用。重启后先看分页能力响应的 `settings_previews` 和[数据库绑定](../../../../docs/系统设计/数据库设计.md#本机连接列表缓存)。[重启用例](../../../../app/backend/tests/test_personal_connections.py)在 `test_offline_directory_restart_and_foreground_join` 中暂停正常目录，验证展示数据不进入可执行目录，换程序后旧摘要失效。打开设置再通过 `GET /connection/{harness_id}/native` 获取当前模式、来源开关并后台扫描。已有有效快照时开关和扫描按钮保持可用，主动操作开始后丢弃迟到的旧读取。有变化才更新，短时故障保留内容，确认权限或模式变化时清理旧来源。[连接组件用例](../../../../app/frontend/tests/components/personalConnections.test.ts)覆盖四款共用流程。检查三块回显和请求次数时用「轮流切换」用例，保留真实 ProgramPanel，分别延迟个人连接、自动版本检查和扫描。[本机连接用例](../../../../app/backend/tests/test_local_connections.py)验证锁住扫描期间仍可读取快照，以及权限和停用边界。
- **计费**　订阅、Key 和第三方端点独立选择。`features.subscription` 启用[额度读取](../../../../app/backend/src/workspaces/usage_watch.py)的 `report`，登录能力另由 `methods`、驱动与连接状态决定。无可靠数据时保留未知。额度查询不能自动登录、发送测试问题、启用额外点数或换 Key。若官方已有固定 HTTP 额度端点且本次授权已持有可用访问令牌（如 [Codex](../../../../app/backend/src/isolation/codex/__init__.py) 的 `/backend-api/wham/usage`），`report` 应直接走受控出口 `egress.exchange` 并在请求前后复核 `ctx.authorize()`，避免为单次只读查询启动沙箱和 CLI；遇 401/403 直接返回 `LOGIN_REQUIRED`，不盲目重放或轮换刷新令牌。

## 一次查询多个额度池

先确认一次官方命令返回的是单池还是多组窗口。多组可参考 [Antigravity 声明](../../../../app/backend/src/harness_plugins/antigravity/spec.py)的 `features.subscription=True`、`meter="windows"` 和 `HarnessSpec.quota_group`。按原生模型 ID 返回稳定组名，无法归属时返回 `None`。不要改变模型选择 ID 或来源。让[驱动](../../../../app/backend/src/isolation/antigravity/__init__.py)在一次 `report` 中发布一个字典，按组、周期索引剩余百分比与可选重置时间（Unix 毫秒）。保留原始精度和真实零值。

[工作区](../../../../app/backend/src/workspaces/meters.py)按连接和版本合并查询，各池单独缓存、过期和推送。用[两组不同百分比](../../../../docs/技术验证/Antigravity接入验证.md#订阅双额度池)检查并发、同组切换、另一组的分支推送、换号清理和 Key 跳过。关注 Curio 调用次数，CLI 一次命令可能多次访问同一接口；子进程时限（如 `antigravity.report` 60 秒）和前端 `quotaTimeout`（95 秒 / 45 秒）须与后端 `oauth_check_seconds` 对齐，避免慢网下早于预算中止。

## 体验账号借用指定模型

[AC-39](../../../../docs/系统设计/专题设计/体验模式.md#任务和凭据) 仅为体验任务开放按来源勾选的模型。通过 [DemoAccess.execution](../../../../app/backend/src/workspaces/demo.py) 先验证体验身份、冻结目标、授权版本和连接。只有取密和同身份续签使用凭据所有者，沿用该来源的互斥键。交给驱动时恢复体验 owner，进程、文件代理和任务仍归体验工作区。不得给体验者管理员身份，禁止向体验库写入来源连接、密钥或会话信息。

遇到「体验可以选模型但发不出问题」，分别核对[目录绑定](models.md#体验模型与来源)、[Provider.generate](../../../../app/backend/src/workspaces/provider.py) 重建的运行选择值和 [check_turn](../../../../app/backend/src/isolation/decisions.py)。[四款插件用例](../../../../app/backend/tests/test_demo.py)用真实凭据库、受控驱动检查取密、归属和在线撤权，真实订阅及并发续签仍需单独验收。

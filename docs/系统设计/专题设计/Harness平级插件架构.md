# Harness 平级插件架构设计

V1.0 · 2026-12-21 · **账号版已接入，验证范围见[实施记录](../../docs-for-agents/开发日志/2026-12-21-05-Harness平级插件架构.md#p0p6-实施)**　[AC-33](../../产品设计/Harness平级插件架构PRD.md) · [八项决定](../../docs-for-agents/开发日志/2026-12-21-05-Harness平级插件架构.md#答卷决策记录) · [契约测试](../../技术验证/Harness插件契约测试方案.md)

§1 记录改造前基线 `76d8045`。接手从 §2 的[静态目录](../../../app/backend/src/harness_plugins/registry.py)、[公共契约](../../技术验证/Harness插件契约测试方案.md#5-执行入口)及 §5 的验收要求开始。权限与隔离遵循[多用户执行隔离](Harness接入与会话管理.md#多用户执行隔离)。本专题规定装配关系，传输、持久化和交互分别以[接口](../接口设计.md#平级-harness-契约)、[数据库](../数据库设计.md#平级-harness-偏好)和 [UI](../UI设计规范.md#平级-harness-设置) 为准。

## 1. 现状与改造入口

| 入口 | 改造前现象及直接影响 |
| --- | --- |
| [ID 列表](../../../app/backend/src/personal_credentials/models.py)、[工作区启动](../../../app/backend/src/workspaces/runtime.py)、[调度](../../../app/backend/src/scheduler.py)、[能力响应](../../../app/backend/src/workspaces/personal.py) | 已按 ID 建池，但生产路径 `pop(0)` 取主项，能力响应复制 `result[0]`。换序会改变顶层身份，空表也无法取首项 |
| [建树](../../../app/backend/src/catalog.py)、[受理](../../../app/backend/src/commands.py)、[模型校验](../../../app/backend/src/model_settings.py)、[前端偏好](../../../app/frontend/src/stores/settings.ts) | 默认组合分顶层和映射两条路径。首次确认排除三个 ID。旧 Q16 写主项，账号版优先保留已注册的上次选择，否则可能取首个可问项 |
| [设置面板](../../../app/frontend/src/components/settings/AccountHarnessPanel.vue)、[模型区](../../../app/frontend/src/components/settings/connections/PersonalModels.vue)、[输入框](../../../app/frontend/src/components/workspace/Composer.vue) | 账号版已共用面板，模型区仍分三套组件。导航、登录选项、辅助用途和首次确认仍有名称判断 |
| [路由授权](../../../app/backend/src/route_access.py)、[驱动](../../../app/backend/src/isolation/driver.py)、[额度订阅](../../../app/backend/src/workspaces/usage_watch.py) | 权限表重复列举 ID，驱动按名称选择实现，订阅查询还把两种来源写进 SQL。仅加一个 Provider 无法贯通 |
| [全局程序](../../../app/backend/src/account_programs/README.md)、[清单](../../../app/backend/src/harness_versions/metadata.py)、[维护命令](../../../scripts/harness/README.md)、[CI](../../../.github/workflows/harness-versions.yml) | 已共用部分管理服务。格式 1 合放 Codex 和 OpenCode，格式 2 独立维护 Antigravity，格式 3 的 dsh 有手动命令，定时工作流未纳入，仓库无已签 dsh.json |

## 2. 注册和能力边界

**接入长期原则**　默认兼容，按需验证，按资源授权，局部失败，独立降级。按 [AC-37 公共契约](Harness兼容性与运行限制.md#公共契约)扩展现有注册对象，四款和后续插件共用。新增功能按以下顺序核对。

1. 适配器声明原生入口、目录的授权含义、协议编码、进度与结束信号、工具实际资源和上下文隔离方式。优先发现能力，只用真实调用核实未知的可选项。
2. 共用服务完成目录分页、权限交集、证据归属、活动超时、资源回收与独立降级。不得为新品牌在调度器、设置或问答页复制限制。新增硬限制须记录协议或资源依据、影响范围、恢复路径与边界用例。
3. 交付正常、缺项、无害变化、越权、局部失败和恢复样本，复用[新增插件演练](../../技术验证/Harness兼容性与运行限制验证方案.md#新增插件演练)。真实程序资格、凭据与隔离继续单独验收。

**平台执行**　[账号版执行接口](../../../app/backend/src/isolation/README.md#平台执行接口)与插件分别注册。插件声明必要环境变量和程序布局，按平台提供的私有路径生成配置。平台接收只读程序映射、工具入口和受限网络绑定，不导入插件。适配器无需知道 Bubblewrap 参数、进程组或通信协议。包来源、文件摘要和实际主机的执行资格仍按[版本验收](Harness验收与发布.md)独立核对。

**静态注册（Q01 A）**　在 `app/backend/src/harness_plugins/` 放公共类型、注册入口和每个接入的声明。以 `registry.py` 的只读 `BUILTINS` 为唯一正式名单，逐个引用本仓库受审插件的描述对象。ID 沿用 `codex`、`opencode`、`antigravity`、`dsh`。新增项随应用交付，禁止从数据库、网络、工作区或用户填写的模块名加载代码。原有隔离、程序和版本模块就地复用。元数据导入不能打开实例、读取个人目录、发网络请求、加载原生驱动或执行 CLI。

### 注册对象与调用约定

| 接口 | 必备字段或操作 | 约束 |
| --- | --- | --- |
| `HarnessSpec` | `id, contract_version, display_name, icon_key, features, components, routes, make_adapter, program, release` | 内部契约初版为 1，独立于 HTTP 版本。ID 匹配 `^[a-z][a-z0-9_-]{0,31}$`，不与固定路由、内置测试 ID 或历史 ID 冲突。组件 ID 在插件内唯一，依赖图无环 |
| `Registry(specs)` | `all()` 返回稳定展示序列，`get(id)` 精确查询，`require(id)` 未注册则拒绝 | 保存不可变映射，测试可注入另一目录。空表合法。校验与构造一次完成，不存在表示默认项的参数或方法 |
| `features, routes` | [能力字段](../接口设计.md#能力与程序)、固定请求 DTO、动作、表单键及可用入口 | 宿主按动作映射强制角色、本机、普通用户密码复核、条件头和库代次。禁止声明降权、任意路径或可执行表单。逐方法核对 API、权限表和导出 Schema 无差集 |
| `make_adapter(runtime, broker, tools)` | 组合 [AgentProvider](../../../app/backend/src/providers.py) 与 [隔离驱动](../../../app/backend/src/isolation/driver.py)。实现选择 ID、绑定校验、目录、问答、取消、资源释放、事件与错误映射 | context 仅含当前工作区及受控服务。按能力实现 login、rotate、report、verify 等钩子。未声明的钩子在分派前拒绝，无连接时不能创建问答进程。关闭和取消需可重复 |
| `program` | 枚举候选、解析已选组件、构造依赖组合、核对指纹、断网探测与资格校验 | 返回标准候选或失败原因，禁止自行切换当前版本、删除外部文件或写全局策略 |
| `release` | `catalog_id`、格式、组件来源、平台、版本解析、发现、归档识别和候选测试入口 | 产出规范候选及证据，信任检查、审批、签发及发布留在公共流程。测试样本按 ID 放入测试目录，不随应用导入 |

[账号后端](../后端架构设计.md#平级-harness-后端)装配顺序为注册校验 → 同步系统策略 → 生成权限和路由 → 租用个人工作区时构造适配器 → 按 ID 建池。工作区关闭时逐池取消、释放、回收，即使一个适配器退出失败也要继续清理其他池。维护命令仅用声明和维护实现，不创建工作区。

- **注册校验**　重名、未知契约版本、实现缺失、声明能力却无处理器或缺测试样本均阻止该配置发布。运行时单个程序离线只影响自身。空目录仍可读历史。Fake 仅由测试环境显式注入，不能参与真实包维护。
- **唯一来源**　由目录生成或校验前端资源索引、后端类型与路由、安装组件表和 CI 任务。生成物漂移时检查失败。账号的能力响应是从目录筛选出的视图。任何菜单、会话池、数据库查询和后台任务都不能以位置、品牌或默认对象决定目标。
- **可用能力**　声明表示实现上限。宿主再按平台与版本资格、角色及入口、全局与本人开关、连接、模型和实测工具许可收窄。区分未声明、暂不可用、无权操作和可用。前端按结果显示，后端受理与交付时复核。缺失能力不能通过客户端参数打开。

| 插件提供 | 宿主统一负责 |
| --- | --- |
| 组件清单、依赖关系、发现规则、版本比较、来源与归档识别、隔离探测 | 限定可用来源和启动模板、校验审核证据、下载与暂存、并发、切换、清理、审计 |
| 登录方式、连接数量、提供商分组、端点协议、身份校验与续签方法 | 固定动作与权限映射、登录事务归属、凭据保管与撤权、端点审批、受限出站 |
| 模型标识映射、档位、费用、上下文、工具组合、用量与额度查询 | 校验选择归属、展示与用途保护、去重和缓存隔离、订阅刷新、额度过期处理 |
| 进程协议、生成与取消、错误翻译、事件与清理钩子 | 公平调度、节点绑定、历史和附件授权、流式顺序、幂等、唯一终态及进程回收 |

声明引用受审实现，不能注入任意命令、网页模板、网络目标或权限。声明与凭据分开。示例如下，表内差异均留在插件内。

| ID | 声明与隔离入口 | 程序、来源与审核单元 |
| --- | --- | --- |
| [codex](../../../app/backend/src/isolation/codex/) | 单连接，设备授权或 OpenAI Key，订阅窗口 | npm 的 CLI、ACP 配对，Node 另验。按组件区分主机与托管，格式 1 |
| [opencode](../../../app/backend/src/isolation/opencode/) | 多连接、提供商分组，Free、Console、提供商 Key 或获批自定义端点，手动档位和 Go 用量 | 独立程序优先，受控桌面入口按现有规则复核，GitHub Releases 与已核验的替代来源，格式 1 |
| [antigravity](../../../app/backend/src/isolation/antigravity/) | 多连接，Google 订阅与 Gemini Key 分别授权、发现目录和验证工具 | Google 官方元数据、构建号与 `agy` 入口，格式 2 |
| [dsh](../../../app/backend/src/isolation/dsh/) | 多连接，官方授权、Key、获批端点与协议、工具验证和余额 | 本机 npm 树和 Node 与 PyPI 托管 wheel 分开核验，包版本与 CLI 版本分开。[格式 3 首版](../../技术验证/DeepSeekHarness接入验证.md#3-包与发布条件)仅在通过隔离验收的环境提供 |

### 插件交付物与调用入口

按下面的依赖方向拆分，避免加载注册表时进入 HTTP 服务、执行隔离或维护命令。声明见 [harness_plugins](../../../app/backend/src/harness_plugins/)。已有实现可直接被声明引用，无须先搬动整套模块。

| 位置 | 实施约定 |
| --- | --- |
| `harness_plugins/contracts.py` | 放 `HarnessSpec`、组件、能力、动作和下表约定的类型。只依赖公共值类型，不能导入具体插件或应用启动器 |
| `harness_plugins/<id>/spec.py` | 导出一份 `SPEC`，引用本插件的工厂与受审实现。注册时只构造值对象。具体隔离模块在首次受控调用时加载 |
| `harness_plugins/registry.py` | 将每个 `SPEC` 加入 `BUILTINS`。生产装配验证一次后显式传递同一目录。测试替换目录须整套重建派生表，禁止修改生产全局对象 |
| 前端、维护和测试 | 前端已有表单、图标按键复用。新专用资源按 ID 放入插件资源目录并在构建时索引。维护与测试按同一 ID 查实现和样本，不维护第二份名单 |

| 适配器入口 | 参数、输出与失败边界 |
| --- | --- |
| 工作区 | `make_adapter(runtime, broker, tools)` 提供现有 `AgentProvider`，沿用 `check / validate / open_for / generate / release / close` 的签名及异步约定。选择 ID 和 native 模型的双向映射必须限定到当前用户和连接。取消走现有任务取消与清理路径，释放失败不影响其他插件 |
| 隔离 | `Driver` 的 `adapter(h)` 用目录解析。必需的支持检查、连接探测和生成沿用 [Driver](../../../app/backend/src/isolation/driver.py) 的参数及上下文。按声明分派 `login / rotate / verify / report`，每次均在宿主授权和占用范围内。用量订阅和主动余额查询分别声明，不推断对方可用 |
| 程序 | `spec.program` 声明入口、组件、依赖和启动类型。[inventory](../../../app/backend/src/account_programs/inventory.py) 的 `discover` 和 `resolve` 按受审布局处理候选与依赖，[资格检查](../../../app/backend/src/account_programs/qualification.py) 比对整组身份，宿主保管路径并在隔离中复核 |
| 维护 | [registry.discover](../../../scripts/harness/registry.py) 读取 `spec.release.profile`， 按目标和平台返回候选或明确的无变更、无支持、失败原因。沿用 [Release](../../../app/backend/src/harness_versions/metadata.py) 的版本、组件、归档、兼容范围及来源语义。归档校验和受控测试产生[报告](../../../scripts/harness/reports.py)，公共审核程序只接收可复核数据 |

### 接入自动兼容性检测

安装与管理员确认程序共用[断网探测](../../../app/backend/src/isolation/probe.py)。默认在临时沙箱读取版本。协议有额外要求时，在 `Program.probe` 注册按需加载的异步回调，参数为受控程序与已观测版本。ACP 插件可以复用 `initialize_acp`，只核对必要协议、身份和认证能力。禁止在探测中读用户登录、外发问题或创建完整验收任务。托管发行仍在开发与发布阶段审核签名和平台资格。

### 复用手动回填登录

适用于 CLI 输出官方授权地址、用户在原设备回填完整 HTTPS 链接、CLI 以 S256 PKCE 交换授权码的多连接插件。参考 [Antigravity 声明](../../../app/backend/src/harness_plugins/antigravity/spec.py) 和[换用另一域名的最小测试](../../../app/backend/tests/harness_contract/test_runtime.py)。

1. 在 `HarnessSpec` 声明 `routes="key"`、`methods=("login", "api_key")`、`login_host`、`login_path`、固定的 `login_redirect`、`login_kind`、`login_provider` 和 `key_profile`。注册后在仓库根运行 `uv run app/frontend/generate_harness_index.py`。通用表单、Mock 和真实回填从生成的索引取值，专属提示可放在[表单文案](../../../app/frontend/src/components/settings/connections/choices.ts)。`features.subscription` 控制额度订阅，只有实现该能力才开启。
2. 隔离驱动继承 [AuthorizationCode](../../../app/backend/src/isolation/authorization_code.py)，在 `check_request` 限定客户端、请求字段和授权范围，按需在 `check_extra` 验证回调附加字段。展示前构造一次，回填时调用 `complete`，只在固定令牌出口校验字段后调用 `consume`。共用层校验地址、一次性 state、授权码、客户端与 PKCE，厂商协议见 [Google 示例](../../../app/backend/src/isolation/antigravity/google.py)。
3. 实现 `supports_login / login / inspect / rotate / generate`。用独立私有目录核实外部身份，变化的授权只通过同身份的 `Result` 交给宿主轮转。认证、模型发现和生成分别限制出口。实际调用绑定本轮选择与工具授权，禁止借用其他连接。
4. 运行插件契约及凭据、隔离专项，覆盖错误回调、重放、续签拒绝、跨用户、模型目录变化与工具越权。用真实 CLI 加合成上游核对协议，单独记录真实服务与平台验收。

### 代码边界

- 目录枚举替换 `personal_credentials/models.py`、`account_programs/models.py`、`harness_versions/metadata.py`、`identity/contracts.py`、`workspaces/gateway.py` 和前端旧名单。输入先校验 ID 格式，再由目录限定可作当前操作的对象。历史读路径不能依赖当前注册。检查 [系统库](../数据库设计.md#系统库与插件目录) 的种行、端点约束、审计和移除后的禁用。
- [凭据](../../../app/backend/src/personal_credentials/vault.py) 的连接数量、[个人路由](../../../app/backend/src/personal_connections/routes.py)与 `profiles.py` 的登录、[程序路由](../../../app/backend/src/account_programs/routes.py) 的路径与安装 DTO、`isolation/process.py` 的启动组合移入相应实现或声明。宿主仍负责事务、授权、沙箱、出站和文件归属。使用经过注册校验的固定动作，旧路径作为别名进入同一策略，路由冲突阻止启动。
- 在 [workspaces/provider.py](../../../app/backend/src/workspaces/provider.py) 将 `selection()` 的历史编码、来源及工具判断委托给适配器。`capabilities()` 不再用同一连接的第一条模型猜测默认组合，原生默认不明确且组合不唯一时保持空值。旧选择仍按原 ID 验证。
- 适配器返回 [Provider](../../../app/backend/src/workspaces/provider.py) 已使用的选择 ID、模型条件、费用和用量字段。`workspaces/usage_watch.py` 按声明过滤可订阅集合并用绑定参数查询，空集合直接跳过，禁止 SQL 内品牌列表。无额度接口不轮询，读数失效不伪造零值。不同用户、连接、程序与授权代次继续隔离。
- [设置前端](../前端架构设计.md#平级-harness-前端)的图标和特有交互由包内静态资源按键装配。公用表单和通用图标可直接复用。禁止后端返任意组件代码。将生成类型、Mock 和正式目录逐项核对，缺失处理器为构建失败。

## 3. 数据与调用

1. **读取**　[能力接口](../接口设计.md#平级-harness-契约)返回列表，调用方按 ID 取目标项。导航展示全部获准配置的插件，发送选择器取可用组合，历史读取允许找不到插件。无目标时显示待选择，无上次选择仅预选唯一可用项，上次失效仍保留。新版待选根可为 null，旧记录按 HB-08 处理。
2. **保存**　[个人偏好](../数据库设计.md#平级-harness-偏好)使用各自默认组合与隐藏集合，初始和新增全选。每人仅一次首次确认，分支摘要不受问答隐藏过滤。仅使用[账号页面契约](../接口设计.md#账号页面契约)。模型选择引用保留必要的连接与来源。标题、分支摘要、节点偏好和任务快照分别解析显式目标。插件不直接写公用设置表。
3. **执行**　工作区为每个 ID 建立同等的 Provider、队列和会话池。问答、重试、重生成、标题、摘要、压缩、工具和用量订阅均按目标解析。权限变化依[程序与许可](Harness接入与会话管理.md#程序与许可)撤权。拒绝未知目标，保留原稿。权限或身份改变后不得自动重发或改投。
4. **呈现**　账号设置、模型与搜索、首页、输入框、子首问、重生成、用量与历史使用同一能力选择器。共用[设置页面](../UI设计规范.md#平级-harness-设置)，由声明选择登录控件、模型分组、编辑及验证操作。适配器只补充特有字段和事件转换。

## 4. 程序与发布

**程序操作**　沿用[管理入口](../接口设计.md#93-现有路由收口)及[就绪状态](../../../app/backend/src/account_programs/README.md#隔离资格与升级)。检测只生成候选。安装、更新、回退先校验权限和目标，按 ID 取得维护权，检查所有用户占用，锁外暂存并断网复验，提交前复核身份、程序指纹、清单、权限及占用，原子发布后刷新能力。失败或切换前取消仅清理本次暂存。卸载同样检查占用和文件归属。全局与个人停用优先撤权，不排在升级后等待。签名允许安装，平台执行资格另验，启用不授予个人登录。

**组件与资格**　每个组件声明稳定键、用途、是否必需、允许来源、依赖键及受审启动方式。按依赖顺序检查，缺一个必需项就不能启用。把 [inventory](../../../app/backend/src/account_programs/inventory.py) 中的候选来源、入口布局和配套依赖解析分发给 `program`，路径归属、临时副本、摘要复核和提交仍在宿主。将 [qualification](../../../app/backend/src/account_programs/qualification.py) 对特定名称的脚本判断改成对声明布局与独立受审资格记录的核对。须精确匹配平台、程序版本与摘要、启动方式、运行时和所有配套组件，缺记录时保持不可执行。

**统一操作顺序**

| 动作 | 前置条件 | 成功与失败 |
| --- | --- | --- |
| 检测、复用 | 按 [AC-36](Harness验收与发布.md#权限改造清单) 两种入口的管理员均可确认，候选短时有效，选择时复验来源和内容 | 检测不自动选择，复用只读程序副本，解除关联不动原件。连接检查与版本检查独立 |
| 安装、补组件 | 声明平台、来源、依赖和清单均有效，按程序合并并发任务 | 无包明确说明。仅首装或补缺时遇到确定的缺包或不兼容可依次尝试最多两个已审备用。校验失败、权限不足、超时和取消禁止换版 |
| 更新、回退 | 必须使用本次管理状态生成的目标。所有用户的登录、队列与进程都不占用 | 只允许推荐组合或上一个仍合格的本机组合，逐组件复核并整组切换。忙返回 409，不显示他人身份。禁止自动降级或静默改版 |
| 卸载 | 空闲，目标归属、内容及引用均通过复核 | 停止使用被移除组合，只删除已确权且无引用的托管文件。保留个人偏好、连接、历史与外部程序。失败保留未确权文件并报告原因 |
| 全局与个人启停 | 全局由已登录管理员操作，启用要求 ready。仅从关到开时，按会话身份同时为操作者本人启用。全局停用保留所有个人开关，停用期间不能个人启用 | 提交时复核策略修订和程序指纹。停用立即撤销相应任务、回调、缓存和进程权限，再启用重新检查，不恢复过期授权 |

**验收与发布**　[AC-36](Harness验收与发布.md) 在每项声明增加执行布局、兼容标识、官方可复现组合与测试集合，四者走同一流程。运行时资格由实例快照统一提供，项目推荐安装许可单独验证。

**版本维护**　公共命令按 ID 和平台选取目标。保留既有签名格式的读取、信任根、修订下限、缓存和停用记录，格式差异由清单读写模块消化。共享清单修改一项必须保留未审核的其他项原值。每次检查按实际清单去重，沿用 HV-05 的自动检查间隔。 尚未签发独立清单的目标仍进入发现、检查和报告。沿用 [baseline](../../../scripts/harness/reports.py) 以已核验的格式 1 为首次审核基线，不复制其中的推荐或停用条目。首份独立清单签发后只接受本清单的基线，缺失或验签失败均不可回落。

**命令与 CI**　可执行命令、基线和发布步骤见[维护说明](../../../scripts/harness/README.md)。首次独立签发要保留首次发布记录，同步将对应声明的 `published` 置真。

- [CLI](../../../scripts/harness/__main__.py) 的 `list/audit/summary/draft` 统一接受 `--harness <id>`，`list/audit/summary` 支持 `--all`。旧 `--antigravity`、`--dsh` 及默认格式 1 参数在入口转换，不再派生品牌专用工作流。保留 `approve` 对草稿摘要、基线和授权的复核。共享清单按 `catalog_id` 串行签发，另一份草稿碰到基线推进须重建。
- 在 [harness-versions.yml](../../../.github/workflows/harness-versions.yml) 让枚举步骤从同一目录输出任务集合，平台映射复用 [reports.PLATFORMS](../../../scripts/harness/reports.py)，报告和缓存按 ID 与平台分开，产物路径为 `reports/{id}/{platform}.json`。PR 跑离线契约，定时和手动工作流复查上游，元数据检查不能代替受控原生测试。禁止来自未审核代码的产物进入签发。
- [上游查询](../../../scripts/harness/registry.py) 的 `latest / sources / extract` 按 `release` 分派。[验证](../../../scripts/harness/audit.py)按单个 ID 和平台运行，汇总时对照枚举的完整任务集合，不能因首个失败漏掉其他项。[报告](../../../scripts/harness/reports.py)的 `baseline / summarize` 和[审批](../../../scripts/harness/approve.py)的 `prepare / draft / review` 从目录解析清单归属，移除内部品牌布尔参数。原格式的校验、密钥轮换和签发规则保留。

1. 定时和手动触发从同一目录生成「插件 × 平台 × 架构」任务。按声明发现上游候选、复查现有下载源和依赖组合，单项失败仍汇总其余结果。
2. 无个人账号和签名权限的隔离 CI 运行公共契约及适配器专测。沿用[报告](../../../scripts/harness/reports.py)的归档、原生、集成、恢复四类证据，标明模拟、实包与缺测。缺证或仅查元数据的目标不能进入推荐。
3. 维护者核对提交、基线、兼容范围、组合、平台、文件摘要与有效期，逐项接受后生成草稿。签名前再核对已审草稿与文件，签名环境不执行候选。拒绝、过期、基线或文件变化必须重新审核。续期、撤下、明确停用同样留痕。
4. 只发布已签清单及公钥。未通过平台保持原推荐，无原推荐则无托管包。用旧客户端复查更新、拒绝过期和低修订清单、区分撤下与停用。发布不自动替用户安装。执行资格仍按 [MU-07](../../技术验证/多用户管理与身份认证系统验证方案.md) 单列。

## 5. 实施顺序

各步在同一候选版本内完成。未通过数据与权限测试前不要让部分迁移后的程序接管已有实例。每步保留验收记录，注明版本、测试命令、实际环境与未验项。

| 阶段与依赖 | 交付内容 | 退出条件 |
| --- | --- | --- |
| P0 基线 | 记录两条迁移链、旧 HTTP 样本和四个适配器的脱敏测试数据。建立[公共测试入口](../../技术验证/Harness插件契约测试方案.md#5-执行入口)，先复现首项、旧首次确认与展示差异 | 旧样本能在隔离副本重放。将目标失败与已有回归分开列出 |
| P1 依赖 P0 | 实现 §2 静态目录、注册校验及启动模式。先接原实现，生成类型和能力清单，测试可注入空表与第五插件 | HP-01，声明、路由、前端、维护和测试枚举可对账 |
| P2 依赖 P1 | 实现 s0003、0014 与[偏好迁移](../数据库设计.md#偏好转换与回退)，更新库版本校验、备份和恢复。完成新旧设置读写转换及能力接口 | HP-02、03，实测旧库、故障中断、重新打开、备份和恢复，未触碰真实实例 |
| P3 依赖 P2 | [后端](../后端架构设计.md#平级-harness-后端)去主项，统一建树、受理、连接、额度、任务与撤权。检查所有启动路径、退出和恢复 | HP-05～08，含无 Codex、无目标、双用户及授权过期 |
| P4 依赖 P2 的接口 | [前端](../前端架构设计.md#平级-harness-前端)类型、Mock、选择器、设置与输入框。可与 P3 并行，联调依赖 P3 | HP-02、04、05，桌面及窄屏核对权限、旧页面和空根 |
| P5 依赖 P1，联调依赖 P2～4 | §4 程序生命周期、四者离线预检、CI 任务、报告和审核命令。按平台分离程序与执行资格 | HP-08～11，覆盖无 dsh 推荐包，临时签发实验证明不能绕过审批 |
| P6 依赖 P0～5 | 加入、换序和移除第五个隔离测试插件，跑全量回归，核实生产目录只有四者。同步前后端和维护 README、版本记录及实际验证证据 | HP-12 与全套公共契约通过，按[分开放行规则](../../技术验证/Harness插件契约测试方案.md#4-证据与放行)报告。旧设置兼容已取消 |

**启动与脚本**　将 `CURIO_PROVIDER` / `--provider` 的生产模式统一为 `registered`，原 `codex` 仅作为生产模式别名，`fake` 必须显式指定且不能成为生产回退。同步 `db.py`、`main.py`、`.env.example` 和 Linux、macOS、Windows 启动脚本及测试夹具。P5 用按注册目录离线枚举的预检替换三端 `setup` 对 [prepare_codex.py](../../../app/backend/src/prepare_codex.py) 的单项调用。逐项报告随应用交付的推荐组合、缺清单、未获资格或过期，不访问个人数据、不下载、不自动安装。单项缺失允许应用启动。普通与加速脚本均验。

**第五个插件的最小变更**　添加规格与适配器，声明组件、能力、来源、平台和受限表单，引用已有或提供专属的实现、图标及样本。在 `BUILTINS` 登记一次并重建派生文件。通过 HP 套件后随应用发布，实际程序按 §4 另行审核。新增协议需要的专用逻辑放在插件内。只有新增公共能力类型时，才扩展契约、宿主保护和对应正反测试。

从仓库根运行 `python3 app/frontend/generate_harness_index.py` 重建表单索引，再在 `app/backend` 运行 `uv run --frozen python src/schema.py` 和[契约回归](../../技术验证/Harness插件契约测试方案.md#5-执行入口)。登录协议按 `routes` 绑定固定请求体，`key_profile` 封装 Key，`driver()` 延迟加载受审驱动。既有发布类型为 `npm_pair`、`github_cli`、`google_cli`、`wheel`。新增来源、包结构或登录协议须带上对应受审实现和负例，目录登记不授予任意下载或执行权限。

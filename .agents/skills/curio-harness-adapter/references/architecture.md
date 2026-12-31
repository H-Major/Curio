# 声明与扩展边界

输入框改选统一走 Composer → settings.rememberChoice → PATCH /settings 的 `composer_choice`。项目与账号范围见[默认组合](../../../../docs/产品设计/Harness平级插件架构PRD.md#各-harness-的默认组合)。空输入框跨工具目标另走 useQuestionDraftSync，回归看 SW-07 和 test_composer_selection_without_question。

## 从最接近的组合出发

> [AC-41 统一 ACP 入口](../../../../docs/系统设计/专题设计/ACP协议代理.md)已接入。先核对[能力范围与证据](../../../../docs/系统设计/专题设计/ACP协议代理.md#当前实现与限制)。区分业务层的统一客户端、代理向上声明的能力、原生程序实际支持的操作。优先转发，缺项在代理内部补齐，使用协商过的 ACP 扩展。新能力不在业务层直连厂商 API。只有正式接口不足时才可用[当前版本已验证的内部接口](../../../../docs/系统设计/专题设计/ACP协议代理.md#内部接口的版本验证)补齐精确 Fork，不能将普通问答通过当作接口已验。

从[统一客户端](../../../../app/backend/src/acp_proxy/client.py)查协商和响应校验。[受管代理](../../../../app/backend/src/acp_proxy/managed.py)按本次授权绑定登录、模型、额度、探测、派生和问答，新增管理方法须有独立能力名与受限处理器。[开发代理](../../../../app/backend/src/acp_proxy/native.py)转发原生 ACP，按回放位置选择实现。插件在 `Launch` 提供身份依据和可选补齐接口，业务层不传原生地址。

先对照 [HarnessSpec](../../../../app/backend/src/harness_plugins/contracts.py) 和 [Registry](../../../../app/backend/src/harness_plugins/registry.py)。分别挑选连接、运行协议、程序布局的例子。不要把一家厂商的登录地址、计费假设或版本限制复制给另一家。

| 现有声明 | 可复用的模式 | 特别核对 |
| --- | --- | --- |
| [Codex](../../../../app/backend/src/harness_plugins/codex/spec.py) | 单连接、设备码、浏览器授权、Key | CLI 与 ACP 适配器配套，Node 为外部依赖 |
| [OpenCode](../../../../app/backend/src/harness_plugins/opencode/spec.py) | 按提供商分组，匿名、Console、供应商 Key、自定义端点 | 同名模型的来源与计费，档位参数来源 |
| [Antigravity](../../../../app/backend/src/harness_plugins/antigravity/spec.py) | 多连接、固定 HTTPS 回填、Key、可选握手 | 订阅和 Key 使用不同目录与生成出口 |
| [DeepSeek Harness](../../../../app/backend/src/harness_plugins/dsh/spec.py) | 本机回环确认、Key、自定义协议、余额 | 本机 npm 与托管 wheel 的入口和依赖不同 |
| [WorkBuddy Code CN](../../../../app/backend/src/harness_plugins/workbuddy_code_cn/spec.py) | `routes="native"`、`native_sources` 及桌面 SDK | 自动启用与用户停用走公共路径，程序只从本机安装导入，账号不复制 |

## 最小改动路径

1. 新建 `app/backend/src/harness_plugins/<id>/spec.py`，导出 `SPEC`。声明稳定 ID、展示名、`Features`、`Program`、`Release`、连接方式、`resources` 和选择 ID 函数。`driver()` 在调用时才导入协议适配器。用 `Program.environment` 逐项列出驱动写入的变量，额外的 TLS 信任路径变量用 `ca_variable`。遵循[平台执行接口](isolation.md#平台执行接口)。加入 `registry.BUILTINS`。检查注册时没有读取用户目录、加载 SDK 或启动进程。
2. 在 `app/backend/src/isolation/<id>/` 实现[受管代理](../../../../app/backend/src/acp_proxy/managed.py)实际调用的入口。`supports(program, profile=None)` 和 `supports_login(program)` 先检查兼容组合。`inspect(ctx, secret)` 返回 [Result](../../../../app/backend/src/personal_connections/driver.py)，`generate(ctx, secret, turn)` 通过回调交付。按能力实现 `login / rotate / verify / report`。程序不支持某方式时同步收窄页面可用项。
3. 沿用 [Provider](../../../../app/backend/src/workspaces/provider.py)、[个人路由](../../../../app/backend/src/personal_connections/routes.py)、[权限映射](../../../../app/backend/src/route_access.py)和[程序管理](../../../../app/backend/src/account_programs/README.md)。保留既有选择 ID 和历史读路径。用户界面展示本人可用能力，不从插件排序、图标或名称推断功能。
4. 声明影响前端时运行 `uv run --frozen --project app/backend python app/frontend/generate_harness_index.py`，核对[生成索引](../../../../app/frontend/src/lib/harnessIndex.json)。共用[表单与地址校验](../../../../app/frontend/src/lib/personal.ts)、[连接选项](../../../../app/frontend/src/components/settings/connections/choices.ts)、[请求](../../../../app/frontend/src/api/personal.ts)和 [Mock](../../../../app/frontend/src/api/mock/personal.ts)。检查管理、个人、模型选择、不可用提示与恢复入口。API 变化同步 Schema 和类型。

## 发现现有契约表达不了需求时

- 同系列程序能独立安装、升级和授权时，先核对[同系列产品边界](../../../../docs/系统设计/专题设计/Harness平级插件架构.md#桌面-sdk-与同系列产品)。共用驱动工厂，分别声明产品、来源和授权。若只有本机复用，核对 [Registry](../../../../app/backend/src/harness_plugins/registry.py) 对连接数、方法集合与发行格式的联动限制。仅原生来源用 `native` 和空 `methods`，跳过手工连接路由。没有独立发行包的桌面 SDK 采用 `desktop_sdk`，不声明推荐包。用[双产品样本](../../../../docs/技术验证/Harness插件契约测试方案.md#桌面-sdk-补充样本)核对升级与撤权互不影响。
- `routes` 现在同时约束 `methods`、单连接与回调。`key` 表示手动回填加 Key。只支持 Key 的新插件若声明成 `key` 会虚构登录能力。应先为真实组合补公共契约、DTO、权限和[表单生成](../../../../app/frontend/generate_harness_index.py)，用陌生 ID 证明复用。
- `release.profile` 约束入口、组件和来源。二进制外形相同不足以套用另一厂商的下载或审核逻辑。检查[程序与发布](installation.md)。
- 同一协议的字段改名、模型分组和终止事件差异留在适配器。遇到宿主必须了解的新能力，优先扩展声明与共用处理器，用旧插件和最小新样本证明兼容。只重构本次遇到的阻碍。

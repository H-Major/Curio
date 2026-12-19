# DeepSeek Harness 接入与设置

V1.0 · 2026-12-18 · AC-21e 开发版已接入 · [用户流程与验收](../../产品设计/DeepSeekHarness接入与设置PRD.md) · [接口](../接口设计.md#deepseek-harness-扩展) · [本机与业务数据](../数据库设计.md#deepseek-harness-连接与模型) · [实测边界](../../技术验证/DeepSeekHarness接入可行性分析.md#1-实测范围) · [工作台联调](../../技术验证/DeepSeekHarness接入验证.md)

目标是让只配置 dsh 的用户从空白工作台走到第一条回答，也能和其他 Harness 混用。四项产品选择已确定。下文规定开发顺序及失败行为。已有模拟结果不能代替用户登录、真实工具和分平台验收。

## 1. 程序和进程

[dsh_cli](../../../app/backend/src/dsh_cli/)，在 [api.py](../../../app/backend/src/api.py) 按 `dsh` 注册独立 [AgentProvider](../../../app/backend/src/providers.py)、管理路由、队列、会话池和关闭钩子。参考 [Antigravity](../../../app/backend/src/antigravity_cli/) 的生命周期和[跨设备管理权限](../接口设计.md#antigravity-与-deepseek-harness-管理权限)。普通启动不下载、不打开浏览器、不运行个人配置。无可用程序时仅禁用本适配器的执行，设置和已有历史仍可访问。

| 环节 | 做法 | 失败行为 |
| --- | --- | --- |
| 发现 | 按[程序选择表](../../产品设计/DeepSeekHarness接入与设置PRD.md#程序如何选择)解析实际可执行文件、启动脚本、平台、配套运行时与安装根。按真实入口去重，保留桌面来源。手动和自动用相同校验 | 同名无关程序、任意包装脚本、链接越界、跨系统或依赖不满足时跳过，说明如何改选 |
| 探测 | 按[各平台入口](../../技术验证/DeepSeekHarness接入可行性分析.md#2-怎样找到能用的程序)验证来源。Windows 桌面包只允许核实过的 Electron 和 CLI 组合。用空白临时目录、参数数组、超时与进程树回收执行版本和受控会话探针 | 只打开 GUI、扩展缺失、返回模型却无法限制工具均不可用。程序变化暂停使用，重新确认后复检 |
| 启动 | 显式设置独立 HOME、DSH_HOME、工作目录、缓存和受限环境变量。用实际入口执行 `dsh --profile acp --patch <本应用生成的配置>`。禁止继承个人插件、启动注入项、项目指令、其它 Key、环境文件及默认服务地址 | 启动前核对指纹、扩展、授权和实际沙箱方式。核对失败不交付凭据、用户输入和文件 |
| 会话 | ACP v1 依次 `initialize → session/new → session/set_config_option`，核对路由、模型和可调档位后才允许 `session/prompt`。用 `session/cancel`、`session/close`，限时关闭标准输入并回收残留进程 | 取消、断线或执行情况不明时撤权、废弃会话并保留任务状态。下次只从 CurioTree 有效历史重建 |

每个活动分支拥有独立进程和配置。探测、登录、模型验证、标题、摘要各用短生命周期进程。启动前确定用途，问答不挂载个人主目录。扩展和配置由版本受控的应用资源生成，先用无密钥探针验证相同运行组合，再限定正式进程的授权范围。登录进程与模型进程不共用配置。

## 2. 添加连接和本机导入

### 官方登录与手填 Key

1. 在当前设备发起独立登录后，由专用进程加载[官方账号服务](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/account/deepseek-account/src/index.ts)及[回调服务](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/host/webserver/README.zh.md)。以本机回环临时地址调用 `startSignIn`，仅在本次授权期间接收 `/oauth/callback`。保留官方 state、PKCE、来源、路径与有效期校验。禁止启动对外的个人 Web 服务、代理管理页面或开放其它 RPC。
2. 浏览器完成官方授权后，由账号服务调用 `getProfile` 核实稳定用户 ID。当前设置页显示脱敏身份，确认后才移动到独立授权目录。取消、超时、应用退出时关闭监听并回收临时授权。WSL2 需测试 Windows 浏览器回调。无法安全回调时明确说明，保留复用和手填入口。
3. 手填官方 Key 只进入[官方 Key 路由](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-deepseek-api-key/README.zh.md)。官方账号只进入[账号路由](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-deepseek-account/README.zh.md)。固定各自官方服务，关闭其他路由和自动回退。授权检查只能使用相应身份，不能因账户有余额推定任意模型可用。

### 从本机导入

用户点击「从本机导入」后按后端当前用户的 `DSH_HOME` 或 `~/.dsh` 查找。只接受已知目录内的常规文件，不跟随越界链接。限制文件大小、条目数和嵌套深度，静态解析 YAML 数据，拒绝重复键、自定义标签、别名展开、插值、动态 include 及需执行代码的内容。禁止载入用户插件、执行配置或扫描整机环境变量、钥匙串、浏览器与项目文件。

| 支持的输入 | 识别和确认 |
| --- | --- |
| [本地凭据文件](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/credentials/credentials-local/README.zh.md) `.credentials.yaml` v1 | 官方 Key 取 `refs.DEEPSEEK_API_KEY`。个人登录只认 `records["deepseek-account-platform/default"]` 中已知结构的 `grant`，核对版本、官方 issuer 与 token。只在独立临时环境核实官方身份。未知格式、设备记录和第三方登录不导入 |
| [启动配置](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/boot/app-boot/README.zh.md) | 每个 profile 单独处理 `profiles/<name>/cordis.patch.yml`，之后应用 home 的 `cordis.patch.yml`。仅提取已知服务的声明字段。按上游覆盖顺序解析，不能跨 profile 拼接地址和密钥。无法唯一确定时标记需手填 |
| [Messages](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-deepseek/README.zh.md) 和 [pi-ai](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-pi-ai/README.zh.md) | 识别 `llm-deepseek` 的兼容地址、`llm-pi-ai` 的 `config.providers` 以及声明式 `@deepseek-ai/dsh-llm-pi-ai/provider`。提取路由名、协议、地址、模型、容量和已知档位。支持 `openai-completions / anthropic-messages`。需任意请求头、脚本或未知协议时只显示原因 |
| 自定义服务授权 | 仅按该路由显式的 `apiKeyEnv` 查同一凭据文件的 `refs`。没有显式引用才检查对应 [pi-ai 记录](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-pi-ai/src/auth.ts) `records["llm-pi-ai/<route>"]`，只认 `kind=api-key` 且只有单个 `key` 的已知结构。不解析环境注入或 OAuth。官方专用凭据不转交自定义服务。缺引用时提示手填，明确无鉴权的服务可以免 Key |

**预览到使用。** 预览不向自定义地址发请求，不试问。按配置来源、路由和目标去重，对候选生成随机短期标识，私下绑定管理会话、程序指纹、来源、解析结果和凭据摘要。确认及每次新任务交付前重读所选项，按字段比较，源文件内其它无关项变化不影响已选项。只把本次需要的一项授权注入临时私有凭据范围。登录退出、换号、换 Key 或路由被替换时先失效，再让用户复核。禁止向源配置写入登录刷新结果。

### 自定义地址

- 将 `openai_chat` 映射到 `openai-completions`。基础地址如 `http://127.0.0.1:8080/v1`，追加 `/chat/completions`。`anthropic_messages` 映射到 `anthropic-messages`，基础地址为服务根或网关前缀，追加 `/v1/messages`。保留网关路径，去掉末尾斜杠。输入完整请求地址或会重复拼接版本段时提示修正并展示预览。
- 仅支持绝对 HTTP(S) 地址。本机和私网自部署可用 HTTP，提示明文传输。外网使用 HTTPS。拒绝用户信息、查询串、片段、控制字符、含糊路径、凭据式地址与自动跳转。以实际生效的协议、主机、端口和路径前缀绑定凭据，校验解析后的目标，禁止越界发送。原生客户端无法保证时由受控传输层校验，未通过该项测试的路径不可用。
- 每个连接生成独立路由，只保留确认的模型与必要字段。对无密钥服务显式清空环境凭据发现来源。服务目录不完整时保留手填模型。用条件明确的回环服务验证两条协议的完整 URL、请求头、模型名、思考参数及拒绝重定向，检查其它服务收到零请求。

## 3. 能力和节点

**认证和可用性。** `initialize`、目录可见、身份核实、推理成功分别记录。覆盖默认 `validate` 并同步首问和选择器判断。下面的可选条件还须满足程序有效、连接启用、模型可用、来源授权及本次执行权限。

| 连接状态 | 认证与页面文案 | 能否用这条连接发起问答 |
| --- | --- | --- |
| 只有缓存模型、仍在登录或缺少必需凭据 | `unknown` 或 `unauthenticated`，显示「待登录」或「待配置」 | 否。提供完成登录或填写入口 |
| 已核实官方账号或已验证 Key | `authenticated`，显示「已登录」或「密钥有效」 | 是。模型能回答以实际成功记录为准 |
| 已配置 Key 但无独立验证接口 | `unknown`，显示「已配置，尚未验证」 | 是。可主动验证或直接发出首问，不试发后台问题 |
| 明确免 Key 的自定义服务 | `unknown`，显示「无需密钥」 | 是。凭据范围始终为空，不从环境补 Key |
| 已知授权被拒、来源变化或身份不符 | 明确失效为 `unauthenticated`，无法复核为 `unknown`。显示「需要重新确认」 | 否。失效状态优先于缓存和旧验证结果，不能改用其他连接 |

`harnesses[]` 的总体连接状态以是否有可执行选项为准。存在已验证凭据的可用连接时才可标总体已认证，只有免 Key 或待验证选项时保持未知。任何一条已认证都不能替其他连接通过检查。明确限额、限流、网络失败与认证失败分别提示，不删除有效身份。
- **模型设置。** 从实际 `configOptions` 获取模型及 `reasoning_effort` 的原生选项。固定档用 null。后端按选项 ID 解析连接，核对模型和档位。用 `usage_update` 更新会话窗口，未知上限按现有预算保护处理。模型或余额缺数据时显示未知，禁止虚构五小时、每周和每月额度。账号余额仅在连接管理状态展示。
- **执行冻结。** 在 [commands.py](../../../app/backend/src/commands.py) 和 [model_settings.py](../../../app/backend/src/model_settings.py) 核对新建、续问、子分支、重生成、原样重试、标题和摘要。受理与出队两次检查实际来源、冻结身份、权限、工具和运行方式。不得让仅修改别名改变任务去向。节点绑定的是 `dsh`，同一节点改选连接或模型按复用条件重建。
- **复用条件。** 在[既有条件](Harness接入与会话管理.md#复用与失效)上增加程序和扩展指纹、授权代次、连接、目标路由、原生模型、工具集合和实际隔离方式。改档时同一会话可在写入并读回一致后继续。标题、分支摘要和重建压缩独立禁用工具，沿用[按需压缩](../../产品设计/分支上下文按需压缩需求分析.md)。局域网来源跟随任务传给每个后台调用，不得被替换成本机来源。

## 4. 实时回答与停止

[实测](../../技术验证/DeepSeekHarness接入可行性分析.md#4-会话和实时输出)中 ACP 正文可能到步骤末才返回，必须结合受控扩展提供实时预览。[扩展](../../../app/backend/src/dsh_cli/bridge.mjs)在每个受控子进程的独立 ACP 管道上发送 `_curiotree/event` 通知。[接收端](../../../app/backend/src/dsh_cli/client.py)校验本次启动的随机值，不建立额外网络监听。禁止以标准错误日志拼接正文，不保存思考过程、原始工具参数或密钥。

1. 只收 `agent/assistant-stream` 的正文 `text-delta`。用任务、会话代次、尝试、步骤和递增序号区分事件。接收端维护已确认步骤正文与本步预览。旧代次、旧步骤和重复片段忽略，有缺口则暂停预览，等待本步权威文本。
2. 按步骤聚合 ACP `agent_message_chunk`，用扩展的步骤结束标志及 ACP 顺序核对。最终结果等于预览时不再追加，前缀一致只补后缀，撤销或不一致用 [run.replace](../接口设计.md#4-实时协议) 一次覆盖整轮可见正文。关闭步骤后才处理下一步，迟到分片不得回写。扩展断开且无法校对时终止并废弃会话。
3. 扩展 [scheduler.py](../../../app/backend/src/scheduler.py) 的正文回调，使追加和校正共用任务锁、`seq`、`partial_text`、检查点与订阅范围。同步 [contracts.py](../../../app/backend/src/contracts.py)、前端 [run.ts](../../../app/frontend/src/stores/run.ts)、预览和快照恢复。先完成校正再写成功版本。失败、取消或中断按现有规则保留带状态的可见残文，撤销的片段除外，不写入有效历史。停止后丢弃迟到正文和审批。
4. 关闭 `llm-retry` 及各路由隐式重试。只在确知尚未交付时允许调度器按现有规则重建一次。已交付或送达不明不能返回会触发自动重发的 `SESSION_LOST / CONTEXT_FULL`。用模拟服务计数验证断网、限流、取消、重连均不会重复提交可能计费的请求。

## 5. 工具与沙箱

[工具实验](../../技术验证/DeepSeekHarness接入可行性分析.md#工具必须在执行前受控)发现默认工具远超所需范围。受控补丁仅启用本次所需项。关闭不需要的 `tool-*`、通用 `mcp-resources`、子任务、命令、任意读写、任意网址抓取和用户插件。使用只读策略、`tools/pre-execute` 和 `ctx.tools.guard` 双重核对。先校验实际注册工具和守卫就绪，执行前再次核对，不能只依赖审批弹窗。

| 本轮授权 | 模型可见工具 | 放行条件 |
| --- | --- | --- |
| 普通文字、标题、摘要、历史压缩 | 无 | 无附件授权且搜索关闭。辅助任务一律无工具 |
| 仅附件读取 | `mcp__curiotree-attachments__read_attachment` | 由 [ReaderBroker](../../../app/backend/src/reader_broker.py) 生成当前会话的 MCP 配置。匹配任务、代次、资料 ID 和有效授权才单次放行。不走搜索审批 |
| 仅联网搜索 | `web_search` | 当前服务有已验证搜索来源，策略与本轮开关均允许。仅搜索，关闭 `web_fetch` 与附带原问题。复用调度器搜索审批，拒绝、超时、取消均不得访问搜索端点 |
| 两者同时开启 | 上述两项 | 该连接和模型已通过同轮验证。两套权限独立检查，任一项被拒绝不会扩大另一项权限。测试只在专门的已确认验证任务里临时开放待测项 |

ACP 审批按会话和 `toolCallId` 配对此前的 `tool_call` 名称与原始入参，只接受匹配的单次许可。缺信息、来源冲突或未知选项一律拒绝。按实际调用更新 `tool_activity`，所有退出路径撤权。搜索来源只允许使用当前连接有权使用的服务，例如经实际核实后，官方 Key 可以使用其对应的 Search API。自定义服务默认无搜索，不能借用官方账号。测试证明工具真实发生且结果进入同一问题，不能凭模型自述打勾。原生图像未验证时关闭，读取器不可用时按[附件规则](../../产品设计/文件处理PRD.md#43-附件读取与联网搜索)处理。

[dsh 适用系统沙箱](../../产品设计/Harness沙箱与安全设置PRD.md#3-设置与生效方式)。本机按当前安全设置选择实际运行方式，远端必须在可用系统沙箱下执行全部用途，仍需应用工具守卫。测试覆盖切换策略、进程复用、远端访问开关变化、运行前撤权和解析器隔离失败。程序校验、工具限制或身份检查失败时不能通过直接运行绕过。

## 6. 实施与验收顺序

| 顺序 | 可独立交付的工作 | 验证方法与对应场景 |
| --- | --- | --- |
| 1 | 在隔离环境固定 CLI、桌面端与受控扩展，建立两类模拟服务和可断流的 ACP 测试进程 | 真实程序分别运行探针、分片、工具拒绝、取消和受理不明用例。DSH-02、03、08、11 |
| 2 | 实现本机路由、私有存储、登录、导入和模型目录。注册 dsh 和管理面板 | 临时 HOME 构造多账号、多 profile、无密钥、格式错误与并发换号。两条服务核对收到的身份。打开页面不扫描个人凭据。DSH-01、05、06、07 |
| 3 | 接入调度、实时校正、分支、选择器、辅助模型、授权与沙箱 | 后端契约、前端单测、浏览器和独立远端设备联调。检查停止后残文、重连、导出恢复及其他 Harness 回归。DSH-07～12 |
| 4 | 按[版本管理](../../产品设计/Harness版本管理PRD.md#3-哪些版本能装)增加独立包解析、候选验证、签发工具和安装任务 | 按平台在无签名密钥的隔离环境执行实包。检查错误归档、预发布比较、镜像续传、更新和换回。无批准清单时安装保持不可用。DSH-04 |
| 5 | 记录分平台、分连接的真实验收与开放范围 | 经另行授权后用公开测试材料验证账号登录、Key、用量及同轮附件和搜索并核对出处。先通过至少一组真实 DSH-10。把自动化、模拟、真实服务和未覆盖项分别登记到[验证索引](../../技术验证/验证状态索引.md) |

若安装审核落后于本机入口，已通过验收的本机程序仍可使用。平台包、桌面发现、工具能力和账号授权分别按证据开放。不能用一个系统、某个模型或一次模拟的成功替代其他范围的验收。

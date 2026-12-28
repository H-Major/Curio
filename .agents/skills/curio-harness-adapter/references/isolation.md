# 原生进程、工作区与受管网络

[AC-50 工作台](../../../../docs/系统设计/专题设计/个人AI工作台.md)移除系统沙箱。服务与 Harness 使用同一系统账号。按身份、用途、工作区和调用阶段核对授权。工作目录、模型指令与受管出口均无法限制 CLI 自行访问主机。

| 阶段 | 可接触范围 | 容易遗漏的检查 |
| --- | --- | --- |
| 程序探测 | 临时配置、已审程序和必要依赖 | 不注入私人授权、扩展、问题或登录材料 |
| 登录、检查、续签、额度 | 本次操作的私有材料及相应官方接口 | 拒绝推理出口和无关账号。仅将允许写回的同身份变更交给凭据服务 |
| 本轮问答 | 已冻结连接、本人模型、提示和授权资源 | 排队期间换号、撤权、变更端点或替换程序后旧任务不得继续 |
| 恢复和分支派生 | 当前工作区、执行身份和指定成功回答的原生状态 | 受管插件只在新隔离区恢复。检查点可选、限量、与凭据输出及读取器互斥，禁止挂载共用 HOME。[平台与回收边界](../../../../app/backend/src/isolation/README.md#调用路径) |
| 标题、摘要、子任务 | 该任务单独获准的目标与数据 | 禁止隐式继承主问答的完整工具权限、其他会话或宿主环境 |

## 管理员开发项目

[管理员开发项目](../../../../docs/系统设计/专题设计/管理员开发项目.md)单独处理管理员主动绑定目录的正文。公网和本机已授权管理员可使用同一项目。普通聊天和体验使用各自的回答工作目录，标题与摘要按本次用途授权。凭据、目录、调用目标和工具权限仍按对应路径检查。

1. 从[绑定快照](../../../../app/backend/src/development/bindings.py)追到 [TaskAuthority](../../../../app/backend/src/workspaces/tasks.py) 和 [Developer](../../../../app/backend/src/development/provider.py)。确认角色、项目、受理时目录身份、模型和连接。目录是启动位置，实际文件范围由系统账号和原生程序决定。
2. [HarnessSpec.development](../../../../app/backend/src/harness_plugins/contracts.py) 可选工厂只配置本插件的 `Launch`（含可选的 `delivery` 与 `trace_adapter` 事件归一化钩子）。新提问按[项目级记忆](models.md#项目级记忆)选择本人连接，再从冻结的连接映射。旧 `@native` 请求沿用原生登录和设置。在 [host](../../../../app/backend/src/development/host.py) 统一启动，复用 [ACP 会话](../../../../app/backend/src/development/acp.py)、[结构化轨迹](../../../../app/backend/src/development/trace.py)、[原生交互和终端](../../../../app/backend/src/development/sessions.py)。服务使用独立系统账号时，另验程序可见性、登录目录和临时配置交付。
3. [目录与真实进程测试](../../../../app/backend/tests/test_development.py)使用临时仓库、实际 PTY 和替身 ACP。验证新插件时，用真实 CLI 和受控上游触发一次实际读写或后台工具，检查指定目录、文件内容、退出结果和工具回传。仅收到工具列表不能证明工具执行成功。见[四款实测](../../../../docs/docs-for-agents/开发日志/2026-12-24-10-管理员开发项目.md#原生程序证据)。
4. 复用可变的本机登录时，参考 [Codex](../../../../app/backend/src/harness_plugins/codex/development.py) 区分 `NativeConnection`、导入副本和委托账号。可用 `Launch.check_connection` 在会话初始化后、问题交付前复核身份，允许同账号续签。模型与思考强度交给 `Conversation.select`，保留用户默认值。Windows、Linux 和 WSL 普通聊天的本机订阅也走这个入口，`session/new` 仍传回答工作目录。用混合登录文件检查订阅和 Key 分离，macOS 普通聊天另核对受管入口。见[适用边界](../../../../docs/系统设计/专题设计/管理员开发项目.md#codex-本机原生连接)。

Windows 开发项目从 [原生执行器](../../../../app/backend/src/development/windows.py) 到 [工作进程](../../../../app/backend/src/development/windows_worker.py) 和 [ConPTY](../../../../app/backend/src/development/conpty.py)。先将实际解释器绑定到 Job 再交付任务。标准句柄仅在终端辅助进程中处理。开发项目的读取器由 `Backend.attachments` 按本轮令牌绑定，禁止直接将受管进程内的句柄当成本机 TCP 端口或共享令牌。

## 平台执行接口

- Windows 原生适配先读[执行与放行边界](../../../../docs/系统设计/专题设计/Windows原生适配.md#本次实现)。插件需要内部 HTTP 服务时用 `platforms.loopback` 同时生成客户端和 `Binding` 地址。并行启动管理进程要用 `separate_layout()` 分隔目录与端口。工具文案使用 `command_work` 或客体工作目录，禁止发送宿主暂存路径。未验证的直连、系统服务或宿主执行不能作降级。
- 受管调用使用[公共原生会话](../../../../app/backend/src/isolation/platforms/native/session.py)解析程序映射和按次配置。需要 Node 状态目录时由插件声明 Image.node_store，目录必须位于本次临时 HOME 内。
- 配套 CLI 的子进程管道和它启动的工具进程需要分别验证。若目标提供 `acp_exchange`，先核对对端 MCP 能力，再参考 [Tools](../../../../app/backend/src/isolation/acp_tools.py)转送给已注册的私有端点。不得把会话 ID、服务 ID 或工具令牌交给模型选择。见[拒绝和撤权样本](../../../../app/backend/tests/test_isolated_codex.py)。

- 先查[跨平台接入点](../../../../docs/系统设计/专题设计/跨平台执行解耦.md#后续接入点)。受管问答使用 `Platform`，开发项目走独立的 [Backend 与 Terminal](../../../../app/backend/src/development/host.py)。新增系统分别验证两条路径。终端实现须排空尾部输出再返回退出码，复用会话层的解码、幂等与撤权。保留部署机 sudo 规则中的工作进程路径。
- ACP 新建和恢复均使用 `target().paths.work`。计算工具把 `inputs` 作为解析结果，`attachments` 作为原附件副本目录，`outputs` 作为成品目录。按[替代平台用例](../../../../app/backend/tests/test_isolation_platform.py)核对提示中的路径与挂载，下载链接仍是相对路径。

- 按[分层说明](../../../../app/backend/src/isolation/README.md#平台执行接口)在驱动调用 `image(program)`、`target().paths` 和 `Process`。私有配置、命令、工具和工作目录使用隔离区路径，程序源文件使用已核验的宿主路径。登录材料只从已声明的 `read_files` 或 `collect` 取回。管理端请求用 `manager`。临时资料验证可复用 [sample_attachment](../../../../app/backend/src/isolation/verification.py)。
- 新协议在插件内声明目标和校验函数。公共 [Network](../../../../app/backend/src/isolation/egress.py) 交给平台的只有受控 `Binding`。新增操作系统实现一次 [Platform](../../../../app/backend/src/isolation/platforms/contract.py)，按[清单](../../../../app/backend/src/isolation/platforms/catalog.py)分别登记验收目标。禁止在平台判断插件 ID，禁止在驱动分支判断操作系统或直接启动进程。
- 用[替代平台和陌生程序](../../../../app/backend/tests/test_isolation_platform.py)检查互相独立，隔离行为再按[专项](testing.md)核对。包格式相同不能跨机器复用资格，模拟平台不能替代实机验收。

## 追踪一条外发请求

1. 从[任务票据](../../../../app/backend/src/workspaces/tasks.py)到 `Driver.verify_program`，核对授权、指纹和当前配置。`generate` 已持有公平调度名额，不重复申请。用 `ctx.authorize()` 复核耗时操作前后和交付时的权限。
2. [受管进程](../../../../app/backend/src/isolation/process.py)按调用准备凭据和工具。只有管理员普通正文经[选择器](../../../../app/backend/src/workspaces/provider.py)选入[原生会话](../../../../app/backend/src/development/personal.py)才可复用个人扩展。真实项目另外核对绑定。验收锁定受管路径和合成上游。
3. 在[出站代理](../../../../app/backend/src/isolation/egress.py)用 `Network / Service` 声明目标，按操作核对方法、路径、查询、请求体和认证，再构造 `Forward` 或本地 `Local`。登录、模型目录、推理、搜索分别限制。使用宿主提供的代理、解析与地址限制，禁止通配转发、跨目标重定向和任意本机地址。自定义端点绑定批准记录及修订，内网授权不得扩大到其他连接。
4. 新增展示字段按协议丢弃。涉及目标、费用、执行、数据读取或指令的未知参数，拒绝对应操作。校验实际内容和调用历史，禁止把 CLI 原始报文直接转发。日志与错误只含阶段、范围、原因码等必要信息。
5. 取消或撤权后停止交付、回收进程树和文件租约。临时目录由[私有标记与进程检查](../../../../app/backend/src/isolation/platforms/native/scratch.py)处理。核对正常退出、取消、意外中断和权限失败。

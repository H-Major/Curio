# Curio 接入 Google Antigravity 的可行性分析

2026-12-18 · V1.2 · 按[专项需求 V1.0](../产品设计/Antigravity接入与设置PRD.md)和[七项决定](../docs-for-agents/开发日志/2026-12-18-24-Antigravity接入与设置需求.md#答卷决策记录)更新首版范围，保留原调研结论。接入后的状态和限制以[实施验证](Antigravity接入验证.md)为准

**建议先复用本机 Antigravity CLI，缺少时提供一键安装。仅装桌面端的用户也走这条路径，装好 CLI 后再尝试沿用本机登录。** 这两种 CLI 来源可以共用一套接入代码。原生会话命名可以保留。接入前优先验证工具权限和会话隔离，再用真实账号核对登录与计费。

| 用户电脑上的情况 | 可行性 | 建议在「设置 → Harness 设置 → Antigravity → 连接」中提供的操作 |
| --- | --- | --- |
| 已有可用的 `agy` | 高，两个版本已通过模拟问答 | 显示来源和版本，用户启用后检查登录，无需重复安装 |
| 有 CLI 但未识别，或版本过旧 | 高 | 提供「指定程序」「重新检测」「恢复自动检测」。分开提示未找到、版本不支持 ACP、未登录 |
| 只有 Antigravity 桌面端 | 直接复用程序的依据不足。同系统登录有机会沿用 | 提示「已找到桌面端。还需安装命令行工具，安装后可尝试沿用本机登录。」保留手选 CLI |
| 两者都没有 | 按需安装可行，已有 Linux 完整包验证 | 提供「一键安装 Antigravity CLI」，安装后单独检查登录。配置项目和启动工作台时不下载 |

**本次调研的电脑**运行 WSL2 后端，发行版内已有 Linux `agy 1.5.30`，Windows 另装了 Antigravity App 2.41.1。接入后应优先选前者。沿用 [Codex](../产品设计/Codex本机复用与按需安装PRD.md#33-自动发现与手动指定) 和 [OpenCode](../系统设计/专题设计/OpenCode接入与设置.md#连接) 的边界，WSL 只用当前发行版中的程序和身份。Windows 浏览器打开页面也不改变这一点。

## 为什么首选 CLI

Google [官方 ACP 指南](https://antigravity.google/docs/ide/extensions/acp/)支持第三方客户端启动 `agy acp`，经标准输入输出传递消息。Curio 已有同一协议的客户端，可直接管理本机子进程，无需额外安装 Codex 的连接组件、启动桌面窗口或常驻代理。建议以 `antigravity` 注册为独立的问答执行方，用户在新会话或新分支里选用。

[服务条款第 6 条](https://antigravity.google/terms/)和[官方常见问题](https://antigravity.google/docs/faq/)明确允许第三方界面通过 ACP 使用未经修改的官方执行程序。登录、授权刷新和调用交给官方程序。Curio 不提取令牌、不调用桌面端私有服务、不把订阅转成通用模型接口，也不向多人共享个人权益。企业账户另核对组织协议和管理员策略。

| 备选方式 | 适用范围 |
| --- | --- |
| [非交互模式](https://antigravity.google/docs/cli/headless/) `agy -p` | 可做一次性诊断。连续问答优先 ACP，便于统一模型切换、取消和权限处理。失败后不换通道重发 |
| [Remote Control](https://antigravity.google/docs/remote-control/) | 供用户在官方界面远程操作已有实例。未找到可替代本机 ACP 的桌面端接入契约 |
| [Antigravity SDK](https://antigravity.google/docs/install/?tab=cli) | 按应用单独认证。若将来需要自建执行流程可另评估，本次目标是利用用户已有程序和登录 |

## 桌面端能复用什么

**程序、登录和历史要分开判断。** [OpenCode 桌面端](../系统设计/专题设计/OpenCode接入与设置.md#桌面端内置程序)随包提供可独立启动的 CLI。本次对照 [Google 下载页](https://antigravity.google/download/)核对了三份 Antigravity App 样本，都未发现官方文档所述、可以独立启动 `agy acp` 的程序。

| 样本 | 实际检查 | 结果 |
| --- | --- | --- |
| Windows 2.41.1 | 本机安装目录和可执行文件版本 | 主程序 `Antigravity.exe`，`resources/bin` 有桌面辅助程序和 `language_server.exe`，未见 `agy.exe` |
| Linux x64 2.42.0 | [官方压缩包](https://storage.googleapis.com/antigravity-public/antigravity-hub/2.42.0-6194469217894400/linux-x64/Antigravity.tar.gz)完整目录 | 主程序 `antigravity-app`，`resources/bin` 下只有 `language_server` |
| macOS arm64 2.42.0 | 分段读取[官方磁盘映像](https://storage.googleapis.com/antigravity-public/antigravity-hub/2.42.0-6194469217894400/darwin-arm/Antigravity.dmg)的 HFS+ 文件目录 | 有图形主程序、`agy-desktop-*` 辅助程序和 `language_server`，未见独立 `agy`。未在 Mac 上运行 |

这是所列桌面 App 的静态检查，未覆盖所有旧版、独立 IDE 或未来版本。现阶段不提供「使用桌面端」按钮。若以后官方提供独立 CLI，先校验来源和签名，在空配置里完成 ACP 握手，再按外部程序让用户确认。不要用图形启动器、语言服务器或相似文件名代替。

**优先沿用本机登录。** [Google 登录说明](https://antigravity.google/docs/install/?tab=cli)指出桌面端、CLI 和 IDE 扩展使用统一登录，CLI 会尝试访问当前系统用户的凭据存储。只有用户主动连接后，才让官方 CLI 在实际运行环境中检查。首次复用先展示账号，用户确认才建立连接。系统沙箱、WSL 或无桌面环境可能无法访问该存储。届时引导使用官方登录，支持的版本可用 `agy login` 或 `agy login --no-browser`。不放开整个用户目录、系统密钥环或会话总线来换取免登录。断开 Curio 只解除本应用绑定，不注销其他程序。

**账号和费用来源要说清。** 本次两个版本的 ACP 握手都提供 Google 登录、Gemini API Key 和企业平台三种方式。原建议先做 Google 登录。首版已确认同时支持个人 Google 账号与 Gemini API Key，支持保存多个独立连接，暂不接企业项目。免费或订阅额度取决于该账号的实际权限。API Key 走独立的 Gemini API 计费路径，不自动读取环境里的 Key，也不在额度用完后切换付费来源。安装、登录、换号和路径管理现按[工作台权限](../系统设计/接口设计.md#antigravity-与-deepseek-harness-管理权限)开放，凭据和授权码不进消息、日志、备份或导出。详见[官方认证说明](https://antigravity.google/docs/install/?tab=cli)。

**不导入桌面端历史。** [ACP 会话说明](https://antigravity.google/docs/ide/extensions/acp/#sessions)明确排除 App 和 IDE 保存的对话。即使沿用同一账号，也只用 Curio 自己创建的会话。已有对话树、回答版本和分叉位置继续由 Curio 持有。

## 已验证到哪一步

在 WSL2 x64 用 [Curio 已锁定的 Python ACP 客户端 1.1.0](../../app/backend/pyproject.toml)分别启动本机 `agy 1.5.30` 和临时下载、核验过的 `1.6.0`。运行时用 Bubblewrap 隔离网络、用户目录和工作区，不挂载真实配置、项目或账号。先检查未登录行为，再按[官方自定义端点说明](https://antigravity.google/docs/install/?tab=cli)用占位 Key 和仅隔离环境内可见的模拟 Gemini 服务测试。模型回复和用量数字由模拟服务提供。

| 验证动作 | 两个版本的结果 | 对 Curio 的影响 |
| --- | --- | --- |
| 用空客户端能力启动 `agy acp`，再加 `--process-per-session` 复测 | 均返回 ACP 1 和 `Antigravity ACP Server`，空身份创建会话返回 `-32000` | 能区分「程序可用」和「需要登录」。握手成功不能显示「可以问答」 |
| 以每个会话独立进程的方式并发发送两组带不同标记的中文问题 | 两组均收到两段正文和结束事件。续问只看到本会话标记 | 可沿用现有流式界面和按节点路由。仍须验证多进程资源占用与异常清理 |
| 会话 A 改模型和思考强度，会话 B 保留默认 | 可读 `model`、`thought_level`、`mode`，A 切换到另一模型并从 low 改到 high，回读一致。两个会话的主请求模型不同 | 逐模型读取实际选项，切换后重新校验。禁止自动退回其他模型或把执行模式当作思考强度 |
| 收到首段后取消，再向同一会话提问 | 收到 `cancelled`，可再次回答，但新请求中仍有已取消问题的标记 | 取消后使原会话失效，下次只按本地允许的历史重建，避免把用户放弃的输入带入后续问答 |
| 关闭两个会话后再次列出 | 仍能列出两条记录 | 允许 CLI 在应用专用目录保存历史。关闭会话不保证删除记录。清理临时文件时不得触及用户原有的 CLI 历史，重建仍以 Curio 的版本路径为准 |
| 读取上下文和额度 | 有 `usage_update` 的已用量和窗口大小。1.6.0 在占位 Key 下 `login --status` 返回成功，能列模型，`usage --json` 明确不支持此身份 | 登录状态和目录都无法证明 Key 有效或还有余额。账号额度与会话窗口分别显示，缺数据时标为暂不可用 |

### 对上线影响最大的两项发现

**一次提问可能触发两次模型请求。** 两个版本使用模拟 Gemini API 时，每个新会话的首问都触发了额外的标题生成请求。`gemini-3.1-flash-lite` 收到了首问中的测试标记，即使用户已选其他模型。尝试预设标题时，`session/set_title` 均返回 `-32601`。这次没有产生真实费用，也无法据此推算订阅扣费。

**接入判断**　允许 CLI 使用本轮已授权输入为原生会话命名，无需关闭这项能力或增加隐私确认。清空「标题辅助」后，Curio 不再发起命名任务，CLI 自己的标题也不写回对话树。用真实账号核对分支首问、历史重建和辅助会话的额外用量与计费来源，不因额度不足自动切换账号或付费方式。

**只拒绝弹出的审批还不够。** 按[官方自定义 Agent 说明](https://antigravity.google/docs/subagents/)和[权限规则](https://antigravity.google/docs/permissions/)检查 1.6.0，在独立配置里拒绝读写、命令、网址和 MCP，再做三组对照。

| 对照条件 | 模拟服务实测 |
| --- | --- |
| 默认 Agent | 主请求声明了 15 个工具，包括读写文件、运行命令和搜索。声明工具不等于已获准执行 |
| `--agent curio`，配置 `tools: []`、`excludeDefaultComponents: true`、`subagent: false` | 主请求只剩 `manage_task`。模拟请求读取工作区测试文件失败，标记未回传。查询本会话任务列表却能完成，客户端没有收到审批请求 |
| 指定不存在的 Agent，并传入 `--include-default-customizations=false` | 会话照常建立，主请求恢复到 15 个工具。测试文件读取仍被拒绝 |

**接入判断**　按[问答权限验收 AC-11](../产品设计/产品需求文档.md#55-安全与隐私边界)检查实际操作。仅当验证 `manage_task` 被限制在当前会话，无法访问其他任务、越权读写文件、执行命令或启动未授权工具时，才可允许相应操作。现有证据只覆盖列出任务，不能据此放开全部操作。还需在提交正文前识别配置缺失，防止静默恢复默认工具。不能确认受限配置生效时停止调用。

## 一键安装怎么做

[官方快速入门](https://antigravity.google/docs/getting-started/?tab=cli)提供[类 Unix 脚本](https://antigravity.google/cli/install.sh)和 [Windows 脚本](https://antigravity.google/cli/install.ps1)。本次只读取脚本，按它们使用的[平台清单示例](https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json)获取版本、带构建号的 Google 下载地址与 SHA-512。另查 [ACP Registry](https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json) 的 `antigravity-acp` 条目，其版本为 1.5.32，Google 清单为 1.6.0。两个渠道更新节奏不同，不能把不同构建的包和摘要配在一起。

| Google 1.6.0 安装包 | x64 下载量 | arm64 下载量 | 文件形式 |
| --- | ---: | ---: | --- |
| Windows | 307.2 MiB | 288.3 MiB | 单个 EXE |
| macOS | 108.2 MiB | 101.0 MiB | tar.gz |
| Linux glibc，含对应 WSL 发行版 | 123.7 MiB | 113.4 MiB | tar.gz |
| Linux musl | 116.0 MiB | 108.5 MiB | 独立 tar.gz，不能用 glibc 包代替 |

八个地址都对首 64 字节的范围请求返回 HTTP 206。Linux glibc x64 先下载 1 MiB，再从该位置续传，合计 129,748,436 字节，SHA-512 与官方一致。解出的单个 `antigravity` 为 366,908,392 字节，经只读挂载后能直接启动 ACP。其他七种只核对清单和下载响应，未验完整包或原生执行。表中大小是实测快照，不作为固定版本配置。

### 安装和更新的建议

1. **先找本机程序。** 保留用户明确指定的来源，否则检查受管安装、系统默认位置和可信 PATH。Linux、macOS 默认 `~/.local/bin/agy`，Windows 默认 `%LOCALAPPDATA%\agy\bin\agy.exe`。手选仅接收本机路径，先核对文件、架构及可用签名，再在空环境验证版本和 ACP 身份。未确认的程序不接触账号。已选路径失效时请用户重选。
2. **只下载审核过的官方原包。** 沿用[版本管理规则](../产品设计/Harness版本管理PRD.md)和[维护者审核流程](../../scripts/harness/README.md)，由维护者发现新版本、逐平台验证并签发推荐清单。记录构建号、平台、文件长度、包摘要和入口摘要。客户端按固定域名及路径规则取包，验证后提取预期文件，复检通过再切换。安装在 Curio 专属目录，不代跑联网安装脚本、不改 PATH、不托管第三方安装包。
3. **保留取消、续传和恢复。** 显示版本、总量、实际进度、校验和复检阶段。仅首次安装明确缺包或不兼容时，允许依次尝试最多两个已审核的备用版。网络慢先重试和续传，校验失败绝不执行。更新与换回由用户发起，外部 CLI 留给原渠道维护。
4. **防止版本失控。** 官方安装脚本提示常规运行可能自行更新，ACP 模式是否会改写文件还要实测。需验证受管程序只读运行和每次启动的身份校验。若无法保证用户控制更新，先仅支持外部安装，保留[官方安装入口](https://antigravity.google/download/)，不承诺可回滚。

**中国大陆网络要分开看。** 可以复用[分段下载和断点续传](../../app/backend/src/harness_versions/download.py)，先用官方源。未验证同一文件的可靠镜像和分发授权，不承诺国内加速。按调研日的 [Google 地区列表](https://antigravity.google/docs/faq/)，中国大陆未列入 Antigravity 服务开放地区。安装包可下载、账号可登录、模型可调用应分别判断。地区或账号受限时说明原因，不反复要求重装。

## 实施时需要改哪些地方

| 位置 | 可以沿用 | 需要补齐 |
| --- | --- | --- |
| [后端注册](../../app/backend/src/api.py)、[AgentProvider](../../app/backend/src/providers.py) | 可选执行方、各自的能力、队列和会话 | 新增独立适配器，默认不启动。显式关闭未验证的搜索、附件、额度字段，覆盖默认的 Codex 错误提示。不依赖 OpenCode 的本机管理服务 |
| [命令](../../app/backend/src/commands.py)、[调度](../../app/backend/src/scheduler.py)、[节点归属](../系统设计/专题设计/Harness接入与会话管理.md) | 每个节点固定执行方，历史由本地重建 | 首次确认、模型可见性、权限检查按执行方判断，不能要求先配置 Codex。换账号、换程序、切策略、取消及重生成后重新核对会话，不借用桌面端历史或跨执行方重发 |
| [设置页](../../app/frontend/src/components/modals/SettingsModal.vue)、[设置状态](../../app/frontend/src/stores/settings.ts)、[模型校验](../../app/backend/src/model_settings.py) | 沿用「连接」「模型」两页及勾选样式 | 连接页分开展示程序、登录及可用模型。模型页按实际账号列举，隐藏项在所有选择器中一致。当前不需要 OpenCode 式提供商市场 |
| [沙箱策略](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/policy.py)、[Windows 启动器](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/windows_host.py)、[Mac 启动器](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/macos.py) | 统一管理运行方式、程序身份和会话失效 | 解开现有 `opencode.exe` 和 `OPENCODE_CONFIG` 专用处理，验证多进程、登录和退出回收。不得把终端沙箱等同于整个执行程序的隔离 |
| [清单格式](../../app/backend/src/harness_versions/metadata.py)、[下载地址](../../app/backend/src/harness_versions/files.py)、[安装处理](../../app/backend/src/harness_versions/staging.py)、[前端类型](../../app/frontend/src/types/versions.ts) | 签名、下载任务、更新和恢复框架 | 新增独立组件、Google 来源、构建号及 EXE 和 tar.gz 校验。旧格式只接受两种执行方与 npm、GitHub 来源，直接添加会使旧客户端整份校验失败。建议保留旧地址与格式，新客户端使用新版本清单和独立缓存，延续已知停用记录 |

### 首版范围与放行条件

**本机文字问答仅用于内部验证。** 按 [AGY-10](../产品设计/Antigravity接入与设置PRD.md#7-验收场景)，首版开放前必须用真实账号完成同一条消息内读取附件、联网搜索、综合作答并核对出处。 [官方终端沙箱](https://antigravity.google/docs/sandbox/)限制的是命令执行。建议将 Antigravity 纳入[统一系统沙箱策略](../产品设计/Harness沙箱与安全设置PRD.md)。Linux 和 WSL2 用 Bubblewrap，Windows 用 AppContainer，macOS 用 App Sandbox。本机按现有规则选择沙箱或直接运行，两种方式都必须满足问答权限。配置失效不能按沙箱缺失处理。

| 顺序 | 可以进入下一步的依据 | 原调研时的状态 |
| --- | --- | --- |
| 1. 工具和会话隔离 | 交付正文前识别配置失效，验证任务管理、读写、命令、插件、钩子、MCP 和搜索均受控，取消后重建不带入弃用的问题 | **尚未通过**。需验证 `manage_task` 的会话边界及配置缺失时的处理 |
| 2. 本机真实问答 | 在实际隔离环境验证 Google 账号确认、独立登录、失效恢复、换号、断开和 Gemini API Key 的单独计费。并发使用不同连接的同名模型，验证实际身份和用量归属。验证中文多轮、并发、取消后重建、分支、重启和模型切换。区分主问答与原生标题请求的用量，对照[官方额度与超额设置](https://antigravity.google/docs/cli/credits/)，不擅自开启额外付费 | **部分验证**。仅完成断网模拟，未用真实账户、未验证费用 |
| 3. 按平台发布安装 | 缺程序、路径失效、慢网中断、篡改、下架、更新、换回、旧清单兼容和自主更新均可控。通过的平台单独开放，回归 Codex 和 OpenCode | **部分验证**。已验证下载能力，产品安装器及原生平台尚未验收 |
| 4. 首版功能 | 同轮读附件与联网搜索按 AGY-10 实测。标题辅助与分支摘要独立选用，重建沿用问答组合。缺必需能力时保留草稿。全局局域网访问开启且系统沙箱可用时，所有已启用的连接均允许调用，管理对工作台访问者开放 | **未验证**。协议声明支持图片、音频等，不能据此显示附件可用。需验证真实工具调用、权限、费用及两端行为 |

以上是接入前的调研结果。实现后已对照[技术验证条件](../技术选型/技术选型清单.md#10-待验证事项与验收条件)和专项 PRD 补充验证。实际通过范围、已签发平台和仍需实测的项目见[实施验证](Antigravity接入验证.md)。

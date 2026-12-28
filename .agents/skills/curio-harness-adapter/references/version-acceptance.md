# Harness 版本验收与排障

按用户目标选证据。先查现有任务和报告，避免因看到旧失败记录就重装、重复下载或重新签发。

| 目标 | 证据与边界 |
| --- | --- |
| 日常选用、安装或更新 | [自动探测](installation.md)检查当前程序与必要协议，再查[执行决策](../../../../app/backend/src/account_programs/ledger.py)。本机确认只适用于受控副本及对应指纹。普通设置、登录和提问无需手动验收 |
| 管理员验收候选版本 | 「设置 → Harness 版本验收」仅在 `--mode development` 下显示。入口缺失时先核对[运行模式及权限](../../../../app/frontend/src/components/modals/SettingsModal.vue)，再查运行器。[控制器](../../../../app/backend/src/account_programs/acceptance.py)请求内置运行器，用本机副本或经确认下载的官方包、临时账号与模拟上游验证特定组合。通过产生报告，本实例切换仍需确认 |
| 随 Git 共享版本区间 | [绑定开发实例](../../../../scripts/harness/验收服务.md#git-版本清单)后逐项自动同步。核对[清单](../../../../app/backend/src/harness_versions/accepted.json)的组合与派生区间，再看报告的 `repository_status` 和远端 main。失败时核对绑定、网络和写权限，重启恢复。用[临时 Git 用例](../../../../app/backend/tests/test_harness_repository.py)检查单文件推送，勿将模拟报告写入真实清单 |
| 提交项目审核 | 先看 `project_local`，[本机收件](../../../../scripts/harness/验收服务.md#项目端)不自动复验，也不授予公开资格。正式[项目侧](../../../../scripts/harness/hq_project.py)重新取包复验，维护者审核、签发并回读公开执行清单。项目审核和本实例批准各自独立，实例报告不能直接用于公开发布 |
| 作为推荐包供用户安装 | 走[推荐版审核](../../../../scripts/harness/README.md)的安装清单流程。执行资格不授予下载与安装许可，安装许可也不代替运行时复核 |

## 接入下一款 Harness 时检查两条验证路径

日常自动接入另查[固定组合验收](../../../../app/backend/src/account_programs/automatic_evidence.py)。`entry=automatic` 的任务使用本机临时副本，签发仅限本实例，不可借管理员网页会话、自动下载主程序或推送版本清单。启用后由 [record_local](../../../../app/backend/src/account_programs/version_git.py) 合并本地清单，有 Git 时单文件提交。验收用例须隔离 `CHECKOUT` 和 `repository.PATH`，避免模拟组合写入真实清单。按[自动接入与升级用例](../../../../app/backend/tests/test_automatic.py)核对完整组合、原选择修订和撤权。下列用户确认下载与发布步骤针对手动验收。

1. **候选与身份**　在各插件的 `releases.py` 声明 [AcceptanceSource](../../../../app/backend/src/harness_plugins/releases.py)，通过 `Release.acceptance` 注册。实现最新版和精确版本的来源选择、名称规范化及依赖版本绑定，缺包不可改取其他版本。复用[本机查找](../../../../app/backend/src/account_programs/acceptance_target.py)和[隔离副本](../../../../app/backend/src/account_programs/local_copy.py)，本机验收不得下载或比对官方包。缺包必须等待 download 或 recheck，仅同意下载且本机仍无目标版本时才取包。对照[区间计算](../../../../app/backend/src/account_programs/compatibility.py)验证预发布、版本边界、区间内免重复验收和换构建。辅助配置模型只判断区间，取包和签名仍由适配器与验收服务完成。沿 [registry.discover / candidate](../../../../scripts/harness/registry.py) 和 [execution.combo](../../../../app/backend/src/account_programs/execution.py) 核对实际入口、依赖、平台、架构、布局与协议版本。下载时额外检查官方来源和归档。按完整组合比较，不能只比版本号。原生 Linux 与 WSL2 x86_64 共用仓库区间，报告保留各自来源。预发布候选出现 `needs_choice` 时等明确选择，禁止静默改投其他构建。
2. **独立验收**　检查 [check_acceptance.exercise](../../../../app/backend/tests/check_acceptance.py) 的临时程序构造、测试清单、工具和连接授权分派。现有用例按插件或包布局分派，新增注册项不会自动获得真实程序覆盖。复用[独立实例与多设备用例](../../../../app/backend/tests/check_isolated_accounts.py)和[托管程序](../../../../app/backend/tests/check_managed_programs.py)夹具，缺少适用样本时明确标未支持，不能落到另一厂商的用例。测试只使用隔离临时实例，不把测试授权或夹具引入 Web 生产路径。
3. **推荐包审核**　用 `uv run --frozen --project app/backend python -m scripts.harness matrix` 查看注册项与平台，接着核对 [audit.execute](../../../../scripts/harness/audit.py) 是否选中了正确的入口、隔离环境和实包用例。`audit` 默认只查元数据与地址，实际执行候选的 `--test` 仅用于无密钥的专用测试环境。对照 [HP-11/12](../../../../app/backend/tests/harness_contract/test_release.py) 检查单项失败不遗漏其他平台、共享清单更新冲突和陌生 ID。

| 已有插件 | 复用经验 |
| --- | --- |
| Codex | [CLI 与 ACP](../../../../app/backend/src/harness_plugins/codex/releases.py)分开检测、取包和判区间，与 Node 按整套核对。服务电脑有 Node 时仍须检查子进程能否找到受审版本 |
| OpenCode | 核对实际程序内容。分别验证自定义服务读搜、独立实例的连接授权与撤权，不从单个提供商成功推断其他来源 |
| Antigravity | 分别核对官方构建号、归档和 `agy` 入口。Gemini Key 工具用例与 Google 账号链路分开记录，模拟搜索不能证明真实订阅同轮读搜 |
| dsh | 区分本机 npm 树与托管 wheel。核对包版本、CLI 版本、辅助程序及安装凭证。托管包另查[账号与隔离用例](../../../../app/backend/tests/check_wheel_accounts.py)，不沿用裸二进制结果 |

## 判读证据

[原生执行资格](../../../../app/backend/src/account_programs/qualification.py)保留签名字段 sandbox_abi，当前值为 2。ABI 1 的内置表和报告按原样保留，不得提高旧表版本代替新验收。既有托管程序按原选择复核。合成上游的账号验收强制关闭个人工具，使用[独立临时实例](../../../../app/backend/tests/leased_client.py)。[原生工具验收](../../../../app/backend/tests/check_personal_chat.py)另建临时用户目录，在启动父进程前也要固定配置来源，防止写入使用者的 CLI 历史。

可独立选版本的依赖通过 [Component.acceptance](../../../../app/backend/src/harness_plugins/contracts.py) 声明位置、探测、版本规则、最新版查询及单包下载，在 `AcceptanceSource.assemble` 组装实际程序。复用[公共规划](../../../../app/backend/src/account_programs/acceptance_parts.py)和[设置控件](../../../../app/frontend/src/components/settings/VersionCheck.vue)。新执行布局另需适配组合身份、隔离挂载与实包用例。验证只有缺失项被下载，区间不会拼出未测试过的组合。

排查批量任务无法单独操作时，先核对 [队列](../../../../app/frontend/src/composables/useAcceptanceQueue.ts) 恢复的 `qualification.job_id` 和 `active_job_ids`。多个程序可以共用同一任务编号和修订。[任务项](../../../../app/frontend/src/components/settings/AcceptanceItem.vue)按自身阶段判断操作，单项取消必带 item_id，选择还需原候选，单项发布只传该报告。对照[设置交互用例](../../../../app/frontend/tests/components/accountSettings.test.ts)的共享批次和迟到响应，按 [HQ-09](../../../../docs/技术验证/Harness验收与发布验证方案.md#功能交付验收)核对一项已通过、另一项待确认时的独立发布及取消。取消后下一项无法启动时，查看[控制器](../../../../app/backend/src/account_programs/acceptance.py)是否等运行器清理完成才释放队列。

批量任务逐项看结果。`unchanged` 表示没有变化，`blocked` 要追查阻塞阶段。`passed` 可能复用了同一组合的有效报告，核对报告时间和实际候选后再描述本次执行范围。不要把一项通过写成整批通过。

[HQ-01～06](../../../../docs/技术验证/Harness验收与发布验证方案.md#候选版本自动验收)按顺序覆盖来源和身份、隔离与资源、协议与工具、账号与撤权、安装与恢复、清理。候选进程必须确实启动并产生预期事件。当前 [Runner.run](../../../../app/backend/src/account_programs/workers/runner.py) 读取前五项进度，待子进程成功退出、检查残留和清理目录后才补第六项。不要让候选自报清理成功。取消、缺项、重复、跳过、回执不匹配或清理失败都不能补成通过。

- [实例报告](../../../../app/backend/src/account_programs/receipts.py)核对签名、测试集、顺序、时间与程序组合。控制器另核对本次任务编号和随机数。推荐包的[报告](../../../../scripts/harness/reports.py)另查 `archives / native / integration / restore`、当前提交、平台及清单基线。实例完整报告和已发布执行资格永久有效。推荐包审核仍校验 `MAX_AGE`，短期候选和发布预览也有各自期限。
- 程序、运行时、适配器和辅助文件按[组合](../../../../app/backend/src/account_programs/execution.py)逐项判定。仅在旧证据无法覆盖新要求时提升插件 [driver_abi](../../../../app/backend/src/harness_plugins/releases.py) 或公共 [SANDBOX_ABI](../../../../app/backend/src/account_programs/qualification.py)。常规 Curio 升级保留原值。核对旧组合退出区间与自动跳过，历史报告仍可读，新报告需重新批准。
- 首次发行缺旧版时，记录实际完成的安装、重启和恢复路径。只有走过两个真实版本的更新、切回和重启才报告双版本回退。可参考[版本管理验证](../../../../docs/技术验证/Harness版本管理验证.md#多用户版增量验证)。
- 交付时列明版本与组件、环境、真实和模拟的部分、失败阶段、剩余未验项、是否已发布及回读。区分“合成报告验证了审批逻辑”“真实 CLI 通过模拟上游”“真实账号调用成功”。避开私有路径、凭据和签名材料。

## 按症状定位

先说明受影响的操作和恢复办法。Linux 和 WSL2 x86_64 上，Curio 用同一普通账号按需启动[两个子进程](../../../../app/backend/src/account_programs/workers/process.py)。运行器负责候选与报告，签发端核对本实例的清单。日常使用无需另装服务。新实例可能尚无进程，已绑定实例启动时可以只拉起签发端。先看当前环境响应，重新检测会拉起已退出的进程。发布中断时按原操作对账。

| 现象 | 先查什么 |
| --- | --- |
| 多个插件同时报 environment_missing | 比较当前状态与历史任务时间。核对[进程和签发器](../../../../scripts/harness/验收服务.md)、系统架构、放行资格、私有目录权限和版本。不要恢复旧的沙箱依赖 |
| `source_unavailable` 或 `file_mismatch` | 前者先查能否从支持的官方源复现候选，旧构建可能已下架。后者核对选用程序是否在排队时改变、同版本换包、组件不齐或摘要不符。不得按显示名强行匹配 |
| `test_failed`、`evidence_incomplete` 或 `cleanup_failed` | 查最近成功阶段和所选用例，区分测试失败、回执不匹配与残留进程或 IPC。清理异常先核实隔离环境，不要删除信任配置或伪造回执 |
| 报告通过但无法使用 | 查服务电脑文件是否匹配、驱动和执行要求是否变化、是否已批准、实际选择与开关、显式停用、暂停和本人授权。发布预览直接使用报告，确认后[补齐组件并切换](../../../../app/backend/src/account_programs/deployment.py)，保留开关。若仍要求先选用匹配文件，核对请求是否还在走 match，刷新后复用有效报告。确认不兼容后可停用，解除需该组合停用后的新证据，`resume_required` 另需明确恢复 |
| 审批期间断线、重启或基线变化 | 通过原任务或操作编号查询[发布与恢复](../../../../app/backend/src/account_programs/publication.py)。预签名不能直接生效。旧预览失效时重新核对差异，不重复提交、重置修订或删除签发状态 |

## 复现与恢复

- 用同一程序验证正常选用与独立验收。新实例选用程序时应能自动探测。管理员发起独立验收时，检查执行资格、工作进程和临时环境。补齐环境后回读当前状态，区分旧的失败任务和新请求。内部标识和签名材料由 Curio 管理。
- 对同一候选分别注入依赖替换、审批预览后程序变化、清理失败与签发中断。确认旧报告不能批准新文件，重复点击不重复提交，失败保留原选择。共享清单中的另一款程序也要保持不变。对照[维护端用例](../../../../app/backend/tests/test_harness_maintenance.py)区分撤下推荐和停用组件，临时断网、余额不足或登录过期不能推断版本失效。

[管理端测试](../../../../app/backend/tests/test_account_programs.py)与[面板测试](../../../../app/frontend/tests/components/accountPrograms.test.ts)可验证入口、缺环境、确认和停用。完整操作按 [HQ-07～20](../../../../docs/技术验证/Harness验收与发布验证方案.md#功能交付验收)选取对应场景。排障默认只读，签发、停用、对外送审和正式发布均需相应授权。

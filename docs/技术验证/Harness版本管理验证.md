# Harness 版本管理验证

2026-12-17 · [AC-20b、HV-01～10](../产品设计/Harness版本管理PRD.md#7-验收场景) · [实施记录](../docs-for-agents/开发日志/2026-12-17-21-Harness版本管理实施.md) · [维护者操作](../../scripts/harness/README.md)

## 多用户版增量验证

[管理接口](../../app/backend/src/account_programs/README.md)的回归入口为[后端管理测试](../../app/backend/tests/test_account_programs.py)、[本机只读程序联调](../../app/backend/tests/check_host_programs.py)和[前端面板](../../app/frontend/tests/components/accountPrograms.test.ts)。WSL2 与独立 Linux x86_64 来宾已用隔离目录和三个实际签名发行包完成[归档分段、安装、启动、资格复验、重启和卸载](../docs-for-agents/开发日志/2026-12-20-30-程序与组件管理.md#独立-linux-内核复验)。升级、回退及撤销组合使用测试签名和隔离目录。各平台的发布资格仍按 [MU-07](多用户管理与身份认证系统验证方案.md)判定。

[真实双版本升级和回退](../docs-for-agents/开发日志/2026-12-20-30-程序与组件管理.md#真实双版本升级和回退)另用已核准的两版真实程序、重封装归档和临时测试签名，走完整安装、更新、回退、卸载和逐步重启。每步核验程序组合及个人凭据，正式签名根必须拒绝临时清单。首次安装的官方包验证仍需单独通过。运行命令见[验收脚本](../../app/backend/tests/check_qualified_upgrade.py)与上述记录。

回退与清理在临时 HOME 执行 `uv run --frozen pytest -q tests/test_account_programs.py -k 'rollback or mixed_pair or outstanding'`。检查不可用源不会生成回退项，回退前资格或签名证明失效时保留当前版。让主机 Codex 暂时不可达并通过已签名清单撤销托管 ACP，正反两种顺序解除关联和卸载，检查残项无执行权限且主机文件原样保留。将复核时间推进至第 300 秒以及 301 秒，验证切换拒绝且未发布文件被清理。

在 Linux 或 WSL2 隔离测试目录执行 `uv run --frozen pytest -q tests/test_account_programs.py -k 'revalidation or program_replacement_at_open'`。覆盖目录增项、不安全写权限、符号或硬链接、同长度替换后恢复时间戳、内容改变但旧缓存仍返回原摘要。核对未授权内容无法提交运行。慢速平台可在独立临时 HOME 和已审查 npm 目录下用 `uv run --frozen env PYTHONPATH=src:tests python tests/check_dsh_inventory.py "$TEST_DSH"` 分别记录冷启动、复检、目录和原文件 SHA-256 耗时。该诊断不能代替登录、并发及运行隔离验收。

WSL2 x86_64 已额外从固定官方源取得并验证内置签名的 Codex CLI 0.178.0 和 ACP 2.14.1、OpenCode 2.5.1、Antigravity CLI 1.6.0。在临时实例验证安装、断网运行、重启、卸载，分别执行[隔离 Codex](../../app/backend/tests/check_isolated_codex.py)、[隔离 OpenCode](../../app/backend/tests/check_isolated_opencode.py)和[隔离 Antigravity](../../app/backend/tests/test_isolated_antigravity.py)全部真实程序用例。该轮 Antigravity 仅验证 Gemini Key。后续 [Google 订阅验证](Antigravity接入验证.md#账号版-google-订阅)单独记录。另通过本机管理员准备受审 Node 后再以远程身份安装的正例，以及缺依赖、替换副本后拒绝的反例。所有运行均使用合成上游。

在 `app/backend` 使用独立临时 HOME、显式只读程序绝对路径、独立实例和可用的用户服务管理器执行。先运行 `uv run --frozen env PYTHONPATH=src:tests python tests/check_host_programs.py --help` 查看受支持入口。dsh 实际联调使用 `uv run --frozen env PYTHONPATH=src:tests python tests/check_isolated_dsh.py "$TEST_DSH"`，其中 TEST_DSH 为事先审核的 npm 入口。脚本只在临时数据根创建账号，不会修改主机程序。官方和自定义响应由测试替身提供，不证明真实供应商服务可用。

[dsh 调用边界](../../app/backend/src/isolation/dsh/dispatch.py)的[单元测试](../../app/backend/tests/test_isolated_dsh.py)与[真实程序用例](../../app/backend/tests/check_isolated_dsh.py)共同验收。首条用户文本必须对应本轮授权提示，后续只可追加经过本次 ACP 批准并完成的工具结果，核对调用标识、名称、参数与上一轮历史。模型与搜索共同限制为每次调用最多 64 个不同的计费请求，转发前即占用，中断不退还。验证合成上游在接收一次请求后断开，不能发生二次计费。实际运行需同时覆盖官方协议、OpenAI Chat 和 Anthropic Messages 自定义端点的附件读取，以及官方读取与搜索组合。

大型程序选择与之后的个人连接是不同的敏感动作。测试设备使用本人合成密码再次复核，必须仍在有效会话内，并严格保留过期拒绝与回滚验证。首次选择跨越五分钟且最终复核失败时，不发布候选，也不得以放宽时限使其通过。

双用户联调在同一条件下执行 `uv run --frozen env CURIO_TEST_DSH="$TEST_DSH" pytest -q -s tests/check_account_dsh.py`。两名普通用户创建同名连接和树，等待两份真实 ACP 请求同时抵达合成上游，检查各自的凭据、提示、回答与导出，验证断开连接能终止在途任务，另一账号仍可继续。

[实际托管包验证](../../app/backend/tests/check_managed_programs.py)使用独立临时 HOME 及本机审核过的 Node。运行 `uv run --frozen env PYTHONPATH=src:tests python tests/check_managed_programs.py --official-download --harness codex`，按需替换为 opencode、antigravity。当 dsh 已随应用签发并在当前环境获准时，用 `--harness dsh --require-approved` 复核内置运行时和所有助手，无需主机 Node。签发前按[独立流程](../../scripts/harness/README.md#5-单独审核-deepseek-harness)在临时信任根下执行。该脚本将访问固定官方包源，按内置签名清单选择，执行安装、断网检测、重启校验和卸载。检查已批准组合时为此脚本或只读程序联调添加 `--require-approved`。不能按版本号、其它平台结果或同品牌程序推定[隔离资格](../../app/backend/src/account_programs/README.md#隔离资格与升级)。

[离线复测](../../app/backend/tests/check_managed_offline.py)使用隔离的空实例和只读归档盘。在 Linux 或 WSL2 准备独立临时 HOME、有效的用户会话运行目录、经批准的 Node 以及系统隔离组件。仅将已验证的完整发行归档从临时测试实例的各个 `programs/<h>/cache/` 取出，按原名 `<内容摘要>.part` 平铺到只读目录，Codex 还需要 ACP 归档。禁止复制系统库、个人文件或已解压程序充当下载结果。执行 `uv run --frozen env PYTHONPATH=src:tests python -u tests/check_managed_offline.py --archive-dir "$ARCHIVES" --harness codex`，可替换为 opencode、antigravity 或已签发的 dsh。夹具只替换测试进程内的 HTTP 传输，拒绝不匹配的官方地址、敏感头、重复或遗漏的字节范围。生产代码仍须验证签名清单、长度、归档摘要、解压结果、隔离探测与重启资格。每项均需出现 `ready`、`restart and removal passed`、`official archive ranges verified`。离线结果不证明当时公网可达。

旧适配器回归在断网的上层命名空间中运行，Linux 子进程维持独立网络命名空间。[测试通道](../../app/backend/tests/native_loopback.py)只转接夹具创建的合成上游和 OpenCode 私有管理接口。生产启动器不导入此模块。

## 原单用户版验证结论

**已完成代码与本机验证，远端发布和其他原生平台仍待验证。** 使用 WSL2 x86_64、Python 3.12、Node.js 22、临时数据目录和 Chromium。模型请求使用回环服务或模拟执行方。未登录个人账号、消耗付费额度或更改全局程序。请分开看三个结果。

| 项目 | 实际证据 |
| --- | --- |
| 用户随应用拿到的清单 | [修订 1](../../app/backend/src/harness_versions/catalog.json) 沿用 Codex CLI 0.178.0、ACP 2.14.1、OpenCode 2.5.1。首批适用 Curio 0.2.6 至 1.0.0 之前的版本。每个平台只有一组推荐，当前没有备用版。清单有效期至 2027-06-15 11:28:06 UTC。到期前需按维护说明人工续期或签发新清单 |
| 本机测试的新版 | 用独立测试密钥签发临时清单。Codex CLI 保持 0.178.0，ACP 从 2.14.1 更新至 2.16.1。OpenCode 从 2.5.1 更新至 2.6.0。分别启动真实程序、重启后端读取选择、恢复旧组合。测试版本没有加入推荐 |
| 实际发布 | 工作流、签发工具和固定清单地址已实现。尚未在远端默认分支运行或公开清单。现阶段远端检查可能提示「暂时无法检查更新」，不影响仍在有效期内的内置清单。发布后须用旧客户端复查 |

## 安装包验证

[签名清单](../../app/backend/src/harness_versions/metadata.py)按系统和架构记录 16 个组合。共核对 **23 个不同归档**，检查长度、完整包摘要、实际解压布局和入口 SHA-256。15 个 npm 包另从国内镜像独立获取，均通过官方 SHA-512。各平台 OpenCode 的 npm 与 GitHub 归档格式不同，提取的程序入口摘要相同。

| 组件 | 核验对象 | 执行范围 |
| --- | --- | --- |
| Codex CLI | 6 个 npm 包，Linux、Windows、macOS 各 x64 和 arm64。两类 Linux libc 使用同一架构的 Codex 包 | WSL2 x64 真实启动，其余核验文件 |
| Codex ACP | 1 个独立 npm 包及 JavaScript 入口 | WSL2 x64 与真实 CLI 配合验证 |
| OpenCode | 8 个 npm 平台包和 8 个 GitHub Releases 包，另区分 Linux glibc 和 musl | WSL2 x64 真实启动和 Bubblewrap，其余核验文件 |

真实包检查发现部分 Windows、macOS npm 归档显式包含 `package/` 和 `package/bin/` 目录。已限定只接受这两种目录记录，不从归档创建任意目录。重新核对 23 个归档全部通过。镜像内容一致只能证明文件匹配，无法据此判断大陆网络速度。

## 按验收场景核对

| 场景 | 已验证的范围 |
| --- | --- |
| HV-01 已有程序 | 在隔离副本运行 Linux 普通和 `-cn` 配置各两遍。两组首次只准备 476,994 字节的 ACP，第二次复用，两种 CLI 下载数均为零。回归自动检测、桌面端候选、手动确认、WSL 边界和旧安装识别 |
| HV-02 首次安装 | 用临时签名包模拟单个地址消失、全部地址明确缺包、不兼容、第三个备用版和仅缺组件。最多试三组，地址重试不计组数。断网、超时、权限、空间、损坏和取消不会触发改装其他版本 |
| HV-03 来源和进度 | 对照自动、国内优先和仅官方源。模拟首段及中途低速、重试、并发分段、续传、旧 OpenCode 断点、不同格式、损坏缓存、任务去重、取消和重启。只从完整可信归档提取程序。工作流仅上传报告 |
| HV-04 组件配合 | 核对架构和入口。程序或 ACP 自报版本不同、CLI 版本输出格式变化时，仍按安装包版本完成安装。启动、配对或写入失败均保留原组合。真实 CLI 和 ACP 握手，OpenCode 管理认证与隔离复检。工具和附件授权另见[沙箱验证](Harness沙箱与安全设置验证.md) |
| HV-05 检查更新 | 并发、跨页面、重启、24 小时边界、失败后手动重试、过期、旧修订、篡改和签名密钥轮换。真实后端挂载临时清单服务，多次进出两页共取清单三次，分别为一次自动、两次手动。检查不会下载程序 |
| HV-06 手动更新 | 在有可用更新时等待点击，锁定组件和版本。验证等待空闲、取消等待、修改选择、过期操作标识、切换前失败、切换后状态刷新失败和重启。回归模拟登录、模型、流式、取消、标题和摘要 |
| HV-07 换回旧版 | 两种真实程序均已更新后恢复，旧组合不重新下载。覆盖组件不全、数据不兼容、外部 CLI 配合受管 ACP、原有启停状态和旧文件保留。换回后若上一个版本正好是推荐版，只显示一次对应操作。连续更新后只保留两组可切换程序，清理时保留部分下载和未知文件 |
| HV-08 明确停用 | 测试普通撤下保留现有程序，签名停用拒绝新调用，旧清单不能解除，自动发现不会改用其他 CLI。没有自动切回，即使有可用旧组合也须用户确认 |
| HV-09 权限与界面 | 本机接口测试覆盖远端、伪造来源、旧安装接口和额外参数。远端不返回程序版本或管理任务。Chromium 实际连接后端，1300×890 浅色及深色、385×795 窄屏、减少动态效果与键盘操作。实测版本区无横向溢出，安装、检查、更新和恢复可完成 |
| HV-10 自动测试与审核 | 模拟三个组件分别小幅升级、部分失败、混合汇总、缺失证据、过期、重复报告、未批准、摘要变化、停用、轮换及续期。用一次性密钥演练批准后旧客户端检查新清单。实际查询 Linux x64 的 7 个当前下载地址均正常。测试候选与签发密钥隔离 |

## 复核入口

- 后端在 `app/backend` 运行 `uv run --frozen pytest -q`、`uv run --frozen pyright`。默认测试 355 项通过，23 项真实程序测试按环境跳过。重点见[版本管理](../../app/backend/tests/test_harness_versions.py)、[维护流程](../../app/backend/tests/test_harness_maintenance.py)、[Codex 安装](../../app/backend/tests/test_codex_install.py)和[OpenCode 安装](../../app/backend/tests/test_opencode_install.py)。
- 真实程序按[后端说明](../../app/backend/README.md#验证)在隔离环境运行。默认跳过的 23 项已单独在回环网络通过。使用[候选版本演练](../../app/backend/tests/harness_exercise.py)和本地模拟服务，Codex 59 项、OpenCode 62 项通过。这些测试与默认用例有重合，不能把数量累加。
- 前端在 `app/frontend` 运行 `pnpm exec vue-tsc --noEmit -p tsconfig.app.json`、`pnpm lint`、`pnpm test --maxWorkers=3` 和 `pnpm build`。[版本区组件测试](../../app/frontend/tests/components/accountPrograms.test.ts) 10 项通过，全套 157 项通过。部分复跑曾出现计时相关超时，未修改代码的 `d0510cc` 也能复现。同期测得系统时钟跳变约 6 秒，未放宽断言或改超时阈值。
- 工作流用 actionlint 检查。额外在 WSL2 隔离副本中实际查询上游和下载 ACP，复用此前下载的大包并重新核对摘要和入口，运行真实程序并生成未签名的审核草稿。完全从空目录下载所有大包的尝试在发现测试用内存盘不符合 WSL 路径限制后中止。最终使用当前发行版文件系统内的独立目录。候选套件中等待排队、取消的测试改成等待实际首段到达后，重新验证两组均通过。最终报告与未签名草稿一致，随附清单修订号仍为 1。按[审核说明](../../scripts/harness/README.md)区分只查元数据、原生执行、审核草稿和正式签名。不对正式清单运行测试审批。

## 发布前还要验证

1. 在公开默认分支检查工作流计划触发、报告归档和固定地址。用旧版客户端确认检查成功、推荐仅影响获批平台且不会自动安装。至少再有一个获批组合后，才能验证面向用户的真实跨版本备用下载。
2. 分别在原生 Linux、Windows、macOS 以及未实测的架构复测两种配置脚本、安装更新、重启恢复、真实沙箱和程序被占用时的表现。平台未测或缺少必要组件时保留原推荐。
3. 在中国大陆不同网络实测官方和自动线路的首包、速度、重试和续传。补真实账号、登录过期、配额、双设备局域网及异常断电验证。参照 [CX](Codex本机复用与按需安装验证.md)、[OC](../系统设计/专题设计/OpenCode接入与设置.md#5-验证与实施顺序)、[HS](Harness沙箱与安全设置验证.md) 的平台边界。

# 按改动验证

先遵循[仓库选测规则](../../../../AGENTS.md)和[验证与检查](../../../../CONTRIBUTING.md#验证与检查)。只选相关检查。文档只核对内容、链接、差异。以下是可选入口，不要整页照跑。

本工作区按[真实模型调用授权](../../../../AGENTS.md#真实模型调用授权)执行。付费订阅和 API 均可按需直接验证，优先可满足目标的低价模型。工具发现、实际调用与模型选择正确参数分开核实。

WorkBuddy Code CN 从[受控样本](../../../../app/backend/tests/test_workbuddy_code_cn.py)选取布局、首问或停止。真实账号证据和三端缺口见[分项记录](../../../../docs/技术验证/WorkBuddy桌面接入验证.md#分项证据)。安装、自动启用及原生账号同步可用 `test_automatic_native_account` 独立验证。无独立发布包时无需提交候选。

## 选最短证据

- 跨会话交流按[四款 Harness 实测](../../../../docs/技术验证/跨会话交流验证方案.md#四款-harness-实测)选用开发项目矩阵的单个方向。普通聊天另验真实连接，发起方、回信方各查一次实际工具调用和写入。让回信方另选随机内容，发起方复述原请求无法证明已收到回信。

先核对[宿主架构](../../../../docs/产品设计/个人AI工作台PRD.md#用户目标)。Linux 与 WSL2 为 x86_64，Windows 为原生 x64，macOS 为 ARM64。Windows 新增或重命名专项后，检查[脚本目标](../../../../app/backend/tests/test_setup_preflight.py)。临时目录深度可能影响首次建库、运行时安装、备份及清理。保留长路径复现，检查原生文件接口、数据库 URI 和[回归记录](../../../../docs/docs-for-agents/开发日志/2026-12-27-20-Windows统一架构与验收.md)。

- [原生 Windows 专项](../../../../app/backend/tests/test_isolation_windows.py)分开核对真实作业回收、TLS 路由、读写权限、独立签发恢复。真实 CLI 配合模拟上游和真实账号分列，按 [WIN-01～20](../../../../docs/技术验证/Windows原生适配验证方案.md#原生账号版实测)记录版本、来源和缺口。所有 Windows 版本共用一套 x64 证据，不按代际或版本类型分组。原生验收和无 WSL 独立部署证据须满足四款联合放行要求。
- 首次在另一台设备复验时按[无 WSL 验收交接](../../../../docs/技术验证/Windows无WSL验收交接.md)准备独立副本和脱敏报告。在 Windows 原生 x64 中运行 [check-native.ps1](../../../../scripts/windows/check-native.ps1)。按[样本表](../../../../docs/技术验证/Windows原生适配验证方案.md#检查入口)传入 `-Samples` 可追加真实程序与合成上游，`-Desktop` 再检查本机三款桌面入口。`-IncludeSite` 增加 [开发项目](../../../../app/backend/tests/test_development_windows.py)、管理员和体验、迁移、恢复和问答审批。仅脚本默认平台测试和 -IncludeSite 不调用真实模型。-Desktop 是 CLI 来源验证，PyWebView 按 DW 独立取证。单项失败先定位版本、握手、建会或交付阶段，不重放真实推理。
- [家庭版无 WSL 实测](../../../../docs/技术验证/Windows家庭版验收/Windows原生适配验收报告.md)分列主清单、额外诊断和真实账号缺口。先查同一节点的首测和末次。受载超时先确认未发出真实推理，再错峰复核失败项。测试进程的平台选择、模块目录和短目录对照不能计作默认环境通过。[v0.3.14 复验](../../../../docs/技术验证/Windows家庭版验收/v0.3.14修复复验.md)记录默认代理、临时目录及长路径差异。涉及外部密钥的测试，pytest 临时目录应在仓库外。
- [订阅验证](../../../../docs/技术验证/Windows原生适配验证方案.md#专业版订阅复验)用 `test_windows_codex_profile_does_not_relax_the_vault` 检查独占边界，传 `-Samples` 另验 `test_agy_google_login_rotation_and_tools`。真实授权和费用须单独确认。[Windows 网页验收](../../../../docs/技术验证/Windows家庭版验收/四款真实账号网页验收.md)通过管理员手动选择实际程序、在独立实例绑定账号，并按回答版本验证重启后的下载摘要与父子分支。参阅[家庭版真实账号补验](../../../../docs/技术验证/Windows家庭版验收/真实账号补验.md)，将网页注册、受管问答、官方 CLI 或 API 诊断分别计数，区分直接读取只读原件与读取器回执。
- [WIN-16](../../../../docs/技术验证/Windows原生适配验证方案.md#win-16-建会与工具复验)分开运行 `test_dsh_wheel_and_acp`、`test_dsh_delivery` 和 `test_dsh_key_read_search_and_interrupt`。自定义端点文件交付不能覆盖官方协议的会话日志、读搜与中断处理。
- 复核[个人工作台 Windows 实测](../../../../docs/docs-for-agents/开发日志/2026-12-27-21-Windows原生工作台验收.md#发布关键复验)时，按程序来源、连接方式和访问入口分列。Codex 的 Key 问答和 `test_codex_independent_rotation_and_restart` 分开运行，后者核对合成设备登录、一次续签、新进程读取和重启首问。另验真实授权。Antigravity 系统登录、独立订阅、Gemini Key 分列。DeepSeek 交付用例使用专属 `scratch.parent`，除回执外核对目录确实为空。
- 同一真实账号的网页问答和接口交付各自留证。网页核对 WSS 鉴权、实际提交次数、正文增量、最终状态与刷新结果。只启用受管调用时标明未验个人扩展。生成请求和用户问题分别计数，单轮工具调用可能有多次上游请求。恢复与分叉可用独立短文本验证，不重发已收费的文件任务。

| 改动 | 从哪里开始 |
| --- | --- |
| 注册、能力声明 | [注册测试](../../../../app/backend/tests/harness_contract/test_runtime.py)和[陌生 ID 夹具](../../../../app/backend/tests/harness_contract/conftest.py)。确认新 ID 被自动收集，空目录、变序、单独启用及移除不影响历史。不要把测试 ID 放进生产 |
| 前端表单与能力展示 | `uv run --frozen --project app/backend python app/frontend/generate_harness_index.py --check`，按影响选 [账号契约](../../../../app/frontend/tests/harnessContract/account.test.ts)、[连接编辑](../../../../app/frontend/tests/components/personalConnections.test.ts)或[模型面板](../../../../app/frontend/tests/components/harnessModels.test.ts)。接口或 Schema 变化再从 `app/backend` 运行 `uv run --frozen python src/schema.py` 并核对生成物与类型 |
| 同 Harness 分支、旧回答定位、换模型 | [协议与账号回归](../../../../app/backend/tests/test_acp_proxy.py)。再按[实际派生验证](runtime.md#对话分支原生-fork)核对原生调用、实际输入、交付次数和删除边界 |
| 模型、活动时钟、降级 | 从[兼容性契约](../../../../app/backend/tests/harness_contract/test_compatibility.py)选对应场景。至少能说明一次正常行为与导致本次回归的条件 |
| 安装、版本与组件 | 按入口选[程序管理](../../../../app/backend/tests/test_account_programs.py)、[程序契约](../../../../app/backend/tests/harness_contract/test_programs.py)、[发布契约](../../../../app/backend/tests/harness_contract/test_release.py) |
| 身份、凭据、权限、隔离、迁移或恢复 | 按[仓库选测规则](../../../../AGENTS.md#按改动验证)先核对管理员与体验身份切换、撤权、跨实例、出站和迟到结果等边界。能确定的部分免测。共用路径不重复逐款付费验证，发布所需的真实组合证据单列 |

范围不清时用 `uv run scripts/check.py --plan app/backend/src/isolation/driver.py`，将路径换成本任务文件。完整专项可先用 `uv run scripts/check.py --plan --group credentials` 预览，再按需去掉 `--plan`。`--group` 单次选一个组，不与文件路径并用。大重构、发布前或明确要求全量时按根规范执行。

HP-11 或 HP-12 失败时，先核对[实际验收阶段和客户端默认请求头](lessons.md#按症状排障)。版本验收另按[候选程序与推荐包](version-acceptance.md)分别核对。插件契约通过只覆盖所测的接口和行为。

## 新插件或真实协议改变

- 先在临时工作区用假凭据和受控上游跑实际程序。沿“选择 → 探测 → 本人连接 → 模型 → 问答 → 断开”检查身份、目标和请求次数。多连接覆盖同名模型与交错请求。[账号测试夹具](../../../../app/backend/tests/leased_client.py)中，`accounts(..., members=…)` 增加同一管理员的设备，`isolated_owners` 使用两个独立实例。体验授权另用共享体验会话验证。工具回执、失败与取消按声明覆盖。参考 [Codex](../../../../app/backend/tests/check_isolated_codex.py)、[OpenCode](../../../../app/backend/tests/check_isolated_opencode.py)、[Antigravity](../../../../app/backend/tests/test_isolated_antigravity.py)、[dsh](../../../../app/backend/tests/check_isolated_dsh.py)和[账号链路](../../../../app/backend/tests/check_isolated_accounts.py)。先读对应夹具的程序资格和参数，`check_*.py` 按需显式指定。
- 验证整个插件契约时按[收集与对账](../../../../docs/技术验证/Harness插件契约测试方案.md#5-执行入口)使用 JUnit 与 `check_report.py`，前端 HP-04 另核对。缺程序、未收集或跳过均不能写成通过。
- 按[验收要求](../../../../docs/技术验证/Harness兼容性与运行限制验证方案.md#实施后验证入口)分开记录平台、架构、程序及组件版本、认证路径、后端与浏览器、上游真实性、实际通过项和未验原因。真实账号和可能计费的操作须在授权范围内。不得把真实 CLI 加合成上游当作真实计费或正式发布证明。

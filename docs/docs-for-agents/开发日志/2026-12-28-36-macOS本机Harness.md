# macOS 本机 Harness 接入

基于 v0.4.3 的本地测试提交 `044ed2b`。目标是 ARM64 安装包启动和首次接入已有程序、连接与模型。只在隔离实例中验收，沿用原 macOS 用户。执行开关启用，开发项目开关关闭，正式发布另行验收。

## 复现与处理

- Codex CLI 0.180.0-alpha.5.1 单文件副本启动退出 137，系统验签返回 -420，Curio 报 `SANDBOX_CHECK_FAILED`。同摘要原件和完整 CLI 包可执行。补齐桌面嵌套入口及 codesign 内联要求，导入、复验和独立运行器共用[签名文件清单](../../../app/backend/src/account_programs/codex_bundle.py)，核对原件与副本。首次检测区分接入失败和无有效连接。
- agy 1.6.4 本机登录可读，受管检查报 `PROVIDER_UNAVAILABLE`。系统 HTTPS 代理启用且 DNS 返回占位地址，显式使用同一代理后身份确认通过。按[系统代理规则](../../../app/backend/src/isolation/README.md#继承主机代理)补 macOS 的 HTTPS 设置及域名排除项。
- OpenCode 2.6.7 的管理服务已提供目录，清理时第二次组终止信号触发 EPERM。按子进程对象去重，保留首次拒绝。独立复查读到 OpenAI 的 81 个目录项以及自定义服务的 4 个目录项，数量随程序版本和配置变化。
- 首轮程序接入成功后，Codex 加密解析曾出现 `ResolutionError`。同一检查入口随后返回 9 个模型。macOS 的计时检查仅在业务请求前对临时传输失败重试，原定时器和路由策略继续生效。
- DeepSeek Harness 桌面版 0.4.0-rc.1 可从应用目录发现。首次检查发现一条 API Key，程序自动接入成功，目录报 `CATALOG_UNAVAILABLE`。实测加密 DNS 的 AAAA 查询在 TLS 握手时遇到连接重置。首次 A 查询成功后只重试 AAAA，约 8.76 秒完成解析，约 16.94 秒收到目录 HTTP 200，约 18.59 秒列出 1 个模型。改用现有连接检查的整体在线时限，避免 8 秒内层超时截断该 GET。证书拒绝和连接重置分别测试。

## 首检复查

- [本机来源检测](../../../app/backend/src/personal_connections/native.py)按来源最多检查 5 次，包含首次。复查前核对授权和来源，使用新的计时器与执行许可。首次检测接口只向管理员提供当前轮次和上限。可用、停用、需要认证、没有模型、来源变化均直接结束当前检查。
- [队列](../../../app/backend/src/personal_connections/refresh.py)允许 macOS 不同 Harness 同时检测，同一 Harness 的连接按顺序检查。手动刷新和首屏轮询不会并发重复执行同一后台检查。程序与授权修订一致时，区分配置读取不完整、完整扫描为空、验证中断和网络检查次数耗尽。
- 模拟回归覆盖第 2 次、第 5 次成功，5 次失败，复查期间登出、停用，明确拒绝认证和助手授权。调度用例复核第一款仍在等待时第二款可独立完成。首次检测组件覆盖进度、终态与连接选择。

## 证据与边界

- 后端执行 `uv run --project app/backend --frozen pytest -q app/backend/tests/test_macos_harness.py app/backend/tests/test_egress_proxy.py app/backend/tests/test_isolation_windows.py::test_windows_native_x64_is_independent_of_release app/backend/tests/test_isolated_dsh.py::test_dsh_upstream_never_uses_local_bootstrap_budget app/backend/tests/test_local_connections.py::test_native_remote_discovery_rotation_and_revocation app/backend/tests/test_local_connections.py::test_agy_host_identity_is_live_and_administrator_only app/backend/tests/test_personal_concurrency.py::test_boot_refresh_admits_once_before_waiting_for_oauth`，105 项通过。平台分支模拟验证 macOS 重试次数和 Windows、Linux 单次行为。目标 Python 文件 Ruff 和 Pyright 通过。
- 前端执行 `pnpm --dir app/frontend test tests/components/harnessModels.test.ts -t 首次检测` 和 `pnpm --dir app/frontend test tests/components/personalConnections.test.ts -t 本机`，共 13 项通过。前端类型检查通过。
- macOS 15.8.3 ARM64，使用打包的 Python 3.12、Node 22 和配套 ACP 2.14.1。安装 DeepSeek 前，WebKit 首屏可选 Codex 订阅、OpenCode 的 OpenAI 和自定义连接、Antigravity 的 Google 订阅。
- 加入整条连接自动复查前，安装 DeepSeek 后重新构建 DMG，SM-01～06、镜像校验、SHA256 和安装副本签名校验通过。用新数据目录启动，四项 `program.automatic` 审计均为 `ok`。通过与首次检测页相同的 `GET /capabilities?first_use=true` 接口确认结果。首检 OpenCode 和 Antigravity 可用，Codex 和 DeepSeek 返回 `CATALOG_UNAVAILABLE`。加密 DNS 在重试耗尽后仍可能失败，诊断见 `ResolutionError` 与 `InterruptedHandshake`。
- 通过同一实例的本机连接刷新入口复检。DeepSeek 第一次复检即返回 `ready` 和 1 个模型 `deepseek-flash`，Codex 多次复检后返回 9 个模型。该实例复查后四款均为 `available=true`、`catalog_state=ready`，共 5 条连接。该结果包含人工触发复查，弱网冷启动仍需持续观察。
- 最终版 DMG 再次通过 SM-01～06、CRC、SHA256 与安装副本签名校验。全新实例只轮询首次检测接口，四款程序均自动接入。Codex 订阅列出 9 个模型，OpenCode 的 OpenAI 和自定义连接均可用，DeepSeek 的 API Key 列出 `deepseek-flash`。这三款自动完成，无手动复查。Antigravity 的 Google 订阅先后出现第 2、3、4、5 次进度，最后一次结束后才返回 `NATIVE_NETWORK_UNAVAILABLE`，其余三款持续可用。此前版本曾成功识别同一 Google 登录。
- 未发起模型问答，未验证 API Key 的上游计费权限。未重跑 Windows 或 Linux 真机。签名发布、公证和开发项目仍待独立验收。

技能复盘见[按症状排障](../../../.agents/skills/curio-harness-adapter/references/lessons.md)，补充签名副本、系统代理和重复回收的区分方法。

## agy 登录耗时与首次选择

原始采样在启动后约 0.2 秒请求 Google。加密解析的一条记录发生 TLS 连接重置，约 7.9 秒完成 DNS，15.27 秒请求被取消，Curio 报 `PROVIDER_UNAVAILABLE`。对照采样提前完成解析，耗时 14.12 秒，随后 CLI 约 7.65 秒确认登录，Google 返回 HTTP 200。两次网络状况不同，测量用于定位 CLI 等待窗口，不能据此推导固定加速比。

macOS 预先准备登录域名的 Fake-IP 映射，保留原 75 秒在线检查预算和 5 次上限。首屏收到 `progressive_discovery` 时先展示可选模型，其他程序继续检测。后台刷新期间保留有效选择，用户可直接确认。29 项后端定向测试和 4 项首次检测组件测试通过，前后端类型检查通过。技能复盘已补充约 15 秒时中断的排查入口。

优化后重建 DMG，六项冒烟、镜像和应用签名校验通过。全新数据目录启动后，每 3 秒读取首次检测接口。约 19.2 秒观察到 OpenCode 就绪并允许提前选择，约 43.5 秒观察到 Codex 就绪，约 55.7 秒观察到全部就绪。Codex 订阅有 9 个模型，OpenCode 有 2 条连接，Google 订阅有 8 个模型，DeepSeek Key 有 1 个模型。全程未手动复查。时间按启动前创建数据目录计算，包含启动及轮询间隔。前端选择和保留行为由组件用例验证。

# Antigravity 订阅双额度池

- 已实施。按 [AGY-06](../../产品设计/Antigravity接入与设置PRD.md#google-订阅额度) 与 [AC-29](../../产品设计/产品需求文档.md#59-实时余量) 接通账号版 Google 订阅。核对两组并发查询、独立重置、缺项、真实零值、未知模型和 Key 跳过、撤权和连接隔离。
- 先修订接入文档。沿用工作区按需查询、隔离驱动和「＋」菜单，独立登录与管理员本机复用都只使用本人授权。用合成账号和受控上游验证，不使用私人凭据。

## 实施与验证

- [共用查询](../../../app/backend/src/workspaces/usage_watch.py)按 `report_key` 合并，按变动的 `pool_id` 分发。订阅与旧路径共用[分组映射和解析](../../../app/backend/src/harness_plugins/antigravity/quota.py)。同连接未知模型不查询，未确认的分组、重复周期、非法比例和错误时间单独跳过。现有界面按模型池读取，无新增接口或设置。
- [实测范围](../../技术验证/Antigravity接入验证.md#订阅双额度池)覆盖真实 agy 1.6.0 的隔离协议和 1.6.2 的双账号链路。两版命令都曾在一次运行中请求两次额度摘要。只合并 Curio 的调用，不假设底层 HTTP 次数。
- 后端凭据与隔离完整专项、HP-01 及定向解析与双账号用例去重共 467 项通过。专项与 HP-01 合跑 461 项，已单独通过的 3 项未重复执行，另有 2 项解析和 1 项双账号。前端连接专项 75 项、额度与首页组件 3 项通过。应用类型检查、改动文件 Ruff 检查通过。
- 未构建、未做浏览器联调或其他平台验证。实账验收仍需在本人授权下对照官方命令核对两组命名、余量与重置时间。
- 技能复盘　[认证与账号](../../../.agents/skills/curio-harness-adapter/references/authentication.md#一次查询多个额度池)补充多池查询契约，[对照工具](../../../.agents/skills/curio-harness-adapter/scripts/inspect_harness.py)显示模型额度分组。依据为并发查询和分支推送用例。模拟服务缺少 `displayName` 的复现与修复见[排障记录](../../../.agents/skills/curio-harness-adapter/references/lessons.md#按症状排障)。

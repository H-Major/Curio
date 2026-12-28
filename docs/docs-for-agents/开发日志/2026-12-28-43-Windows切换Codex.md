# Windows 切换 Codex 后程序不可用

## 原因与验收条件

Windows x64 v0.4.3 的审计记录显示，20:19:54 自动选用并启用了 Codex。Windows AppX 部署事件 400、472 记录 20:29:25 同一个商店包从 D 盘移至 C 盘，原包目录被移走。20:33:32 Curio 记录 `HARNESS_UNAVAILABLE`，20:33:47 自动接入再次成功。随后安装版能力接口返回 9 个模型，额度缓存过期后的查询也成功。

[切换时的额度读取](../../../app/frontend/src/composables/useComposerQuota.ts)经 [UsageWatch](../../../app/backend/src/workspaces/usage_watch.py) 进入程序复核。旧路径失效后 [Programs._matches](../../../app/backend/src/account_programs/service.py) 撤下程序，随之[清空原生来源和目录](../../../app/backend/src/personal_connections/refresh.py)。启用偏好、安装记录仍在，重新接入完成前菜单缺少可用模型。原始审计没有保留每一步调用，以下重放验证了这条故障路径。

## 修复与验证

- [同一商店包迁移](../../系统设计/专题设计/Harness自动接入与依赖托管.md#桌面端程序来源)复核成功后保持同一程序对象，不发撤销事件。保留原始选择记录，运行时使用新路径。前端仍按实际可用模型筛选，无须放宽菜单或发送条件。
- Windows 安装版 Python 3.12、Codex CLI 0.180.0-alpha.5.1、ACP 2.14.1、Node 22.22.2。只读取得程序选择，在内存中将主程序入口和路径还原到旧卷，按旧路径重算组合与指纹。原版 `Programs.verify` 返回空、报 `PROGRAM_CHANGED` 并要求重扫。加载工作树源码后，同一输入通过实际 AppX 查询、验签和文件复核，首次约 8.4 秒，再次复核也保留原程序。未改安装文件和持久配置。
- WSL2 下 3 项定向回归通过。[自动接入](../../../app/backend/tests/test_automatic.py)的 `test_codex_desktop_move_keeps_active_program` 验证迁移后仍就绪且设置显示新路径。[手选与文件变更](../../../app/backend/tests/test_desktop_programs.py)的 `test_desktop_move_requires_automatic_selection_and_identical_files`、[商店包筛选](../../../app/backend/tests/test_isolation_windows.py)的 `test_codex_store_move_requires_same_registered_package` 覆盖拒绝边界。改动 Python 文件 Ruff 检查通过。
- 未重打安装包、操作 WebView 或发送真实问题。未实测逆向移盘。新路径仅在当前进程复用，重启时若持久选择仍指向旧卷会再次验签。
- 技能复盘　[自动探测](../../../.agents/skills/curio-harness-adapter/references/installation.md#桌面端内置-cli)补充可选回调与实际路径，[排障案例](../../../.agents/skills/curio-harness-adapter/references/lessons.md#ac-50-个人工作台)记录移盘事件与复核依据。

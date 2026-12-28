# Codex 普通聊天 Code Mode

- 目标与定位　新导入的本机 Codex 带有配套主机，但普通聊天首次使用原生工具时，CLI 副本旁缺少该文件。开发项目事先运行过会留下副本，掩盖缺失。
- 修复　[Driver.generate](../../../app/backend/src/isolation/driver.py) 按 `turn.personal` 复用[原生启动前校验](../../系统设计/专题设计/管理员开发项目.md#codex-code-mode)。仅按插件声明取同一安装包内的文件。未改变受管挂载、功能开关或旧记录处理。
- 回归　WSL2 在 app/backend 运行 `uv run --offline --frozen pytest -q tests/test_automatic.py::test_codex_personal_chat_prepares_imported_host tests/test_isolated_dsh.py::test_each_opaque_grant_turn_requires_intact_program_and_secret`，2 项通过。首项修复前复现文件缺失，修复后替身问答入口可见正确副本，原件替换后拒绝原生启动，常规复核仍通过。第二项核对受管执行不请求助手。改动的 Python 文件通过 Ruff。
- Windows x64 实测　Python 3.12.16 在临时实例用 `selection.capture` 导入已登记的 Codex 商店包 26.1218.6710.0。常规复核未复制主机。通过 `Driver.generate` 发起合成原生请求，进入替身问答入口时，CLI 同目录的 `codex-code-mode-host.exe` 已就位且摘要匹配。使用替身适配器和模拟执行资格，未访问用户实例或发送真实问题。未重打安装包，实际 Code Mode 调用与回执待验。无前端、认证或协议变化，按调用路径免测。
- 技能复盘　更新[程序接入](../../../.agents/skills/curio-harness-adapter/references/installation.md#用户选用程序)和[缺失告警](../../../.agents/skills/curio-harness-adapter/references/lessons.md)，依据[新导入回归](../../../app/backend/tests/test_automatic.py)和上述 Windows 文件核对，补充首次启动顺序。

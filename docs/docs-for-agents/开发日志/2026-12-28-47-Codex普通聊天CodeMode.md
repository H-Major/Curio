# Codex 普通聊天 Code Mode

## 初版启动时补齐（已由下文调整）

- 目标与定位　新导入的本机 Codex 带有配套主机，但普通聊天首次使用原生工具时，CLI 副本旁缺少该文件。开发项目事先运行过会留下副本，掩盖缺失。
- 修复　[Driver.generate](../../../app/backend/src/isolation/driver.py) 按 `turn.personal` 复用[原生启动前校验](../../系统设计/专题设计/管理员开发项目.md#codex-code-mode)。仅按插件声明取同一安装包内的文件。未改变受管挂载、功能开关或旧记录处理。
- 回归　WSL2 在 app/backend 运行 `uv run --offline --frozen pytest -q tests/test_automatic.py::test_codex_personal_chat_prepares_imported_host tests/test_isolated_dsh.py::test_each_opaque_grant_turn_requires_intact_program_and_secret`，2 项通过。首项修复前复现文件缺失，修复后替身问答入口可见正确副本，原件替换后拒绝原生启动，常规复核仍通过。第二项核对受管执行不请求助手。改动的 Python 文件通过 Ruff。
- Windows x64 实测　Python 3.12.16 在临时实例用 `selection.capture` 导入已登记的 Codex 商店包 26.1218.6710.0。常规复核未复制主机。通过 `Driver.generate` 发起合成原生请求，进入替身问答入口时，CLI 同目录的 `codex-code-mode-host.exe` 已就位且摘要匹配。使用替身适配器和模拟执行资格，未访问用户实例或发送真实问题。未重打安装包，实际 Code Mode 调用与回执待验。无前端、认证或协议变化，按调用路径免测。
- 技能复盘　更新[程序接入](../../../.agents/skills/curio-harness-adapter/references/installation.md#用户选用程序)和[缺失告警](../../../.agents/skills/curio-harness-adapter/references/lessons.md)，依据[新导入回归](../../../app/backend/tests/test_automatic.py)和上述 Windows 文件核对，补充首次启动顺序。

## 提前到程序导入

- 自动接入和手选通过 [selection.capture](../../../app/backend/src/account_programs/selection.py) 开启 `with_helper`。[inventory.capture](../../../app/backend/src/account_programs/inventory.py) 在发布前一并复制、校验，失败清理未发布目录。只列候选不复制，正常首次聊天仅复核。未增加迁移或下载。
- WSL2 下 [test_codex_personal_chat_reuses_prepared_host](../../../app/backend/tests/test_automatic.py) 和 [test_codex_development_helper_is_bound_to_selection](../../../app/backend/tests/test_account_programs.py) 通过，覆盖自动与手选、首次问答文件身份和修改时间不变、替换拒绝和受管挂载。改动 Python 文件通过 Ruff。
- Windows x64 沿用上文的临时实例和模拟问答入口，导入完成即核对 68,014,896 字节的主机副本摘要，首次原生问答复核文件标识与时间均未变化。未调用真实模型或重打包。其余平台沿用相同导入分支，未逐端实测。
- 技能复盘　依据上述两项回归与 Windows 文件核对，更新[导入时机](../../../.agents/skills/curio-harness-adapter/references/installation.md#用户选用程序)和[排障顺序](../../../.agents/skills/curio-harness-adapter/references/lessons.md)。

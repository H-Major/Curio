# Codex 开发项目 Code Mode

- 已修复[原生连接实测](2026-12-24-19-Codex开发项目原生连接.md#验证)的缺失告警。本机原安装包带有辅助程序，Curio 导入时只复制 CLI。断网使用合成登录跟踪 0.179.0 的文件查找，原安装目录在 PATH 上仍只检查 CLI 同目录，补入同目录即可找到。
- [开发启动](../../系统设计/专题设计/管理员开发项目.md#codex-code-mode)按需补齐受控副本。旧记录的 Linux x64 组合按文件摘要识别，0.179.0 在独立安装及编辑器发行包交叉核对，0.180.0 在独立安装和 app-server-daemon 安装目录交叉核对。新手选记录直接绑定自己的辅助程序摘要，无须为新版本维护摘要表。

## 验证

- [定向用例](../../../app/backend/tests/test_account_programs.py) 2 项通过，覆盖候选过期、并发补齐、旧版配对、原件链接、替换和副本篡改、受管挂载。Harness 专项去掉这两项，另加开发项目原生审批和分支历史用例，后端 183 项、前端 150 项通过。隔离专项 340 项通过，3 项 Antigravity 实包用例因未指定 agy 跳过。Ruff 和 Pyright 检查通过。
- WSL2 开发入口、已有 CLI 0.179.0 与 codex-acp 2.17.0，经授权登录管理员，原生订阅 `gpt-6-luna / low` 只提交一次。未重选程序，观察到私有副本的 `codex-code-mode-host` 进程。原生会话有一次 `exec` 调用 `text(137 * 213 + 57)` 和对应输出，Curio 正文仅为 `29238`。已清理临时项目、工作目录并退出本次登录。保留原生历史。
- 未实测其他版本的工具调用、独立执行账号、其他系统及浏览器。原安装缺少主机时不从其他版本或网络补装。
- 技能复盘。补充[声明与旧副本](../../../.agents/skills/curio-harness-adapter/references/installation.md#用户选用程序)和[按缺失提示定位](../../../.agents/skills/curio-harness-adapter/references/lessons.md#按症状排障)。

# CurioTree P0 技术验证实验（Codex ACP）

本目录用于执行 `docs/技术选型/最新-技术选型清单v1.3.md` 第 10 节中的 6 项 P0 技术验证（`T01`、`T02`、`T12`、`T13`、`T14`、`T15`）。

## 环境准备

需要 Python 3.12（含 SQLite `>= 3.51.3`）与 Node.js（用于运行 `@agentclientprotocol/codex-acp`）：

```bash
cd experiments/acp-verify
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm install
```

## 运行验证

### 1. 零额度控制面与协议验证（不消耗模型 Prompt 额度）

```bash
.venv/bin/python verify_acp.py --mode zero-quota
```

验证内容：`initialize` 能力协商、`auth/status`、`quota/status`（实时 5h / Week 额度）、`session/new`、全量动态模型与思考强度切换及不兼容档位行为、非法模型/档位拒绝、`session/resume`、学习模式 `CODEX_CONFIG` 与独立 `CODEX_HOME` 启动校验，以及 `T13` 上下文隔离与超限逻辑。

### 2. 完整实测（含真实 Prompt 轮次，需 5h 额度可用）

```bash
.venv/bin/python verify_acp.py --mode full
```

在 `zero-quota` 基础上，仅对测试会话指定 `gpt-6-luna` + `low`（不改动 `~/.codex/config.toml`），补测：
- `T01`：中文流式多轮、双会话并发不混淆、运行中 `session/cancel` 后继续提问；
- `T02`：隔离工作目录内尝试读本地金丝雀文件、写文件、执行命令的实际阻止结果；
- `T12`：连续两轮联网查证任务的 `webSearch` 工具事件；
- `T14`：流式提问期间的 `usage_update` 与提问后 `quota/status` 实时变化。

> 输出会自动脱敏邮箱、账号 ID、凭据及本机家目录路径。

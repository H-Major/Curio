# 参与贡献

感谢你对 **CurioTree（好奇树）** 的关注！无论是报告缺陷、提出功能建议、完善文档，还是提交代码修复与新特性，我们都非常欢迎。

---

## 贡献方式

- **报告缺陷（Bug Report）**：提交 Issue 前请先检索是否已有相似反馈；提交时请尽可能附带操作系统、浏览器版本、复现步骤、预期行为与实际表现，以及相关日志或截图（请脱敏个人凭据与隐私数据）。
- **功能建议（Feature Request）**：请说明使用场景、核心痛点与期望交互；涉及较大改动时，建议先通过 Issue 讨论方案，达成共识后再提交 Pull Request。
- **代码与文档（Pull Request）**：欢迎修复问题、补充测试、优化交互或同步完善项目文档。

---

## 项目结构与开发环境

### 目录概览

| 目录 / 文件 | 说明 |
| --- | --- |
| [`app/frontend/`](app/frontend/README.md) | 前端应用（Vue 3 + TypeScript + Pinia + Tailwind CSS） |
| [`app/backend/`](app/backend/README.md) | 后端服务（FastAPI + SQLAlchemy + Alembic + Codex ACP） |
| [`docs/`](docs/AGENTS.md) | 产品需求、系统设计、接口契约与协作规范 |
| `scripts/` | 分平台环境配置与启动脚本（`linux/`、`macos/`、`windows/`） |
| `tests/` | 系统集成与端到端测试目录 |

更多架构与设计约定，请查阅[文档导航](docs/AGENTS.md)和[系统总体设计](docs/系统设计/系统总体设计.md)。

### 本地环境配置与启动

在仓库根目录运行对应平台的脚本完成依赖安装与开发启动（中国大陆网络可使用带 `-cn` 后缀的脚本镜像加速）：

| 平台 | 配置环境 | 启动开发服务 | 离线模拟模式（无需真实 Codex） |
| --- | --- | --- | --- |
| Linux / WSL2 | `./scripts/linux/setup.sh` | `./scripts/linux/dev.sh` | `./scripts/linux/dev.sh --provider fake` |
| macOS | `./scripts/macos/setup.sh` | `./scripts/macos/dev.sh` | `./scripts/macos/dev.sh --provider fake` |
| Windows (PowerShell) | `.\scripts\windows\setup.ps1` | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Provider fake` |

- 如需仅调试前端界面与协议边界状态，可在 `app/frontend/` 中执行 `VITE_USE_MOCK=true pnpm dev` 启动前端 Mock 模式。
- 详细前置条件、端口顺延与各服务独立启动方式见 [README](README.md)、[后端开发文档](app/backend/README.md) 与 [前端开发文档](app/frontend/README.md)。

---

## 开发与提交流程

1. **切出工作分支**：Fork 本仓库后，基于最新基线分支创建独立的特性或修复分支（项目内部版本分支与版本号同步规范见 [Git 分支命名规范](docs/Agent协作/git分支命名规范.md)）。
2. **编码与文档同步**：
   - 遵循 [.editorconfig](.editorconfig) 的缩进与换行约定，保持变更聚焦，避免混入无关格式改动；
   - 修复问题或新增功能后请同步更新对应文档；涉及接口、数据库或页面交互的改动，以 `docs/系统设计/` 中的契约与规范为准。
3. **规范提交信息**：遵循 [Git Commit 命名规范](<docs/Agent协作/git commit命名规范.md>)，标题格式为 `类型(作用域): 中文描述`（作用域可省略，英文冒号后留一个空格，末尾不加句号）：
   - 常用类型：`feat`、`fix`、`refactor`、`perf`、`docs`、`test`、`style`、`build`、`ci`、`chore`、`revert`
   - 示例：`feat(frontend): 新增分支树导航`、`fix(backend): 修复子分支消息继承问题`、`docs: 润色贡献指南`
4. **本地验证**：提交前在受影响的目录运行对应检查，见[验证与检查](#验证与检查)。
5. **发起 Pull Request**：对照[Pull Request 清单](#pull-request-清单)完善说明后提交审阅。

---

## 验证与检查

在提交 Pull Request 前，请在对应子项目目录运行以下检查：

### 后端（`app/backend/`）

```bash
uv run ruff check     # 代码规范与 Lint 检查
uv run pyright        # 静态类型检查
uv run pytest         # 单元测试
```

> [!NOTE]
> 修改 REST/WS 接口或数据 Schema 时，请同步运行 `uv run python src/schema.py` 并检查生成的契约文件（`openapi.json`、`ws-client.json`、`ws-server.json`）。

### 前端（`app/frontend/`）

```bash
pnpm typecheck        # Vue + TypeScript 类型检查
pnpm lint             # ESLint 检查
pnpm test             # Vitest 单元测试与集成测试
pnpm build            # 生产构建验证
```

如需统一代码格式，可执行 `pnpm format`。

---

## Pull Request 清单

提交 Pull Request 时，请在描述中确认以下事项：

- [ ] 变更范围聚焦，提交历史清晰且符合 Commit 规范；
- [ ] 已运行受影响模块的检查与测试，并在 PR 中**如实说明已验证项与未验证项**；
- [ ] 涉及界面、流式交互或平台脚本改动时，已注明实际验证过的操作系统与浏览器范围；
- [ ] 已同步更新受影响的文档、Schema 或测试；
- [ ] 未包含本地配置、运行数据或任何敏感凭据。

---

## 隐私与安全

- **禁止提交敏感与运行数据**：请勿将 `.local/`、`codex-login/`、真实 `.env`、数据库文件（`*.db`、`*.sqlite*`）、日志、个人凭据或对话记录提交至版本库，完整忽略规则见 [.gitignore](.gitignore)。
- **安全问题披露**：如发现安全漏洞或权限绕过风险，请勿在公开 Issue 中直接披露可利用细节，建议联系仓库维护者私下反馈。

---

## Coding Agent 协作规范

本项目在架构与文档组织上原生面向 Coding Agent 协作开发。使用 Coding Agent 参与开发时，请额外遵循以下约定：

- **开发前对齐状态**：先阅读 [AGENTS.md](AGENTS.md)、[文档导航](docs/AGENTS.md) 与 [项目状态](docs/docs-for-agents/项目状态.md)，并结合 Git 核对当前工作区差异；
- **维护任务接续记录**：按 [开发记录与任务接续机制](docs/Agent协作/开发记录与任务接续机制.md) 维护任务日志；更新共享文档前先重读文件，仅修改当前任务对应的条目；
- **复杂决策确认**：遇到多项或复杂的需求决策时，按 [问卷形式完善文档](docs/Agent协作/问卷形式完善文档.md) 收集确认后再执行。

---

## 许可证

CurioTree 采用 [GNU Affero 通用公共许可证第 3 版](LICENSE.txt)（`AGPL-3.0-only`）。提交贡献即表示你有权按此许可证授权你的贡献，并同意项目按同一许可证发布这些贡献。

请保留 [NOTICE](NOTICE) 中的版权与许可声明。引入或升级第三方代码或素材时，请核对许可与预期用途是否兼容，更新[第三方清单](THIRD_PARTY_NOTICES.md)中的来源、版本和署名，并将许可全文与附带声明保存在 [license/](license/) 下。

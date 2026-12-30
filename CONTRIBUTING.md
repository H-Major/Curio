# 参与贡献

感谢你对 **Curio** 的关注！无论是报告缺陷、提出功能建议、完善文档，还是提交代码修复与新特性，我们都非常欢迎。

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
| [`app/desktop/`](app/desktop/README.md) | 可选 Windows、macOS 桌面客户端及独立依赖 |
| [`packaging/`](packaging/README.md) | 三端原生启动壳、统一组包与脱离仓库冒烟 |
| `scripts/` | 分平台环境配置与启动脚本（`linux/`、`macos/`、`windows/`） |
| `tests/` | 系统集成与端到端测试目录 |

更多架构与设计约定，请查阅[文档导航](docs/AGENTS.md)和[系统总体设计](docs/系统设计/系统总体设计.md)。

### 本地环境配置与启动

在仓库根目录运行对应平台的脚本完成依赖安装与开发启动（中国大陆网络可使用带 `-cn` 后缀的脚本镜像加速）：

| 平台 | 配置环境 | 启动开发服务 | 离线模拟模式（无需真实 Codex） |
| --- | --- | --- | --- |
| Linux / WSL2 x86_64 | `./scripts/linux/setup.sh` | `./scripts/linux/dev.sh` | `./scripts/linux/dev.sh --provider fake` |
| macOS ARM64 | `./scripts/macos/setup.sh` | `./scripts/macos/dev.sh` | `./scripts/macos/dev.sh --provider fake` |
| Windows x64 (PowerShell) | `.\scripts\windows\setup.ps1` | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Provider fake` |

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
4. 提交前按[验证与检查](#验证与检查)判断是否需要运行测试。
5. **发起 Pull Request**：对照[Pull Request 清单](#pull-request-清单)完善说明后提交审阅。

---

## 验证与检查

遵循[按改动验证](AGENTS.md#按改动验证)，先核对差异、调用链、契约和已有证据。**能从这些依据确定结果的部分不做测试。** 可以整项免测，也可以只测无法推断的关键分支。单个用例足够时，验证后即停。条件未变不复跑，禁止运行无关测试。

本工作区的模型调用范围与低成本选型见[真实模型调用授权](AGENTS.md#真实模型调用授权)。使用受控上游核对协议时，另列仍需真实模型确认的行为。

例如，只改站点协议且四款 Harness 仍调用同一业务接口时，核对共用路径和协议差异即可省去逐款付费问答。浏览器对 Cookie 的实际处理若仍有疑问，只验证对应的登录或续期场景。记录中简述免测依据，不把推断记成实测通过。

范围仍不明确时可在仓库根目录用[选测脚本](scripts/check.py)预览。脚本按路径给出候选范围，执行前先排除无关项与已有充分依据的部分。Linux、macOS、Windows 共用以下命令。

```bash
uv run scripts/check.py --plan              # 预览工作区对应的命令
uv run scripts/check.py                     # 执行工作区选测
uv run scripts/check.py --base origin/main  # 包括分支上已提交的改动
uv run scripts/check.py app/frontend/src/lib/accentTheme.ts
uv run scripts/check.py --group activation  # 只改了管理员启用联动时
uv run scripts/check.py --full              # 完整离线回归
```

默认合并已暂存、未暂存和 Git 未忽略的新文件，重命名同时看新旧路径。`--base` 从共同祖先算起。并行开发时直接列出本任务的仓库相对文件路径，多个路径用空格分隔。显式路径、`--base`、`--group` 和 `--full` 四选一，均可加 `--plan`。未指定路径且没有改动时不启动测试。

### 如何选择范围

| 改动 | 日常验证 |
| --- | --- |
| 文档、纯注释 | 核对内容、链接和 Git 差异。脚本识别文档，纯注释由开发者检查差异后判断 |
| 局部文案、颜色、间距 | 相关组件检查或现有用例，布局、焦点、触屏等需要时用浏览器确认 |
| 功能或缺陷 | 测变更行为与关联模块，优先复用用例或加入一组参数。跨层时核对真实请求、Mock、权限及消费端 |
| 身份、凭据、执行隔离、数据变更 | 核对权限拒绝、撤权、升级和失败回退等实际受影响的边界，只验证仍无法确定的部分 |
| 公共入口、大范围重构、版本发布 | 先核对共用路径和各端差异。只有局部验证不足或明确要求全量时才用 `--full`。正式验收所需的实机证据按[验证索引](docs/技术验证/验证状态索引.md)记录 |

专项可选 `auth`（认证和权限）、`policy`（管理员策略）、`credentials`（个人连接和凭据）、`isolation`（原生进程、受管网络和任务授权）、`storage`（存储与迁移）、`recovery`（备份与恢复）、`launcher`（运行入口）和 `harness`（插件契约和程序管理）。`activation` 专测全局与个人开关联动、权限、回滚和幂等。修改同一文件中的网络、授权或其他策略时使用更广的专项。

路径规则是维护在脚本中的推荐范围，无法推断所有间接依赖。源文件匹配多条规则时合并去重，未知源码回退到对应端完整回归。重命名测试或新增模块时同步检查映射。测试文件可以单独指定。对新风险优先在能复现它的最低层验证，组件测试保留可观察交互，避免重复挂载完整工作区、断言内部文件清单或固定非契约用词。

### 完整回归与持续集成

工作流使用 uv 托管的 Python 3.12，避免选到缺少[所需 SQLite](app/backend/src/db.py) 或 pip 资源的系统解释器。Windows 按原生 x64 架构与功能取证，不按 Windows 版本或版本类型分组。

[回归工作流](.github/workflows/regression.yml) 在 PR 上按基线选测，向 `main` 推送代码、每周一和手动触发时跑完整前后端和打包离线回归、前端类型检查和生产构建。[Harness 专项工作流](.github/workflows/harness-versions.yml) 继续独立核对插件覆盖和版本审核。仅改文档时跳过这两条工作流的代码检查。

需要指定可信 CLI、浏览器环境、真实账号或平台资格的检查仍按各自方案执行，跳过项单独报告。根目录 `tests/` 的浏览器脚本不会由选测命令自动启动。

[Windows 预检](.github/workflows/windows-preflight.yml)在相关拉取请求和手动触发时使用 Windows Server，覆盖文件、授权、回收和包校验。[Windows 原生 x64 复验](docs/技术验证/Windows原生适配验证方案.md#检查入口)在独立副本配置后运行 `.\scripts\windows\check-native.ps1`。传 `-IncludeSite` 可用 Git for Windows 验证管理员、可信体验、旧库迁移、个人问答、开发项目和恢复。可选 `-Samples` 使用本地固定样本，再加 `-Desktop` 验证三款实际桌面程序副本。均使用模拟上游。严禁把托管预检或模拟结果当成实机放行。

[打包与 Release 工作流](packaging/README.md#github-一键发布)变更可用 `uv run scripts/check.py --group packaging` 定向检查。普通回归只运行组包离线测试，原生组包与冒烟由发版工作流执行。

### 按需补充检查

按受影响范围选择下面的命令。类型、依赖或构建配置发生变化时检查相应类型和产物。执行过完整回归后无需重复运行同一套测试。

#### 后端（`app/backend/`）

```bash
uv run ruff check     # 代码规范与 Lint 检查
uv run pyright        # 静态类型检查
uv run --frozen pytest -q -rs     # 后端完整离线回归
```

> [!NOTE]
> 修改 REST/WS 接口或数据 Schema 时，请同步运行 `uv run python src/schema.py` 并检查生成的契约文件（`openapi.json`、`ws-client.json`、`ws-server.json`）。

#### 前端（`app/frontend/`）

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

Curio 采用 [GNU Affero 通用公共许可证第 3 版](LICENSE.txt)（`AGPL-3.0-only`）。提交贡献即表示你有权按此许可证授权你的贡献，并同意项目按同一许可证发布这些贡献。

请保留 [NOTICE](NOTICE) 中的版权与许可声明。引入或升级第三方代码或素材时，请核对许可与预期用途是否兼容，更新[第三方清单](THIRD_PARTY_NOTICES.md)中的来源、版本和署名，并将许可全文与附带声明保存在 [license/](license/) 下。

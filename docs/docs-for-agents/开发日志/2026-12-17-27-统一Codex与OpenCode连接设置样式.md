# 统一 Codex 与 OpenCode 连接设置样式及图标

- **目标与验收条件**：将「设置 → Harness 设置 → Codex → 连接」的界面风格统一为 OpenCode「连接」页的样式结构，并将两页卡片左上角的类终端图标替换为各自的非彩色官方简约单色图标；同步更新相关设计文档与前端说明，保持所有既有检测、安装、版本更新、登录与局域网只读行为不变。
- **关键变更与决策依据**：
  - 新增单色图标组件 [HarnessIcon.vue](../../../app/frontend/src/components/modals/HarnessIcon.vue)，使用 `currentColor`（无硬编码色值）提供 Codex 与 OpenCode 的官方简约单色 SVG 图标，分别接入 [CodexConnectionSettings.vue](../../../app/frontend/src/components/modals/CodexConnectionSettings.vue) 与 [ProgramSettings.vue](../../../app/frontend/src/components/modals/opencode/ProgramSettings.vue)。
  - 调整 [CodexConnectionSettings.vue](../../../app/frontend/src/components/modals/CodexConnectionSettings.vue) 对齐 OpenCode 连接页结构：顶栏仅保留标题与「重新检测」；主卡片改为无 `bg-[var(--bg-canvas)]` 的透明细边框卡片（`rounded-lg border p-3.5`），头部左置单色官方图标与程序状态/来源、右置 ACP 连接组件状态，去掉彩色胶囊徽标；「程序路径」与高级设置路径输入框统一为 `h-8 text-xs` 与 `Button size="sm"` 对齐；将「账号与服务」「模型」（检测到模型后提供「查看模型」跳转）与「高级设置 · ACP 连接组件」按 `border-t pt-4` 分区排布；局域网端同步展示无操作按钮的只读状态卡片。
  - 移除 [CodexInstall.vue](../../../app/frontend/src/components/modals/CodexInstall.vue) 多余的顶部分割线，避免与 `ProgramVersions` 出现双横线。
  - 调整 [CodexLogin.vue](../../../app/frontend/src/components/CodexLogin.vue) 在 `inSettings` 模式下的字号、按钮尺寸与授权中浅底面板样式（`rounded-lg bg-[var(--bg-subtle)] p-3 text-xs`），与 OpenCode 授权提示保持一致，同时保留主工作区顶部横幅原样。
  - 补充回归测试至 [codexConnection.test.ts](../../../app/frontend/tests/components/codexConnection.test.ts)，并同步更新 [UI 设计规范](../../系统设计/UI设计规范.md#47-设置弹窗与确认弹窗)、[Codex 本机复用与按需安装 PRD](../../产品设计/Codex本机复用与按需安装PRD.md#32-连接页) 与 [前端说明](../../../app/frontend/README.md#codex-设置)。
- **验证结果**：
  - 自动化校验：`cd app/frontend && pnpm typecheck && pnpm lint && pnpm test --maxWorkers=2 && pnpm build` 全部通过（21 个测试文件、168 项测试通过，架构守卫确认无硬编码十六进制色值；构建仅保留既有 chunk > 500 kB 提示）。
  - 浏览器视觉核对：通过无头 Chromium（Mock 模式）在 1280×820 深色/浅色模式及 390×844 窄屏下分别截图对比 Codex 与 OpenCode 连接页，确认两页的图标比例、卡片边框、输入框与按钮高度及分区间距一致。
  - 未执行项：未使用真实后端、真实 Codex/OpenCode 程序或物理局域网双端重测（本次仅涉及前端展示层样式与图标，不改动接口、Store 或持久化契约）。
- **遗留问题与下一步**：无阻塞项；如后续在「提供商」等其他页面也希望复用 OpenCode 官方图标，可按需复用 `HarnessIcon.vue`。

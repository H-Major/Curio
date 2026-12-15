# CurioTree 前端

基于 Vue 3（Composition API + `<script setup>`）+ TypeScript + Pinia + Vue Router + Tailwind CSS v4 + `shadcn-vue` + Lucide + Vite 构建。

## 快速启动

```bash
cd app/frontend
pnpm install
```

### 1. Mock 模式启动（无需后端，完整模拟 HTTP + WS 协议）

复制 `.env.example` 为 `.env.local`（默认 `VITE_USE_MOCK=true`），或直接在命令中注入环境变量：

```bash
VITE_USE_MOCK=true pnpm dev
```

Mock 模式内置丰富演示与验证场景：
- 7 层递归学习树（含侧栏无限缩进横向滚动与超 4 层折叠面包屑）、重叠锚点角标、历史只读版本及「原文定位失效」降级示例；
- 不同分支预置多档实时余量（正常 `68%`、`< 20%`、`< 10%`、`0%` 及「暂不可用」）；
- 在输入框中输入特定关键词可触发协议边界场景：`[审批]`（工具单次授权与超时）、`[断网]`（`SEARCH_UNAVAILABLE`）、`[断连]`（`CODEX_UNREACHABLE`）、`[模型不可用]`（三项恢复操作）、`[超限]`（`422 INPUT_TOO_LONG`）；在新建子分支抽屉中输入 `[摘要失败]` 可触发 `202 preparing -> failed (SUMMARY_FAILED)` 并保留草稿。

### 2. 对接真实本地后端

```bash
VITE_USE_MOCK=false pnpm dev
```

开发模式下 Vite 默认监听 `5173`（可通过 `CURIOTREE_FRONTEND_PORT` 覆盖），并将 `/api` 与 `/api/v1/ws` 代理至 `127.0.0.1:${CURIOTREE_PORT:-8000}`（也可通过 `VITE_API_BASE_URL` 自定义基址）。

根目录一键启动器会自动探测可用前后端端口并注入环境变量（默认 `8000` / `5173`，被占用时自动顺延），使用浏览器当前地址建立同源 HTTP 和 WebSocket 连接。局域网设备可打开启动时打印的 Network 地址。单独运行 `pnpm dev` 使用 Vite 的本机监听配置。

## 校验与构建命令

```bash
pnpm typecheck   # Vue + TypeScript 类型检查
pnpm lint        # ESLint 检查
pnpm test        # Vitest 单元测试与组件/Store 集成测试
pnpm build       # 生产构建（输出至 dist/）
```

## 目录说明

- `src/components/ui/`：`shadcn-vue` 基础原语（仅通过语义化 CSS 变量定制）
- `src/components/{layout,workspace,modals,views}/`：视图与业务组件层（仅依赖 Store 与引擎，不直连通信层）
- `src/stores/`：Pinia 5 域状态层（`tree`、`branch`、`run`、`usage`、`settings`）
- `src/api/`：HTTP 客户端、WS 管理器及可切换 Mock 适配器（`src/api/mock/`）
- `src/engine/`：纯 TypeScript 富文本渲染与选区/锚点高亮引擎（零 Vue/Pinia 依赖）
- `tests/`：前端单元测试（引擎、Store 协议、核心 UI 规范）

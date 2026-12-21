# 前端目录结构

```text
app/frontend/
├── public/      # 直接提供给浏览器的静态资源
├── src/         # Vue 应用源码
├── tests/       # 前端测试
├── AGENTS.md    # 前端目录指引
└── README.md    # 前端开发说明
```

## 开发与交接

- 按[仓库选测规则](../../AGENTS.md#按改动验证)验证。单一组件可用 `pnpm test tests/components/组件.test.ts`，交互联动再补对应 Store 或契约。纯状态逻辑直接测 Store，避免为其挂载整个工作区。测试须能独立运行。

从[根规范](../../AGENTS.md)和[任务导航](../../docs/AGENTS.md)进入，按任务选读。界面交互查 [UI 设计规范](../../docs/系统设计/UI设计规范.md)，状态归属查[前端架构](../../docs/系统设计/前端架构设计.md)。HTTP/WS 变更同步核对类型、Mock 与真实请求。 接口字段以[接口设计](../../docs/系统设计/接口设计.md)为准。

实现与需求冲突时按[冲突规则](../../docs/AGENTS.md#冲突与维护)记录。修复或新增功能后同步相关文档，按[接续机制](../../docs/Agent协作/开发记录与任务接续机制.md)独立维护本任务日志和共享进度条目，保留并行修改。

## 品牌图标与版本号

- 网页图标（favicon）与左上角品牌图标共用 `public/favicon.svg`（绿底 `#2F7D57` + 白色标志 `#FFFFFF`），固定配色，不得绑定主题 CSS 变量或随主题色改变。介绍页、登录和注册页的页眉使用独立的蓝紫渐变版 `src/components/intro/curio.svg`，保留白色标志。
- 左上角 `Curio` 旁以浅色小字号（`--text-muted`）展示当前版本号，值由构建配置从 `package.json` 的 `version` 字段自动注入。新建版本分支时按 `docs/Agent协作/git分支命名规范.md` 同步更新 `package.json` 的 `version`，禁止在组件中硬编码版本号。

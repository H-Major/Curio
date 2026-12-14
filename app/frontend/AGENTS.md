# 前端目录结构

```text
app/frontend/
├── public/      # 直接提供给浏览器的静态资源
├── src/         # Vue 应用源码
├── tests/       # 前端测试
├── AGENTS.md    # 前端目录指引
└── README.md    # 前端开发说明
```

## 品牌图标与版本号

- 网页图标（favicon）与左上角品牌图标共用 `public/favicon.svg`（绿底 `#2F7D57` + 白色标志 `#FFFFFF`），固定配色，不得绑定主题 CSS 变量或随主题色改变。
- 左上角 `CurioTree` 旁以浅色小字号（`--text-muted`）展示当前版本号，值由构建配置从 `package.json` 的 `version` 字段自动注入。新建版本分支时按 `docs/Agent协作/git分支命名规范.md` 同步更新 `package.json` 的 `version`，禁止在组件中硬编码版本号。

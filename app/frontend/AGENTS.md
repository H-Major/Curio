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

- 新增或修改模型选择列表时遵循[模型选择列表规范](../../docs/系统设计/UI设计规范.md#模型选择列表)。按提供商名称分组，模型行和选中值不重复显示提供商。标题生成、分支总结、默认模型及 Harness 设置的勾选列表都适用。复用 [ModelChoiceList](src/components/workspace/ModelChoiceList.vue) 或其[分组逻辑](src/composables/useModelChoices.ts)。

- 按[仓库选测规则](../../AGENTS.md#按改动验证)先推断，能确定的部分免测。仍需验证单一组件时可用 `pnpm test tests/components/组件.test.ts`，交互联动再补对应 Store 或契约。纯状态逻辑直接测 Store，避免为其挂载整个工作区。测试须能独立运行。

从[根规范](../../AGENTS.md)和[任务导航](../../docs/AGENTS.md)进入，按任务选读。界面交互查 [UI 设计规范](../../docs/系统设计/UI设计规范.md)，状态归属查[前端架构](../../docs/系统设计/前端架构设计.md)。HTTP/WS 变更同步核对类型、Mock 与真实请求。 接口字段以[接口设计](../../docs/系统设计/接口设计.md)为准。

实现与需求冲突时按[冲突规则](../../docs/AGENTS.md#冲突与维护)记录。修复或新增功能后同步相关文档，按[接续机制](../../docs/Agent协作/开发记录与任务接续机制.md)独立维护本任务日志和共享进度条目，保留并行修改。

## 品牌图标与版本号

- 网页标签、移动端启动区、介绍页页眉、账号表单、中转站和中英文 README 共用 `public/favicon.svg`。SVG 内嵌浅底蓝紫笔触「C」的压缩图像，固定配色，不绑定主题 CSS 变量。用同一原图导出 180、192、512 像素的主屏幕 PNG，并为 Android 单独导出留有安全边距的 512 像素 `icon-maskable-512.png`。主屏幕 PNG 铺满方形画布，由系统裁切。清单中的图标使用相对于清单的 URL，使独立发布的介绍页读取同一批资源。
- 桌面端图标由 `app/desktop/install.py` 与 `packaging/build.py` 从 `public/icon-512.png` 裁切圆角（半径 `25%`，对齐 `favicon.svg`）。同时用 `rounded_icon(source, 32)` 更新 Go 启动壳内嵌的 `packaging/launcher/curio.png`。
- 替换 SVG 时同步更新 `index.html` 中 `favicon.svg?v=` 后的值，取文件 SHA-256 的前 8 位小写十六进制字符。浏览器通过新地址刷新标签图标，[外观用例](tests/components/appearance.test.ts)会核对。
- 介绍页页眉在 `Curio` 左侧显示图标，右侧显示 [APP_VERSION](src/lib/appVersion.ts)。介绍页预览、账号页和宽屏工作区左上角显示字标，窄屏工作区抽屉有选机入口时改用电脑图标与主机名。本机介绍页和网页标题的版本号由构建配置从 `package.json` 的 `version` 字段自动注入。中转站介绍页例外，页眉、网页标题和下载区共用[站点确认的正式版](../../docs/系统设计/专题设计/中转服务器.md#介绍页自动读取正式版)。新建版本分支时按 `docs/Agent协作/git分支命名规范.md` 同步更新 `package.json` 的 `version`，禁止在组件中硬编码版本号。

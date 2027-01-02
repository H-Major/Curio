# Harness、模型与提供商图标

- `harness/light`、`harness/dark` 保存四款 Harness 标志。文件名使用 `codex`、`opencode`、`antigravity` 和 `deepseek-harness`，应用注册的 `dsh` 键由公共组件映射。
- [HarnessIcon](../../components/modals/HarnessIcon.vue) 在介绍页和工作区统一使用主题图标。Codex、Antigravity 和 DeepSeek Harness 保留彩色，OpenCode 保持灰阶。Codex 的深色素材将终端箭头和横线填充为白色。其他单色素材不参与渲染。
- 模型素材的版本、来源和改动见 [sources.json](models/sources.json)。Harness 的来源及第三方许可见 [品牌图标声明](../../../../../THIRD_PARTY_NOTICES.md#品牌图标)。

界面复用 [ModelIcon](../../components/ui/ModelIcon.vue)，传入原始目录记录或模型名。模型列表、发送框与会话行共用一套深浅主题资源。会话行跟随发送框的下一问选择，项目行使用文件夹。Harness 选择和设置仍用 Harness 图标。

## 识别模型图标

[modelIcon.ts](../../lib/modelIcon.ts) 提供两个入口。`resolveModelIcon(model)` 返回文件名去掉扩展名后的键，`modelIconUrl(model, theme)` 返回对应的本地资源地址。主题传入已解析的 `light` 或 `dark`。传入字符串表示模型名或原生 ID。传入目录记录时优先读取 `native_id`，识别不到再用去除连接后缀的 `label`。保留原始目录记录供识别，尤其是分组后名称变为「本机」的选项。

先规范化全半角、大小写、空白和连字符，移除路径前缀和展示注释。完整型号优先。其余名称按词从左到右，先检查同一位置的特定组合，再检查系列名和紧邻版本号的写法。例如 `Muse Spark` 使用 `meta`，`DeepSeek-R1-Distill-Qwen-32B` 使用 `deepseek`。解析为 `default` 时，ModelIcon 用灰色圆角底显示名称首个字母或数字（英文大写，中文保留首字），无名称则取原生 ID。忽略路径前缀。未选择、只有连接标识或没有可用字符时显示 M。静态 default.svg 同样显示 M。结果只用于展示，连接、计费及模型选择沿用原始标识。

优先用最近三个月公开发布的样本检查新规则，尤其注意跨系列名称与短词误匹配。新增素材时同步两个主题、来源清单和第三方声明。给有歧义的规则补充[正反例](../../../tests/engine/modelIcon.test.ts)。

介绍页使用[经核对的接入清单](../../../../../docs/技术验证/介绍页供应商与模型图标核对.md)。图标素材目录用于识别工作区里的模型，介绍页按已核对的服务路由挑选展示项。

## 提供商图标

`providers/` 保存 API Key 提供商图标。文件名用提供商品牌键，通用配色放在目录顶层，主题专用素材放在 `light/` 和 `dark/`。与模型或 Harness 共用标志时，将 SVG 复制到该目录，并在 [sources.json](providers/sources.json) 记录来源。

[keyProviderIcon.ts](../../lib/keyProviderIcon.ts) 按 API Key 预设 ID 匹配图标，明确列出共用品牌的地区和套餐。新增预设时同步添加图标或映射。自定义及未知预设用插头，[南航域名规则](../../../../../docs/产品设计/APIKey管理PRD.md#自定义服务)匹配时显示 [nuaa.svg](providers/nuaa.svg)。设置页和首次接入的供应商选择器、已保存 Key 列表均通过 [BrandIcon](../../components/ui/BrandIcon.vue) 与模型列表共用 16 px 正方形显示区域，保留图形比例。连接详情中的南航校徽也使用该尺寸。来源见[品牌图标声明](../../../../../THIRD_PARTY_NOTICES.md#品牌图标)。

# Harness 与模型图标

- `harness/light`、`harness/dark` 保存四款 Harness 标志。文件名使用 `codex`、`opencode`、`antigravity` 和 `deepseek-harness`，应用注册的 `dsh` 键由公共组件映射。
- `harness/mono` 保存五款单色 SVG。[HarnessIcon](../../components/modals/HarnessIcon.vue) 的 `monochrome` 属性让介绍页列表与菜单图示按前景色显示图标。WorkBuddy Code CN 在所有位置都使用 `codebuddy.svg` 双耳标志，单色版 DeepSeek Harness 使用 `deepseek.svg`。
- `models/light`、`models/dark` 保存模型品牌和提供方图标。文件名为小写英文品牌名，两种主题目录的文件名相同。识别规则集中在 [modelIconRules.ts](../../lib/modelIconRules.ts)，未知项使用 `default.svg`。
- 同一图形适用于两种主题时，两份文件内容相同。保留 OpenCode 官方灰阶、ChatGPT 和 Grok 黑白图形。DeepSeek 的蓝色图形增加白色内纹，外部透明。
- 模型素材的版本、来源和改动见 [sources.json](models/sources.json)。Harness 的来源及第三方许可见 [品牌图标声明](../../../../../THIRD_PARTY_NOTICES.md#品牌图标)。

界面复用 [ModelIcon](../../components/ui/ModelIcon.vue)，传入原始目录记录或模型名。模型列表、发送框与会话行共用一套深浅主题资源。会话行跟随发送框的下一问选择，项目行使用文件夹。Harness 选择和设置仍用 Harness 图标。

## 识别模型图标

[modelIcon.ts](../../lib/modelIcon.ts) 提供两个入口。`resolveModelIcon(model)` 返回文件名去掉扩展名后的键，`modelIconUrl(model, theme)` 返回对应的本地资源地址。主题传入已解析的 `light` 或 `dark`。传入字符串表示模型名或原生 ID。传入目录记录时优先读取 `native_id`，识别不到再用去除连接后缀的 `label`。保留原始目录记录供识别，尤其是分组后名称变为「本机」的选项。

先规范化全半角、大小写、空白和连字符，移除路径前缀和展示注释。完整型号优先。其余名称按词从左到右，先检查同一位置的特定组合，再检查系列名和紧邻版本号的写法。例如 `Muse Spark` 使用 `meta`，`DeepSeek-R1-Distill-Qwen-32B` 使用 `deepseek`。缺少可辨认系列、自动路由或只有连接标识时使用默认方块。结果只用于展示，连接、计费及模型选择沿用原始标识。

优先用最近三个月公开发布的样本检查新规则，尤其注意跨系列名称与短词误匹配。新增素材时同步两个主题、来源清单和第三方声明。给有歧义的规则补充[正反例](../../../tests/engine/modelIcon.test.ts)。

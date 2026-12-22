# 模型目录与选择

遇到少模型、同名冲突或档位不生效，沿四个位置追踪同一个样本。只用脱敏的原生标识、档位和来源，不保存账号目录原文。

1. **上游目录**　核对本人授权、项目与计费来源，读全分页，处理明确禁用和退役。结合程序可选项，区分未说明与明确不支持。原生 ID 保留大小写、分隔符和限定词，URL 路径组件单独编码、校验。参考 [Codex](../../../../app/backend/src/isolation/codex/capabilities.py)和 [Gemini Key](../../../../app/backend/src/isolation/antigravity/gemini.py)。
2. **原生选择**　用 [agent.identity / confirm](../../../../app/backend/src/harness_plugins/agent.py) 绑定程序与实际默认 Agent。用 [choices / effort_fields](../../../../app/backend/src/harness_plugins/catalog.py) 表示档位、标签和已知默认值。默认项不明确时不猜列表首项。显式档位不可用时保留用户选择并说明原因。
3. **Curio 展示**　插件 `selection(owner, cid, native)` 生成稳定且可区分来源的选择值。经 [Directory.publish / selections](../../../../app/backend/src/personal_connections/catalog.py)、[分页](../../../../app/backend/src/personal_connections/paging.py)与 [Provider.resolve](../../../../app/backend/src/workspaces/provider.py)反查。禁止按展示名去重、解析 UI 拼接文本或在前端静态枚举模型。检查两个连接有同名模型、一个连接移除和旧会话读取。
4. **实际请求**　用所选模型和档位重建预期上游目标，发送前比对最终请求。分别核对显式档、默认档、错档以及目录变更后的旧选择。冻结的目标失效时仅终止受影响的调用。

## 两种容易混淆的映射

- [Antigravity 订阅](../../../../app/backend/src/isolation/antigravity/subscription.py)的 ACP 给出模型组和 `thought_level`，上游按具体档位 ID 路由。沿 `grouped_models → options → target` 查分组、后缀、有效档位与实际请求。保留非分组模型路径。这个差异由适配器消化，公共模型仍分开保存 ID 与强度。
- [OpenCode](../../../../app/backend/src/isolation/opencode/runtime.py)的提供商原生档位可能和备用档位同名。保留参数来源，不能仅凭名称覆盖。自定义服务按其批准的协议和显式目录判断。

## 增量与弱网

[Discovery](../../../../app/backend/src/personal_connections/incremental.py) 在相同身份和授权范围复用元数据。变更会影响路由或能力的字段时，把这些字段纳入 `source / reuse` 的失效条件。只有整份目录的校验标识可用于整表复用。检查弱网、换号、换程序、端点变化与迟到结果。保留可见内容，发送仍复核授权，禁止靠旧缓存恢复失效权限。

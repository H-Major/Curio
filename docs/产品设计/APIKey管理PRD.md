# API Key 管理

在「设置 → API Key 管理」输入一次供应商密钥，选择要应用的 Harness。服务电脑上的各个连接沿用自己的模型目录和任务身份。该页面只列出由这里创建的连接。原有订阅、本机来源和单独添加的连接仍在「Harness 设置」管理。

## 配置

1. 在同一表单中搜索供应商、填写 Key。确认地区、套餐及服务主机。已选供应商切换为另一项时清空 Key。
2. 选择供应商后展开 Harness 按钮，默认选中所有可配置项。点按可取消，至少选择一项。程序不可用或停用时，可跳转对应设置安装或启用。已有 Codex 订阅时，OpenAI Key 可作为独立连接添加，保留原订阅。
3. 点「配置」。逐项检查连接并读取模型，成功后刷新可选模型，保留当前会话选择。无自动测试提问。部分服务只返回本地模型目录，保存成功无法保证 Key 有效、模型可访问或余额充足。
4. 部分失败保留成功项，可只重试失败项。结果不明时先核对已配置列表。更换及移除需确认，可能中止使用原连接的任务。

## 供应商与路由

按常用顺序维护 [PRODUCTS](../../app/backend/src/personal_connections/key_catalog.py)，无使用量跟踪。每个选项明确主机、支持的 Harness 和兼容接口初始模型。普通 API 与已收录的 Coding Plan、国内与国际服务分别列出。

| 供应商 | 可选 Harness |
| --- | --- |
| OpenAI | Codex、OpenCode、DeepSeek Harness |
| Google Gemini | Antigravity、OpenCode、DeepSeek Harness |
| DeepSeek、Anthropic Claude、通义千问、智谱 GLM、Kimi、MiniMax、OpenRouter、硅基流动、火山方舟、xAI、MiMo、OpenCode Zen / Go、NVIDIA、Groq、Mistral | OpenCode、DeepSeek Harness |
| 千问、智谱 GLM 的 Coding Plan 专用入口 | OpenCode |

OpenCode 使用原有官方连接或兼容服务模板。Zen 和 Go 在 OpenCode 内共用工作区连接，实际计费跟随所选模型。DeepSeek Harness 直连 DeepSeek，其他供应商使用预设的兼容服务。模板只提供初始模型，其他模型可在对应 Harness 的自定义连接中调整。各套餐可用工具、模型与额度由供应商决定。

## 管理与验收

- 同一供应商选项、同一 Key 合并为一行。只展示掩码、可用时的末四位和关联的 Harness。重复配置同一目标复用连接，冲突时保留原连接。
- 修改范围时从已有启用连接取用密钥，服务端只允许同一供应商选项。先添加再移除，添加失败时保留原连接。移除最后一项使用「删除 API Key」。
- 更换按连接独立生效。部分成功时新旧 Key 分行展示，重试只涉及未完成项。删除只清理对应 Curio 连接，不撤销供应商侧密钥。
- [连接与权限](../系统设计/专题设计/Harness接入与会话管理.md#个人登录与密钥) · [验证记录](../docs-for-agents/开发日志/2027-01-01-36-APIKey管理.md)

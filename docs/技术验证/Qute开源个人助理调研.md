# Qute 调研 · 开源个人助理如何接手一件事

2026-12-30 · [产品方案](../产品设计/Qute个人助理PRD.md) · [答卷决策记录](../docs-for-agents/开发日志/2026-12-30-01-Qute个人助理.md#答卷决策记录)

**最值得先做的是让用户隔天回来能说「接着昨天那份改」，同时放心地去问别的事。** 为此，聊天里需要知道用户指哪份交付物，后台需要知道任务做到哪一步。搜出几段相似的旧对话，只能解决其中一部分。

## 取样与证据

本文将 dot 暂按 [ChatGPT 的 dot](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot) 理解。关注持续跟进、在对话里改变方向、查看任务进展、必要时接手这四个体验。它有自己的云端电脑，能连接用户选用的应用。Qute 的出发点是用户自己的电脑和已有的 Harness。dot 仅作体验参照，以下架构判断来自开源项目。

按可核查的功能差异选择五款个人助理和一个记忆组件。下表链接固定到调研时查阅的仓库提交，便于后续比对。仅做文档与源码阅读，未安装运行、测速度或比较回答质量。右栏为调研阶段的建议，首版范围以[答卷后的 PRD](../产品设计/Qute个人助理PRD.md#首版范围)为准。

| 项目 | 用户能做什么 | 后台怎么做 | 对 Qute 的启发与代价 |
| --- | --- | --- | --- |
| **OpenClaw** | 在不同聊天入口交办任务，可让外部编程工具接管对话，也可只派一次工作 | [常驻 Gateway](https://github.com/openclaw/openclaw/blob/552d1c99883f8c3bc7afe7847a13ef6f14152ca8/docs/concepts/architecture.md#L10-L26) 管连接和事件。[ACP 两种交付路径](https://github.com/openclaw/openclaw/blob/552d1c99883f8c3bc7afe7847a13ef6f14152ca8/docs/tools/acp-agents/delivery.md#L12-L42)分别把输出送回绑定聊天或交给发起方汇总 | 默认由 Qute 统一答复。委派时记清谁收结果，避免助手和工具各回一次。要承担转述失真的风险，所以保留原始交付物 |
| **Hermes Agent** | 主对话可以继续，子任务另行工作。可单配压缩、视觉、审查等模型 | [子任务](https://github.com/NousResearch/hermes-agent/blob/b0f071ddd9998a78116cf9cadaceb3826ee70388/apps/docs/content/en/user-guide/features/delegation.md#L7-L22)有独立上下文和终端，向上返回摘要。[模型设置](https://github.com/NousResearch/hermes-agent/blob/b0f071ddd9998a78116cf9cadaceb3826ee70388/apps/docs/content/en/user-guide/configuring-models.md#L94-L114)和[辅助调用入口](https://github.com/NousResearch/hermes-agent/blob/b0f071ddd9998a78116cf9cadaceb3826ee70388/agent/auxiliary_client.py#L1-L8)按用途分派，也能配置后备路径 | 用户设置常用组合，助手按用途和难度选用。辅助调用的用时和用量在详情中查看 |
| **nanobot** | 在原聊天里追问、补充或停止某个子任务，长期积累偏好 | [主循环](https://github.com/HKUDS/nanobot/blob/737cdf87b9caf46d9e778e49a10fcb2bfa360c41/nanobot/agent/loop.py#L22-L68)连接消息、会话、压缩和子任务。[记忆流程](https://github.com/HKUDS/nanobot/blob/737cdf87b9caf46d9e778e49a10fcb2bfa360c41/docs/memory.md#L10-L31)把早期对话摘要存入历史，Dream 再整理常驻资料和按需阅读的专题，更新可回看 | 分开做上下文压缩和长期记忆整理。[跨话题共享](https://github.com/HKUDS/nanobot/blob/737cdf87b9caf46d9e778e49a10fcb2bfa360c41/docs/memory.md#L49-L54)方便，却可能把甲项目习惯带给乙项目，Qute 需标适用范围 |
| **NanoClaw** | 在聊天中把工作交给配好不同工具的助手，分别持有工作文件和记忆 | [路由代码](https://github.com/nanocoai/nanoclaw/blob/1dd85746fbce4e60610990b79a79fb307f3fdd58/src/router.ts#L1-L36)将输入定位到会话。[主机与容器](https://github.com/nanocoai/nanoclaw/blob/1dd85746fbce4e60610990b79a79fb307f3fdd58/README.md#L211-L231)用独立收发库交换任务与回执，执行环境按会话启动。[运行时选择](https://github.com/nanocoai/nanoclaw/blob/1dd85746fbce4e60610990b79a79fb307f3fdd58/README.md#L104-L115)包含 Codex、OpenCode 等 | 分开记录接收、执行和交付。Curio 可沿用现有任务库与原生进程。无需为每件事再启动一套容器和消息服务 |
| **QwenPaw** | 用对话处理文档、设固定提醒、定时提问或定期检查变化，支持飞书、钉钉等入口 | [助手运行时](https://github.com/agentscope-ai/QwenPaw/blob/56acedc323245ca43dcce227db3c3b50938b3c89/src/qwenpaw/agents/react_agent.py#L349-L388)组合模型、工具和 ReAct 配置。[定时任务](https://github.com/agentscope-ai/QwenPaw/blob/56acedc323245ca43dcce227db3c3b50938b3c89/website/public/docs/intro.en.md#L14-L57)与[周期检查](https://github.com/agentscope-ai/QwenPaw/blob/56acedc323245ca43dcce227db3c3b50938b3c89/website/public/docs/heartbeat.en.md#L19-L35)可以分别描述触发时机、输入与投递位置 | 区分闹钟、定时生成和监测变化。固定提醒可以零模型调用，周期检查则要控制费用、打扰与过期任务 |
| **Hindsight**（记忆组件） | 应用能追问某段时间发生的事，区分用户说过的话与助手自己的经历 | [写入](https://github.com/hindsightai/hindsight/blob/f96517530ee95852d5a47dcee320c6f61d1c493a/hindsight-docs/docs/developer/retain.md#L40-L69)保留语境和说话者，[检索](https://github.com/hindsightai/hindsight/blob/f96517530ee95852d5a47dcee320c6f61d1c493a/skills/hindsight-docs/references/developer/retrieval.md#L8-L19)并用关键词、语义、实体关系和时间。[检索与综合](https://github.com/hindsightai/hindsight/blob/f96517530ee95852d5a47dcee320c6f61d1c493a/skills/hindsight-docs/references/developer/index.md#L105-L115)有不同入口 | 先存来源、说话者和生效时间。先用本地按事项、词和时间查找，用真实漏召回案例决定是否值得增加向量服务 |

## 四个影响体验的设计选择

### 聊天与执行的关系

以「用 OpenCode 查原因，再用 Codex 改，回来告诉我改了什么」为例，有三条路。

| 路线 | 同一个问题怎么处理 | 用户要承担什么 |
| --- | --- | --- |
| 直接切换当前聊天的 Harness | 按 [AC-44](../产品设计/切换Harness自动分支PRD.md)依次创建分支，沿当前对话传递背景 | 适合亲自与每个工具交谈。用户还得管理任务顺序和带给下一位的上下文 |
| 接入一套完整的外部个人助理 | 可由外部运行时代理委派、记忆与任务回报 | 需要决定由哪一边管理连接、记忆、任务恢复和计费。同一任务跨两套状态时需要对账 |
| **建议由 Curio 保存事项，按步骤调用现有 Harness** | Qute 记录问题与约束，只把调查结论、必要文件和验收条件交给修改步骤。进度统一回原消息 | 需要新增事项识别、交付核实和记忆维护。用户沿用 Curio 现有连接，Qute 直接调度可用工具 |

[Hermes 的具名候选组合](https://github.com/NousResearch/hermes-agent/blob/b0f071ddd9998a78116cf9cadaceb3826ee70388/apps/docs/content/en/user-guide/features/delegation.md#L323-L327)给了一个实用做法。用户预先给组合起名如「快」「强」「省」，助手根据任务挑选。只说「模型甲」时，如果两个连接都提供它，Qute 可以按任务和已有偏好自动选连接。

### 能用电脑到什么程度

读写文件和运行命令、在浏览器操作、控制真实桌面，分别需要不同能力。[OpenClaw 浏览器](https://github.com/openclaw/openclaw/blob/552d1c99883f8c3bc7afe7847a13ef6f14152ca8/docs/tools/browser.md#L11-L16)可使用单独的浏览器配置，也能接续用户已登录的 Chrome 会话。[桌面接管](https://github.com/openclaw/openclaw/blob/552d1c99883f8c3bc7afe7847a13ef6f14152ca8/docs/nodes/computer-use.md#L10-L26)允许人在操作时接手输入。Qute 首版在现有文件、命令和 Harness 基础上优先扩展浏览器。桌面控制留待后续，届时需要处理用户与助手争用同一窗口的问题。

### 怎样避免一直记错

[OpenClaw 的记忆结构](https://github.com/openclaw/openclaw/blob/552d1c99883f8c3bc7afe7847a13ef6f14152ca8/docs/concepts/memory-architecture.md#L26-L34)将高频资料和按日事件分开。[OpenClaw 的遗忘机制](https://github.com/openclaw/openclaw/blob/552d1c99883f8c3bc7afe7847a13ef6f14152ca8/docs/concepts/memory-provenance.md#L10-L20)记录已排除的来源，且[效果受来源记录限制](https://github.com/openclaw/openclaw/blob/552d1c99883f8c3bc7afe7847a13ef6f14152ca8/docs/concepts/memory-provenance.md#L56-L70)。Qute 要能回答「这件事从哪来」「改口后旧值还会不会回来」。重要的设计是先保留可更正的原始依据，把任务事实和偏好分开，再决定用什么办法找到它们。

### 从记住偏好到学会办事

[Hermes 的技能机制](https://github.com/NousResearch/hermes-agent/blob/b0f071ddd9998a78116cf9cadaceb3826ee70388/apps/docs/content/en/user-guide/features/skills.md#L7-L14)允许助手创建和改进技能，也支持[从资料学习并按需使用](https://github.com/NousResearch/hermes-agent/blob/b0f071ddd9998a78116cf9cadaceb3826ee70388/apps/docs/content/en/user-guide/features/skills.md#L123-L161)。对 Qute 来说，「我喜欢一页周报」是偏好，「如何从发布记录做出这一页」是方法。后者应当存为可复用步骤，记录适用条件和上次成功的证据。下次工具变了就修订步骤，无需重新教一遍。

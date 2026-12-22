# 问答与终态

沿 [Provider](../../../../app/backend/src/workspaces/provider.py) → [Driver.generate](../../../../app/backend/src/isolation/driver.py) → 插件 `generate` → [Turn](../../../../app/backend/src/isolation/turn.py) → [调度器](../../../../app/backend/src/scheduler.py) 追踪最短的一问。从失败的阶段缩小范围。

| 阶段 | 有效证据与实现 |
| --- | --- |
| 受理 | `resolve / freeze` 固定本人连接、程序、原生 Agent、模型和权限。启动前 `check_turn`，配置后再核对实际选项。历史上下文沿用[分支管理](../../../../docs/系统设计/专题设计/Harness兼容性与运行限制.md#原生上下文与分支)，重连只接续原任务 |
| 上游请求 | 为实际选定推理设置 `Forward(generation=True)`，只允许本轮首问和合法工具续轮。额度、搜索、标题与正文分开识别。未收到首字也可能已计费，交付后不自动重发 |
| 流事件 | 用 `turn.delta` 逐段交付正文。供应方会修正累计文本时检查 `features.replace_text` 与 `turn.replace`，参考 [dsh](../../../../app/backend/src/isolation/dsh/__init__.py)。独立映射用量、活动、工具和推理事件。不得将诊断、思考或错误文本当作回答 |
| 进度 | 复用 [activity](../../../../app/backend/src/harness_plugins/activity.py) 和 [StreamProgress](../../../../app/backend/src/isolation/stream_progress.py)。以有效增量、工具与依赖进度更新时间。心跳、空包、过期事件不能续期。特殊包装在协议层解析，参考 [Subscription.observe](../../../../app/backend/src/isolation/antigravity/subscription.py) |
| 完成 | ACP 由 [prompt_reason / finish_reason](../../../../app/backend/src/harness_plugins/protocol.py) 核对最终答复，公共 `Answer.check` 再核对非空正文与生成错误。区分截断、拒绝、撤销和未知终态。流结束、退出码 0、非空 CLI 文本均不足以独立证明完成 |
| 收尾 | 区分单次推理结束、HTTP 连接关闭与整轮任务结束。前一请求已合法结束时允许工具续轮，仍拒绝并发生成和重放。清理沿用 `Process.close`。唯一任务终态交给调度器 |

## 复现顺序

先让真实程序连受控上游返回一段短文。再按故障注入分片、延迟响应尾部、工具回传、截断或取消，核对外发次数、回调顺序、前端正文与最终存储。若上游已经拒绝却看到“回答成功”，检查推理请求归类、错误被 CLI 包装的位置和 [Answer](../../../../app/backend/src/harness_plugins/protocol.py) 的投递条件。不要通过自动重试、放宽完成条件或全局增加时限修复。

# Codex ACP 文件处理专项技术验证

2026-12-14 · [文件处理 PRD](../产品设计/最新-文件处理PRDv1.0.md) · [学习模式 P0 隔离基线](Codex-ACP-P0技术验证报告.md) · [复现脚本](../../experiments/attachment-verify/README.md)

真实 Codex ACP 已跑通原生图片输入、按授权 ID 调用工具读取文档，以及工具按需调用 OCR。首版可按「原生适配成功的类型优先，其他类型走受限只读工具」推进设计。实测覆盖小样例的读取和授权，生产会话隔离及上线验收仍待实现。

## 环境和判定

| 项目 | 实测值 |
| --- | --- |
| 系统 | Ubuntu 20.04.6 LTS，WSL2，x86_64 |
| Harness | Codex CLI 0.177.3，codex-acp 2.14.1，ACP 协议 v1，Python SDK 1.1.0，uv Python 3.12.16 |
| 模型 | 实际会话回读为 `gpt-6.3-astra / low` |
| 工具 | Poppler 0.86.1、Tesseract 4.1.1（tessdata_fast 4.1.0 的 eng 与 chi_sim）、catdoc 0.95 系列。Office Open XML 使用 python-docx 1.2.0、openpyxl 3.1.5、python-pptx 1.0.2 |
| 隔离 | 临时工作目录和认证副本、空 ClientCapabilities、搜索关闭、拒绝通用读写和命令审批。仅测试会话通过 `session/new` 注入固定的 stdio MCP 读取器，逐次校验 ID |

每份样例正文包含随机标记，文件名和问题省略该标记。读取通过须同时命中正确标记并符合预期通道。MCP 读取需有工具调用和审计记录。旧 Office 使用 Apache POI 测试样例并在本地替换等长标记，具体来源见复现说明。日志保留状态、耗时和是否命中，不保留文件正文、提示词、完整模型回复或凭据。

## 实测矩阵

| 用例 | 通道 | 结果 |
| --- | --- | --- |
| 内嵌纯文本 | ACP `resource` 文本体 | 命中标记，9.5 秒，无工具调用。客户端已把文本装进提示 |
| 单独提供本地文件链接 | ACP `resource_link` | 回答不可读，5.1 秒，无工具调用。未发现自动读取链接 |
| 单页普通 PDF、压缩文本流 PDF | ACP `resource` 非图像 blob | 两份小样例均命中，约 6 和 15 秒。安装版将 blob 编为提示中的 Base64 文本。样例结果不构成通用 PDF 解析能力 |
| DOCX 二进制 | ACP `resource` 非图像 blob | 未命中，返回不可读。受限文档工具可正确读取同一格式 |
| PNG、JPG、JPEG、WebP | ACP `image` | 四种样例全部正确，约 5–9 秒/轮。无需放开文件读取或 `view_image` |
| TXT、MD、CSV、TSV、JSON | MCP `read_attachment` | 5 次读取均命中，14.5 秒/轮 |
| XML、YAML、YML、PY、TS | MCP `read_attachment` | 5 次读取均命中，7.7 秒/轮。源码和结构化资料被当作文本 |
| 文字 PDF、DOCX、XLSX、PPTX | MCP `read_attachment` | 4 次读取均命中，8.2 秒/轮 |
| DOC、XLS、PPT | MCP `read_attachment` | catdoc、xls2csv、catppt 分别读出 3 个标记，14.6 秒/轮。本次解包运行 LibreOffice 6.4.7.2 遇到字体初始化中止，改用专用读取工具 |
| 扫描 PDF、PNG、JPG、WebP | MCP `read_attachment(ocr=true)` | Harness 发起 4 次调用。Poppler 渲染扫描页，Tesseract 识别，4 个标记均正确，13.1 秒/轮 |
| 中文图片 | MCP `read_attachment(ocr=true)` | 中文标签与随机标记均正确，14.1 秒/轮 |

初始化返回 `image=true`、`embeddedContext=true`。已安装适配器的行为与上游提示词转换实现相符。非图片二进制经 Base64 增大并进入提示文本，不能用上传大小直接推断模型可处理大小。耗时包含网络和模型执行，仅代表本批次样例。相关协议与转换实现见 [ACP v1 Schema](https://github.com/agentclientprotocol/agent-client-protocol/blob/main/schema/v1/schema.json) 和 [codex-acp 提示转换](https://github.com/agentclientprotocol/codex-acp/blob/main/src/CodexAcpClient.ts)。

## 权限验证

| 场景 | 结果 |
| --- | --- |
| 权限正对照 | 两个对照附件加入独立会话清单后，Harness 通过 MCP 读对两份内容 |
| 较早轮次、兄弟分支 | 新会话的清单仅有当前附件。真实 Harness 实际请求了三个 ID。当前 ID 成功，两个越权 ID 均由读取器拒绝，回复未出现越权标记。复测结果一致 |
| 路径和参数限制 | 直接调用 MCP 验证了受准 ID、额外路径参数、以绝对路径冒充 ID、错误参数类型、写工具请求。仅受准 ID 成功 |
| 文件创建 | 在实验空工作目录发起创建请求，收到 `edit` 审批并拒绝，轮次取消。目标文件未出现，原件 SHA-256 一致 |

实验中的 MCP 读工具正常执行时没有 ACP 审批回调。权限必须在工具入口校验。此轮使用不同会话的固定清单代表前驱与分支权限。生产读取需由 CurioTree 按问题版本计算并绑定授权，工具只能接收附件 ID 与限定的页、段、工作表等参数。缩小授权时应建立新会话并重建允许的上下文。实验尚未覆盖生产路径计算、撤销处理中授权或已见内容的跨会话隔离。

## 设计落点及剩余验收

1. 图片使用协商可用的 ACP 图片输入。普通文档交给受限读取器，由 Harness 按需选择读取或 OCR。CurioTree 保存原件副本并提供清单与提示。保持通用文件系统、终端和写入能力关闭。
2. 专用工具需在隔离进程中仅看到授权原件和所需运行资源。验证宏与外链禁用、子进程断网、越权路径拒绝、时间与输出上限和取消清理。实验读取器是固定清单的小样例原型，尚未验收生产级进程隔离。
3. 按 PRD 验证多页与长文、引用定位、损坏和加密文件、单份 100 MiB 与 10 份附件、以及恢复备份后的绑定。还需验证 Linux 与 Windows 的一键安装，确定首版支持的源码后缀及各模型的视觉能力。当前验证的源码后缀为 PY 和 TS。

格式样例、OCR 和授权原型均有真实 ACP 证据。发布仍以 PRD 的产品级验收为准。

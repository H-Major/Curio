# WorkBuddy Code CN 桌面接入

- 目标与范围。从 `f95f925d` 开始，接入国内版 Code IDE 的 Windows、macOS、Linux 桌面安装。按用户确认沿用默认自动启用，保留主动停用。普通 WorkBuddy 不注册、不调用。
- 实现。[插件](../../../app/backend/src/harness_plugins/workbuddy_code_cn/spec.py)和[驱动](../../../app/backend/src/isolation/workbuddy_code_cn/__init__.py)使用桌面 SDK 副本、公共 Node 与原生登录。补齐执行身份、组件传输、设置、前端索引、双语说明和[使用边界](../../技术验证/WorkBuddy桌面接入验证.md#code-cn-接入结果)。
- 验证。Windows 5.1.1 经 Curio 受管 ACP 读到 21 个选项，Hy4.1 flash 一问返回 752。前一请求提交后解析失败，没有重放。成功问答后另一桌面产品出现会话过期，成因未定，此后未再调用真实账号。没有改动已安装的 Curio 或更新版本。三端布局、自动启用与首问、停止、切号和失败路径见[合成用例](../../../app/backend/tests/test_workbuddy_code_cn.py)。按新插件筛选契约测试，检查前端本机扫描与介绍页、生成索引、类型和差异。未做正式验收、完整构建或浏览器联调。
- 接续。macOS、Linux 真实桌面、跨产品并发登录、附件和实际续期仍待验证。当前不含独立安装包、命令执行、搜索、委托及开发项目。
- 技能复盘。补充[纯本机声明](../../../.agents/skills/curio-harness-adapter/references/architecture.md)、[程序树](../../../.agents/skills/curio-harness-adapter/references/installation.md#桌面端内置-sdk)、[账号归属](../../../.agents/skills/curio-harness-adapter/references/authentication.md#桌面产品的受管登录)、[排障](../../../.agents/skills/curio-harness-adapter/references/lessons.md#workbuddy-系列)和[选测](../../../.agents/skills/curio-harness-adapter/references/testing.md)，修正只读对照工具对本机来源的显示。

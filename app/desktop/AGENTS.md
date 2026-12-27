# 桌面客户端开发

先读[仓库规范](../../AGENTS.md)、[操作说明](README.md)与 [AC-49 的实施和验收](../../docs/系统设计/专题设计/PyWebView桌面客户端.md)。不要把桌面默认开放范围与 AC-47 的执行资格绑定。

- [启动器](../backend/src/desktop_launcher.py)只分派本机打开请求。桌面包不得导入后端、持库、监听网页端口或接收模型凭据。仅允许唤起既有窗口。保持 [Vue 工作区](../frontend/src/Workspace.vue)的状态与授权逻辑共用。
- [入口](start.py)通过私有标准流接收启动信息，依赖以本目录 `uv.lock` 为准。Windows 原生适配和 Mac 的 WebKit 配置在 [src/curio_desktop](src/curio_desktop/) 内。它们依赖 PyWebView 6.2.1 的建窗顺序，升级时核对实际引擎、加载事件、导航、数据目录与关闭回调，再按平台执行 DW 专项。
- [配置脚本](install.py)由平台 setup 调用，禁止安装到系统 Python 或覆盖其他应用入口。Mac 的 [Curio.spec](Curio.spec) 在用户安装目录本地打包，变更后重跑配置。更新锁文件时同步[许可索引](../../THIRD_PARTY_NOTICES.md#桌面客户端及打包工具)。
- 纯逻辑能推断时免测，有疑问时优先运行[桌面用例](../backend/tests/test_desktop_client.py)。涉及启动、会话和权限时按[选测规则](../../CONTRIBUTING.md#验证与检查)扩展。系统证书、麦克风与窗口行为必须按本机实测范围记录，勿将模拟上游计为真实服务。

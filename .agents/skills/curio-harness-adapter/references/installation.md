# 程序与自动探测

所有平台共用 `CURIO_REQUIRE_HARNESS_ACCEPTANCE`，默认 `off`。发现可用的已注册程序后直接允许启用，缺少验收记录或历史验收失败均不阻止接入。设为 `on` 并重启可恢复原验收流程。 排查时区分 `direct` 与已签发组合。默认模式只读取程序版本和检查必需组件，不因旧验收错误建议重跑 HQ。

个人工作台只有一个 Harness 启用偏好。检查 [Automatic.enable_default](../../../../app/backend/src/account_programs/automatic.py) 和[统一启停](../../../../app/backend/src/identity/policy.py)。已选择且可用的程序和新通过验收的程序都要补齐初始状态，不能把既有选择误判为已经开启。Windows 多款同时报验收环境不可用时先看运行器的 cleanup_failed 和只读候选副本，检查清理时仍须核对目录归属。

部署目标只包括 Linux / WSL2 x86_64、原生 Windows x64、macOS ARM64。Windows 依据实际架构和能力检查，不按产品类型或系统版本决定。对照[平台清单](../../../../app/backend/src/isolation/platforms/catalog.py)与[Node 工具链](../../../../app/backend/src/node_runtime.py)。历史签名清单可包含其他架构，不代表其已开放。

先分清用户选用的本机程序、Curio 托管的推荐包、管理员的版本验收任务。按[程序管理约定](../../../../app/backend/src/account_programs/README.md)追踪当前来源和具体组件。

## 用户选用程序

若终端 PATH 尚未更新，使用 [Program.installations](../../../../app/backend/src/harness_plugins/contracts.py) 返回安装器的固定本地入口。参考 [Windows agy](../../../../app/backend/src/antigravity_cli/programs.py) 和[候选排序检查](../../../../app/backend/tests/test_isolation_windows.py)。候选依次按文件、摘要和执行组合验证，不因位置固定而预先授权。

Windows 用户级 npm 程序复用 [windows_npm_dirs](../../../../app/backend/src/codex_programs/paths.py)。已有命令查找逻辑覆盖当前 PATH 时只补用户安装目录。需要将 npm 启动文件解析为原生入口时参考 [OpenCode](../../../../app/backend/src/harness_plugins/opencode/spec.py) 和[合成目录样本](../../../../app/backend/tests/test_native_program_sources.py)。缺失或无效的 npm 入口应继续回退到桌面来源。

### 桌面端内置 CLI

macOS 内嵌 `CodexCLI.app` 的 Code Mode 主机位于应用包外。按 [helper_files](../../../../app/backend/src/account_programs/codex_bundle.py) 同时检查 `bin/codex-code-mode-host`、`codex-package.json` 和签名包。新导入和旧副本补齐分别验收，参见[桌面回归](../../../../docs/docs-for-agents/开发日志/2026-12-29-19-macOS桌面回归.md)。

在 [Program.desktop](../../../../app/backend/src/harness_plugins/contracts.py) 提供安装位置、入口识别和来源校验，回调延迟加载驱动。在文件工作线程调用 [inventory.locations](../../../../app/backend/src/account_programs/inventory.py) 与 `resolve`。手动候选和后台发现都应保留真实入口，自动接入按需逐个尝试。目录能解析后还要核对程序副本、离线协议、联合资格、升级重验与解除关联。分别核对手动候选和 `account_programs` 的自动发现入口。

- 若安装器允许移动同一安装包，可声明 `Desktop.relocated`，只返回同一来源的等价入口。[locate_primary](../../../../app/backend/src/account_programs/inventory.py) 负责自动选择范围、签名和摘要复核。运行时使用 `Pin.location`，保留原指纹。见[Windows 切换后程序消失](lessons.md#ac-50-个人工作台)。
- [三款入口与组合](../../../../docs/系统设计/专题设计/Harness自动接入与依赖托管.md#桌面端程序来源)覆盖 Store 跨盘安装、OpenCode 根目录和旧 resources、dsh ASAR 与 Electron。Windows 只使用同系统文件，检查发布开关与受管进程能力。签名核验通过也不能借用另一种布局的执行资格。
- 新增成组文件时同步 [执行身份](../../../../app/backend/src/account_programs/execution.py)、[验收传输](../../../../app/backend/src/account_programs/local_copy.py)、隔离启动和验收夹具。用[桌面程序用例](../../../../app/backend/tests/test_desktop_programs.py)核对归档边界、文件替换、遗漏和多余依赖。修改支持布局后按[实测记录](../../../../docs/docs-for-agents/开发日志/2026-12-27-01-桌面端程序复用.md)区分发现、握手、建会和受控问答。

### 桌面端内置 SDK

先列出厂商支持的独立入口、连接打开窗口的命令和内置库。用临时空目录分开验证版本、加载、握手、建会、选项回执。遇到归档外的模块缺失，先对照原包内的解析路径和同版运行时。不要临时全局安装依赖来证明用户可以免安装。按[桌面端程序来源](../../../../docs/系统设计/专题设计/Harness自动接入与依赖托管.md#桌面端程序来源)核对受管副本、子进程及退出后的独立性。

候选库在子进程内使用，按产品和账号分开，受控桥接留在代理内部。对比[两款实际布局](../../../../docs/技术验证/WorkBuddy桌面接入验证.md#程序入口)。离线探测与[本机授权验证](authentication.md#桌面产品的受管登录)分别运行，前者不碰宿主账号。

[Code CN 程序树](../../../../app/backend/src/harness_plugins/workbuddy_code_cn/desktop.py) 实现 `Desktop.project`。按同一规则处理候选、复制、启动前复核、独立验收传输和恢复。桥接脚本也计入摘要，入口由 `Program.script_entry` 选择。Windows 多文件扫描在 [pin_tree](../../../../app/backend/src/windows_files.py) 的一次调用内固定共同父目录，仍逐个校验文件。只从部署机本系统选择，不将 WSL 当成 Windows。

### 运行时与程序检查

- Windows 用 [平台清单](../../../../app/backend/src/isolation/platforms/catalog.py)查 `windows-x64` 的受审 `node.exe`，用 [host_files](../../../../app/backend/src/account_programs/host_files.py) 校验固定句柄。按文件名推断的执行位和旧 `ctime` 可能与句柄不同。不要跳过卷、文件 ID 与内容摘要校验。
- [dsh wheel 文件名](../../../../app/backend/src/harness_versions/metadata.py)从目标包名生成。Windows x64 的平台为 `windows-x64`，PyPI 标签为 `win_amd64`，原生入口与助手使用 `win-x64`。不要套用 npm 命名，核对整包、入口和助手摘要后再分开检查握手与建会。

[AC-46](../../../../docs/系统设计/专题设计/Harness自动接入与依赖托管.md) 的[自动接入入口](../../../../app/backend/src/account_programs/automatic.py)在管理员个人库就绪、发现程序文件变化或触发重新扫描时检查。先查 `harness_auto.stopped`、当前占用、入口和实际解析目标，再查 `/versions` 的 `automatic` 与 `readiness`。手动关闭、解除关联或撤销后不能靠重启绕过。新增插件在 `Program.components` 里按依赖顺序声明，区分主程序、`internal` 和共享运行时。现有下载布局支持单个配套适配器。

宿主文件导入与权限校验查[文件操作](../../../../app/backend/src/account_programs/host_files.py)。若安装成功却缺少运行时，按[平台清单](../../../../app/backend/src/isolation/platforms/catalog.py)依次核对实际机器、目标包、`NODE` 的执行文件摘要及文件名。新增可下载的归档不自动授予受管执行权限。仓库版本区间仅按 `repository_hosts` 显式共享。

Node 在启动器构建前经[三端公共入口](../../../../app/backend/src/node_runtime.py)复核。问答和验收使用[受审副本](../../../../app/backend/src/account_programs/dependency.py)，保留旧 Codex 目录的迁移。安装包优先通过 [verified_bundled_node](../../../../app/backend/src/node_runtime.py) 核对包内文件，离线生成实例副本。缺失或损坏时使用平台可写缓存修复。应用版本由 [app_version](../../../../app/backend/src/app_paths.py) 按运行布局读取，安装包及无 Git 的目录会跳过验收清单的仓库写回。见[打包态定向验收](../../../../docs/系统设计/专题设计/三端打包发布方案.md#35-m1-验收记录)。不要用相邻 npm 或系统 Node 的版本号代替文件核对。排查缺 ACP 时分别查签名安装清单和完整执行组合，只有前者能授权自动下载。见[本机接入用例](../../../../app/backend/tests/test_automatic.py)。

- 原生执行需要同目录可执行文件时，参考 [Codex 声明](../../../../app/backend/src/harness_plugins/codex/spec.py)的 `Program.development_helper` 和 [原生启动复核](../../../../app/backend/src/account_programs/inventory.py)的 `prepare_development_helper`。初始化自动接入和手选走 [selection.capture](../../../../app/backend/src/account_programs/selection.py) 的 `with_helper=True`。核对刚导入的私有目录，再比较开发项目或[普通聊天](../../../../app/backend/src/isolation/driver.py)原生分支（`turn.personal`）启动前后的文件身份和修改时间。只看启动后的目录会漏掉首问才复制的问题。区分完整托管包、主机导入副本和旧记录。只对已核实的主程序与助手摘要组合补齐旧副本，保持受管挂载不变。见[验收边界](../../../../docs/系统设计/专题设计/管理员开发项目.md#codex-code-mode)。
- [发现与捕获](../../../../app/backend/src/account_programs/inventory.py)的 `discover / resolve / capture` 核对入口、依赖、文件身份和受控副本。程序是否就绪与连接授权分别核对。体验仅使用管理员已开放的连接与模型。
- [断网探测](../../../../app/backend/src/isolation/probe.py)的 `probe_program` 先在私有环境读取版本，交给 [observed](../../../../app/backend/src/harness_plugins/versions.py) 保留预发布与构建信息。仅当版本不足以判断关键协议时注册 `Program.probe(program, version)`。ACP 可复用 `initialize_acp`，参考 [agy](../../../../app/backend/src/isolation/antigravity/__init__.py) 对身份和授权方式的确认。若版本查询方式也不同，先处理公共探测的前置假设。
- 探测不使用用户凭据、不外发问题、不创建验收任务。安装或确认后由程序管理自动检测，执行前复核当前指纹、依赖和执行资格。版本字符串、更多命令、可选字段缺失各自不足以判断兼容。
- 遇到“缺少验收环境”，先查入口。[独立管理员验收](../../../../app/frontend/src/components/settings/AcceptanceSettings.vue)和超出已知依据的本机自动接入会用运行器与签发服务。普通路径查[程序面板](../../../../app/frontend/src/components/settings/ProgramPanel.vue)、`/versions` 的 `readiness`、[执行资格](../../../../app/backend/src/account_programs/qualification.py)及 [Driver.supports](../../../../app/backend/src/isolation/driver.py)。修复错误依赖，同时保留明确停用、兼容要求变化、指纹异常和隔离失败的拦截。

## 托管安装与发布

| 变动 | 需要确认 |
| --- | --- |
| 单文件或配套组件 | `Program.entry`、`binary_name`、依赖顺序与 `bundled`。Codex 分别核对 CLI、ACP 和 Node，不能从一个组件推出整套资格 |
| 同一产品多种安装来源 | 按实际布局构造启动计划。dsh 本机依赖 Node 与 npm 树，[托管 wheel](../../../../app/backend/src/harness_versions/wheel.py)另核对发行包、入口与 CLI 版本 |
| 新发行源或格式 | 核对[维护分派](../../../../scripts/harness/registry.py)、[元数据](../../../../app/backend/src/harness_versions/metadata.py)、[暂存与布局](../../../../app/backend/src/harness_versions/staging.py)、[审核与发布](../../../../scripts/harness/README.md)。无有效推荐包时保留适用的本机选用路径，不伪造签名、支持平台或包来源 |
| 切换或回退 | 先在暂存区验证，提交时重查选择、权限和资格。失败保留原选择。回退重新核对旧组件，不能删除用户自行安装的文件 |

按[程序契约样本](../../../../app/backend/tests/harness_contract/test_programs.py)区分“能探测”“可执行”“可托管安装”。新插件还要核对[版本验收与排障](version-acceptance.md)中的实包用例。添加插件不隐含发布、签名或授权操作。

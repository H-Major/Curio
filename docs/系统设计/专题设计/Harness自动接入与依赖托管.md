# Harness 自动接入与依赖托管实施设计

> 所有平台共用 `CURIO_REQUIRE_HARNESS_ACCEPTANCE`，默认 `off`。发现可用的已注册程序后直接允许启用，缺少验收记录或历史验收失败均不阻止接入。设为 `on` 并重启可恢复原验收流程。 下文涉及 HQ 自动验收、报告签发和回写的步骤仅在 `on` 时适用，显式版本撤销和手动停用始终有效。

AC-46 · V1.0 · 2026-12-26　[需求与 HA-01～14](../../产品设计/Harness自动接入与依赖托管PRD.md) · [答卷](../../docs-for-agents/开发日志/2026-12-26-11-Harness自动接入与依赖托管.md#答卷决策记录) · [决策记录](../../docs-for-agents/开发计划.md#harness-自动接入与依赖托管)

## 现状与改动范围

| 原有入口与限制 | 实施方式 |
| --- | --- |
| [生产启动](../../../app/backend/src/main.py)先构建前端，[开发启动](../../../app/backend/src/development_supervisor.py)先启动 Vite。[配置预检](../../../app/backend/src/prepare_harnesses.py)只校验清单 | 在构建和启动 Vite 前复用配置阶段的 Node 检查与修复。预检继续离线，ACP 按需获取 |
| [后端启动](../../../app/backend/src/api.py)恢复已选程序。[Programs.follow_native](../../../app/backend/src/account_programs/service.py)只跟随已确认路径上能匹配发布清单的较新主程序 | 统一处理启动发现、同源升级与运行中变更。分开处理主程序、内部组件和公共运行时 |
| [安装规划](../../../app/backend/src/harness_versions/plans.py)可只补 ACP。[依赖准备](../../../app/backend/src/account_programs/dependency.py)目前以单款程序为目录，[运行时选择](../../../app/backend/src/account_programs/selection.py)还会用相邻 Node 或 PATH | 在候选状态组装完整组合，验证后一次切换。多款插件共享受审 Node |
| [维护](../../../app/backend/src/account_programs/maintenance.py)、[验收](../../../app/backend/src/account_programs/acceptance.py)及[实例发布](../../../app/backend/src/account_programs/publication.py)依赖登录会话 | 增加只有服务内部可创建的自动任务，复用隔离运行器、验收证据、实例签发和撤权检查。保留手动操作的会话校验 |
| [原生复用](../../../app/backend/src/personal_connections/native.py)按管理员和主机保存授权状态。[启动刷新](../../../app/backend/src/personal_connections/refresh.py)跳过未启用程序 | 按程序和来源记录自动接入范围及主动关闭决定。激活后补排受影响的目录，管理员离线也能完成 |
| [首次选择页](../../../app/frontend/src/components/views/FirstUsePage.vue) | 逐项汇报程序和连接检测。管理员可提前选择就绪项，未安装卡片支持独立发起后台安装 |

## 启动顺序与触发点

[Automatic.start](../../../app/backend/src/account_programs/automatic.py) 接入服务就绪与延迟认领两条路径。每款至多一个在途发现任务，同时处理两款。已确认失败按组合、用例和清单修订复用结果，手动重验可生成新证据。网络及文件瞬时变化在同一轮最多追加两次检查。沙箱启用、依赖安装完成、原生刷新与执行前发现变更能再次触发。

1. **配置环境**　[Linux](../../../scripts/linux/setup.sh)、[macOS](../../../scripts/macos/setup.sh)、[Windows](../../../scripts/windows/setup.ps1) 和镜像入口读取同一份随代码维护的运行时资料。按系统、架构指定版本、固定下载源、归档及可执行文件摘要。配置只准备公共工具。ACP 留到发现主程序后按需获取。离线预检不读取实例或个人目录，不执行候选。
2. **启动器**　在需要构建或启动开发服务器时，先用不依赖 Node 的入口确认运行时。优先有效本地文件和缓存，缺失或损坏才下载。临时目录校验后切换，保留可用旧版本直到成功。已有可直接交付的打包资源时，Harness 的修复不妨碍页面服务。保持[公网资源交付规则](三种运行模式.md)，不得向公网逐个发送开发模块。停止命令和复用已运行实例不触发准备。安装包模式优先验证只读内置 Node，命中后可离线生成实例副本，缺失或摘要不符时将修复结果写入平台可写缓存。见[包内运行时及验收](三端打包发布方案.md#34-m1-验收矩阵pk-01--pk-10)。
3. **后端**　恢复系统库、已选程序与签发进度，初始化驱动和个人库。服务就绪后，在现有目录队列旁启动有并发上限的发现任务。已可用程序的目录立即刷新。新启用的程序完成切换后再补排，避免首轮跳过后只能靠用户刷新。开发重载与生产共用实例，按实例和程序合并工作。Mock 与测试提供者不扫描宿主。
4. **首次认领**　未认领时不扫描本机账号或执行候选。由[个人库就绪](../../../app/backend/src/workspaces/service.py)事件接续，覆盖创建成功、延迟完成和重启恢复。仅对有效的唯一正式管理员建立本机绑定，激活前复查主机和所属系统账号。
5. **运行中**　复用启动、原生来源刷新、程序执行前复核和维护完成事件。文件或安装入口变化时只检查相关程序。新安装可在下次发现时接入。无需常驻扫描、前端轮询或打开设置。进入关闭流程时停止接收新任务，等待临时文件与子进程清理。

**本机项目检测**　启动扫描和手动检测并行预读[项目索引](../../../app/backend/src/harness_plugins/project_index.py)，只在内存中保留 30 秒，首次读取后释放。打开「导入项目」时没有预读结果就按需读取。[目录和绑定](管理员开发项目.md#目录和绑定)由当前库独立核对，项目发现不参与程序或模型可用性判断。

插件通过 `HarnessSpec.local_projects` 返回路径和可选名称。Codex 读取项目根、桌面工作区、配置和未归档线程工作目录。OpenCode 读取项目表和全局项目的会话目录。Antigravity 读取桌面和 CLI 摘要库的本地工作区 URI。DeepSeek Harness 读取工作区表。只查询本机元数据，单个来源缺失或格式不兼容时继续处理其他来源。

## 插件与依赖

扩展 [Program 与 Component 声明](../../../app/backend/src/harness_plugins/contracts.py)，按实际安装布局声明主入口、内部协议组件、公共运行时、可选助手，以及各自的依赖、定位、审核来源、探测和组合规则。注册时检查依赖缺失、重复及环路。使用[统一 ACP 入口](ACP协议代理.md)调用插件，调度器和页面不维护品牌分支。

| 布局 | 自动准备 | 运行与验收 |
| --- | --- | --- |
| Codex | 主程序沿用已选来源或发现的 CLI。优先 Curio 托管的兼容 ACP，缺失时只补适配包。保留仍有效的历史手选组合 | 核对 CLI、ACP、Node 的文件摘要。托管 CLI 和 ACP 使用清单版本，握手不比对自报版本。初始化自动接入或手动选用本机 CLI 时一并导入同目录可用的 [Code Mode 助手](管理员开发项目.md#codex-code-mode)。原生问答复核并复用，受管问答不加载 |
| DeepSeek Harness | npm 安装使用审核过的程序树和公共 Node。托管 wheel 复用发行包与内置助手。Windows 桌面端使用自带运行时 | 三种布局分别验收。不得把 npm 版的 Node 要求套到 wheel，裸文件不能取得托管包资格 |
| OpenCode、Antigravity | 按插件识别独立入口和必要协议 | 保留各自的程序探测与服务身份检查，不引入 Codex 配套依赖 |

[Program.installations](../../../app/backend/src/harness_plugins/contracts.py) 可声明同系统安装器的标准位置。终端候选优先，随后检查安装器，再按原规则检查桌面来源。Windows 独立 [agy](../../../app/backend/src/antigravity_cli/programs.py) 使用 `%LOCALAPPDATA%\agy\bin\agy.exe`，安装后即使服务的 PATH 尚未刷新也可发现。候选仍须通过文件与运行资格检查。

[Antigravity 桌面端检测](../../../app/backend/src/antigravity_cli/desktop.py)仅为程序设置提供提示。Windows 读取常用路径和卸载注册信息，macOS 检查应用目录与 Spotlight 中的包标识及主程序，Linux 检查常用目录、PATH、AppImage、dpkg 文件记录与 XDG 启动项指向的文件。WSL2 限当前发行版。未登记的任意解压位置可能漏检。检测不启动图形程序，不读取登录信息。

Windows 的 [npm 用户目录](../../../app/backend/src/codex_programs/paths.py)供 Codex、OpenCode 和 DeepSeek Harness 共用。PATH 未刷新时仍检查 `%APPDATA%\npm`。OpenCode 从已知的 `opencode-ai` 启动文件定位原生程序，DeepSeek Harness 从 `@deepseek-ai/dsh` 的入口定位完整程序树。两者均沿用原有布局、内容和依赖复核，不运行 shell 包装器。找不到合格副本时继续检查桌面来源。见[本机来源验证](../../docs-for-agents/开发日志/2026-12-27-31-本机程序与订阅复用.md)。

Linux（含 WSL）和 macOS 的 DeepSeek Harness 发现还检查当前进程的 `NVM_DIR` 和服务账号默认的 `~/.nvm`。NVM 来源排在终端候选之后、桌面来源之前，直接定位各 Node 版本下 `lib/node_modules/@deepseek-ai/dsh/lib/bin.js`，沿用同系统路径、npm 内容校验和 Curio 托管 Node。

### 桌面端程序来源

[Program.desktop](../../../app/backend/src/harness_plugins/contracts.py) 声明安装位置、内置入口识别和平台签名检查。账号版的[手动检测](../../../app/backend/src/account_programs/inventory.py)和[自动接入](../../../app/backend/src/account_programs/automatic.py)共用来源，按实际入口与内容去重。终端链接若指向桌面包，排在独立 CLI 之后。自动接入逐个试用，前一项通过即停止，不预先读取大型桌面包。每个来源都要通过同系统路径检查、私有副本复核、离线探测与执行资格检查。桌面签名不能代替组合验收。

| 程序 | 位置和执行方式 |
| --- | --- |
| Codex | [系统安装目录与当前用户的 Store 包](../../../app/backend/src/codex_programs/discovery.py)。跨盘时只将登记的 Codex 包目录联接解析到固定磁盘同名 WindowsApps 包，固定包内句柄并核对最终文件路径。复用内置 codex，保留有效的手选 ACP，否则走托管配套流程。开发助手独立检查 |
| OpenCode | [安装目录解析](../../../app/backend/src/opencode/desktop.py)兼容安装根和 resources 下的 opencode-cli，macOS 查应用包。检查实际可执行文件、标识与适用签名。跳过安装器、未解包 AppImage 和无内置程序的 GUI |
| DeepSeek Harness | 从[安装包](../../../app/backend/src/dsh_cli/programs.py)核对主程序、启动器及 [ASAR 运行时清单](../../../app/backend/src/account_programs/dsh_desktop.py)。使用普通 dsh CLI，禁止运行外部包装脚本或接入用户的桌面服务。Unix 按清单逐项校验允许的内容与外置依赖，转换成受管 npm 树。Windows 以 [Electron 固定文件集](../../../app/backend/src/account_programs/dsh_electron.py)和归档整体计算摘要，使用固定参数和 ELECTRON_RUN_AS_NODE，由 [Windows Job 启动器](../../../app/backend/src/isolation/platforms/windows/launch.py)显式转交标准流并调用归档中的 CLI。验收进程从独立副本重建 electron 组合，不沿用 npm 或 wheel 的结果 |

macOS 的 Codex 和 ChatGPT 桌面包按顺序查找 `Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex` 与旧版 `Contents/Resources/codex`。内嵌 CLI 的受限权限依赖签名包结构。[固定文件集](../../../app/backend/src/account_programs/codex_bundle.py)只包含该 CLI、Info.plist、签名资源、描述文件和公证票据。导入时对原件与副本核验 Apple 信任链及 OpenAI 发布者。按角色汇总每个文件摘要，变更任一项都会影响程序指纹。拒绝链接、缺项和额外成员。独立验收按同一清单传输，在接收端重建摘要并验签。独立可执行文件沿用单文件流程。

已有选择仍有效时不因出现新来源而切换。自动选用的主程序原件确已消失才允许重新发现。临时读失败、权限变化或已停用不能触发换源。个人凭据不进入程序副本。已固定的付费来源和会话不改投。

Windows 运行中移动 Codex 商店包时，切换 Harness 触发的额度读取也会复核程序。原路径消失或变成目录联接时，[自动来源定位](../../../app/backend/src/account_programs/inventory.py)调用插件的 [Desktop.relocated](../../../app/backend/src/harness_plugins/codex/releases.py)，只跟随当前用户登记的同一完整包名和原相对入口。重新核对路径、发布者签名、CLI 与开发助手摘要，照常校验实例副本、ACP、Node 和执行资格。全部通过后沿用原指纹和模型目录，设置显示当前路径。新位置只在进程内记忆，重启后重新核实。手选路径不跟随，换版或内容变化仍走原有失效与重新接入流程。见[迁移复验](../../docs-for-agents/开发日志/2026-12-28-43-Windows切换Codex.md)。

Windows 的桌面来源分别检查 Authenticode 状态和发布者。[签名检查](../../../app/backend/src/codex_programs/probe.py)单次最多等待 30 秒，其他程序探测默认仍为 6 秒。验签超时、签名无效或发布者不符均不能导入。耗时和复验范围见[Windows 桌面程序验签](../../docs-for-agents/开发日志/2026-12-27-24-Windows桌面程序验签.md)。

平台放行独立于发现。Windows 依赖 [AC-47](Windows原生适配.md) 的受管进程、私有 Node 会话路径及标准流支持，macOS ARM64 已启用原生进程层和本地开发项目。证据与缺口见[桌面端程序复用](../../docs-for-agents/开发日志/2026-12-27-01-桌面端程序复用.md)。

### 共享 Node

[平台清单](../../../app/backend/src/isolation/platforms/catalog.py)的 `NODE` 只收录已审核的执行文件。[Windows x64](Windows原生适配.md#本次实现)的 `node.exe` 独立核对，不能用 Linux 摘要或凭安装成功启用问答。配置环境能准备工具链的主机范围更广，见[运行时与平台放行](跨平台执行解耦.md#实施顺序)。

- 项目工具目录沿用 `.local/` 下的各平台位置，前端使用该环境的 Node 和配套包管理器。只改变 Curio 子进程环境，不改系统 PATH、全局 npm 或其他项目。系统中已有相同受审文件可作为复制来源。
- 实例在 `programs/runtimes/node/<平台>/<摘要>/` 保存只读执行副本。同一摘要只准备一次，按摘要互斥，校验文件归属、权限和内容。前端、受管问答、管理员开发项目及独立验收使用同一版本依据。给运行器传受核对的执行文件，候选进程只接收必要挂载，不挂载整份工具目录。
- 将[组件验收](../../../app/backend/src/account_programs/acceptance_parts.py)、[Codex 组装](../../../app/backend/src/harness_plugins/codex/releases.py)、[运行器启动](../../../app/backend/src/isolation/platforms/linux/supervisor.py)和 npm 版 dsh 的 Node 查找统一到上述来源。避免 PATH 中另一个 Node 造成验收与实际运行不一致。
- 兼容旧的按程序保存的 Node 副本。摘要一致可复核后迁入共享目录，变更摘要时重新检查所有相关组合。保留仍被当前、上个可回退版本、在途任务和验收引用的副本。清理前必须能证明文件归 Curio 所有。

### ACP 选择与获取

1. 先对 CLI 做[不带适配器的隔离探测](../../../app/backend/src/isolation/codex/probe.py)，确定版本及文件身份。没有 CLI 时不因补 ACP 连带下载 CLI。保存原安装入口与本次解析出的文件身份，支持安装器将稳定入口指向新版目录。升级仅跟随可核实的同一安装来源。首次多份候选按 Q3 A 优先服务进程 PATH，手动路径优先。
2. 依次考虑当前托管版本、其他本地已核实副本、已有整组证据且可下载安装的版本、仍需联合验收的审核包。按摘要去重。优先保持可用组合，无需每次启动追最新版。
3. **分别判定下载和执行**　仓库当前的[安装清单](../../../app/backend/src/harness_versions/catalog.json)提供 ACP 2.14.1，[验收清单](../../../app/backend/src/harness_versions/accepted.json)另有 CLI 0.179.0 搭配 ACP 2.17.0 的记录。后者不能授权下载 2.17.0。现版从有效签名组合单独取出已审核的 ACP，独立签发组件安装清单属于后续发布工作。当前流程保留修订、有效期、平台、应用版本、撤销、归档和入口摘要校验。不能按版本号从 npm 临时拼装候选。
4. 复用[下载和暂存](../../../app/backend/src/harness_versions/staging.py)，只取缺少的组件，遵守用户下载线路。校验归档与入口，保留许可文件，不执行安装脚本、`npx` 或全局安装。组件放入实例私有发行目录。通过 `CODEX_PATH` 固定所选 CLI，校验实际交互的版本和身份。比如本机 CLI 为 0.179.0 时，可以只取清单中与 0.178.0 一起发布的 ACP 2.14.1，按实测的 0.179.0 组合复核，不下载或切换到 0.178.0。
5. 明确配对不兼容或确认包已下架才换下一个合格候选。每个候选本轮最多尝试一次。临时网络故障保留合格文件和续传进度。完整性、权限、隔离或撤销检查失败立即停止对应路径。

## 兼容性与切换

程序可用性、个人连接状态、模型可发送性分开计算。已选程序有效时继续使用。短暂占用、目录失败和无订阅不会触发换版。用户的停用、解除关联或禁止执行优先于自动发现。

| 检查结果 | 动作 |
| --- | --- |
| 命中有效精确资格，或可信来源符合[适用的兼容区间](../../../app/backend/src/account_programs/compatibility.py) | 复核文件、依赖与隔离协议后选用。单组件只在相同平台、布局、依赖和兼容要求下判区间。Codex 不用各组件区间的任意组合替代联合证据 |
| 超出范围、同版文件不同、依赖变化或现有依据不足 | 确认来源与结构合法后，对当前实际文件的受控副本执行 [HQ-01～06](../../技术验证/Harness验收与发布验证方案.md#候选版本自动验收)。不查询最新版替代候选，不调用付费辅助模型，不借生产凭据 |
| 用户已停用、程序已撤销、待明确恢复、来源不可信或隔离不可用 | 不签发、不切换。明确停用不靠重验解除。临时缺环境与真实不兼容分别记录 |
| 通过完整验收 | 校验任务编号、随机数、完整用例、清理回执、签名和实际组合。只批准该实例的精确组合。手动验收仍按原发布流程执行 |

### 后台权限与任务合并

[LocalAcceptance](../../../app/backend/src/account_programs/maintenance.py) 仅由[本机验收](../../../app/backend/src/account_programs/automatic_evidence.py)构造。任务绑定管理员库代次、程序策略修订、文件和 `execution_id`。程序准备、验收、签发、切换分别复核。先签发本实例精确资格，随后在目标空闲时提交选用。签发后意外退出可在重启时按同一组合重新匹配，签发不覆盖手动停用，也不授予登录权限。

- 由服务按注册插件和当前策略创建受限任务，限定实例、程序、操作、来源、策略版本和候选摘要。只允许发现、准备受审依赖、隔离验收、本实例启用和记录本地版本清单。没有浏览器可传入的自动授权标志，不伪造管理员会话，不扩大普通账号、脚本助手、系统提权和开发项目权限。
- 手动路由继续核验操作者及会话。将发现、暂存、验收和切换的公共操作从 HTTP 请求中拆出，分别使用手动授权和后台任务检查。旧 `hq_jobs` 记录依赖设备会话，持久化时明确区分任务来源。自动启用成功后，[record_local](../../../app/backend/src/account_programs/version_sync.py)复核签名、组合、停用与撤销状态，将精确组合写入[本地版本清单](Harness验收与发布.md#仓库版本清单)。自动验收报告不进入远端同步或重启补发队列，也不自动送审。
- 用实例、程序、完整组合标识、兼容要求和验收用例版本合并同目标任务。一次验收可供相同候选复用，切换时独立核对授权。已通过的有效证据直接复用。确定性失败等文件、依赖、清单、环境或验收规则变化再试，也可主动重验。临时失败由条件恢复或有上限的后台重试接续，不能反复下载或循环重验。

### 提交与恢复

1. 在写锁外对临时候选完成所有耗时操作。准备期间允许仍有效的旧组合服务。原文件已变化时停止使用无法复核的旧组合，保留连接与历史，不能仅凭旧副本存在继续授权。
2. 等当前程序的登录、排队、运行及维护占用释放，再短时独占切换。重查原选择、全部文件、主机、管理员归属、开关修订、验收资格和撤销记录。检测中用户关掉或改选时废弃旧结果。不得用手选入口的 `native_fingerprint` 冒充自动验收依据。
3. 沿用[实例签发与恢复](Harness验收与发布.md#实例提交与崩溃恢复)和[单一启用状态](../../../app/backend/src/identity/policy.py)的回退机制，提交程序选择、依赖引用、资格及开关。个人文件和系统库之间记录可恢复进度，按修订补齐或回退本次写入。重启先核对未完成操作，确认程序、依赖和授权属于同一组合后才允许交付。
4. 提交后使受影响的进程授权和目录证据失效，释放维护占用，再为已启用的程序补排管理员连接目录。禁止在切换时删除连接清单或重放已送出的请求。推荐版安装也复用这一流程，成功前不覆盖当前组合。

## 连接、模型与首问

- 复用[原生来源发现](../../../app/backend/src/personal_connections/native_sources.py)与[个人目录](../../../app/backend/src/personal_connections/catalog.py)。新实例绑定服务主机、系统账号与正式管理员。只读受支持的用户级配置和明确允许的环境变量，不执行项目配置。原生凭据按需读取，不写入个人凭据库、备份或浏览器响应。凭据助手仍需原有授权。Q1 B 同机已有工具同样接入。Q2 B 原生 HTTP 服务按已配置目标直接查询，允许明文传输密钥，继续限制重定向、目的地和账号。
- Codex 支持多条个人连接。原生来源以独立引用参与运行，不能用单条导入反复覆盖原连接。检查[来源提取](../../../app/backend/src/personal_connections/local_sources.py)中 Key 与订阅互斥的分支，分别核实有效身份、服务和计费，避免混用授权或误激活残留令牌。无法独立核实的来源单独跳过。
- 连接标识绑定本人、程序、来源、身份、协议和目标，程序版本与密钥轮换不改变它。新程序指纹使旧能力证据失效，按[启动增量更新](Harness兼容性与运行限制.md#启动增量更新)重建。目录查询和执行都复核授权。换号、换地址、撤权立即切断旧绑定。Q4 A 等价订阅合并显示，优先原选择，无记录优先本机，按完整目录判定，分页、同名和一条失败均不能改写实际选择 ID。
- [模型偏好](../../../app/backend/src/harness_plugins/preferences.py)继续用隐藏列表表示用户决定，不能在启动时清空它。按项目、账号、明确原生默认或唯一合格项预选，保留具体来源与档位。首次无可靠默认时在选择页明确指定模型和来源。新模型不自动取得体验授权。
- [首次选择页](../../../app/frontend/src/components/views/FirstUsePage.vue)通过 [设置状态](../../../app/frontend/src/stores/settings.ts) 读取检测进度。普通能力读取触发发现，首次页用 first_use=true 查询程序任务、启动扫描和当前管理员的连接检查。启动时先登记待扫描账号，等第一批连接检查入队后再逐项汇报终态。程序仍在探测时，后续检查按该工具的结果补入现有队列。设置页直接发起的本机连接检查在排队和执行期间均计入进度。复用同版本的终态。首次页区分已发现程序、有效连接和可选模型，并使用最后一轮返回的连接名称。失败和主动停用都能结束等待，体验用户只看授权目录。有[可导入项目](../../产品设计/首次使用接入引导PRD.md#导入项目)时先完成导入或跳过。提交同一组合的个人默认和首次确认，保存成功后再显示侧栏与发送框。兼容旧客户端随问答受理记录确认。
- [首次安装卡片](../../../app/frontend/src/components/views/FirstUseInstall.vue)仅在检测明确缺失且管理员有 `harness.manage` 权限时读取程序版本。优先使用推荐安装，仅有官方最新版时提前标明来源及验收提示。复用设置页的安装接口与进度，刷新页面可接回任务，回执不明只读状态。安装后重新读取首次能力和连接，保留仍有效的选择。进入工作区只停止卡片轮询，服务端继续安装和自动接入，不代替用户登录。

## 数据与界面契约

| 位置 | 需要表达的信息及约束 |
| --- | --- |
| 系统库与实例私有目录 | 每款程序区分未配置、自动接入、手选、主动停用和解除关联。另存安装来源、修订、组合、任务来源、失败原因码和提示批次。运行状态与用户决定分开，不能仅由 `enabled=false` 推断意图 |
| 管理员本机授权 | 设置页仅保留 Harness 和单条来源的启停。禁止用自动发现绕过已断开的同一来源。旧版明确决定优先，损坏或归属不明时不推断授权。异机恢复先重新核实主机和所有者，不继承旧机取密权 |
| 程序设置 | 在现有 `/connection/{id}/versions` 和原生来源视图分别提供脱敏的自动处理结果及可执行恢复操作。首次选用失败也能获取合格的安装操作，已有失效选择复用 `repair`。[程序面板](../../../app/frontend/src/components/settings/ProgramPanel.vue)与[原生面板](../../../app/frontend/src/components/settings/NativeModePanel.vue)合并同因提示，组件信息移入高级管理 |
| 工作区 | 复用 `capabilities.changed` 和 `/capabilities` 静默更新本人可选项。旧版提示领取接口保留兼容，当前客户端无须请求。无固定选择时按[本机订阅优先规则](管理员本机原生复用.md#用户操作和授权)提供默认模型 |
| 备份、审计和迁移 | 个人备份不含主机授权、程序文件或原生凭据。整机恢复核对系统库、程序、运行时和签发进度。审计保留来源类别、阶段、结果和必要标识，避免记录路径、密钥、登录文件和上游原文 |

同步[接口](../接口设计.md#平级-harness-契约)、[系统库](../数据库设计.md#harness-验收与发布)、[个人偏好](../数据库设计.md#平级-harness-偏好)和[界面](../UI设计规范.md#平级-harness-设置)，实施时对齐 Schema、前端类型和 Mock。

## 实施顺序与验证

| 顺序 | 交付与退出条件 |
| --- | --- |
| 1. 公共依赖 | 三端配置与启动自修复，组件安装清单、共享执行副本和历史迁移。核对 HA-03～04，含离线、有损坏文件、镜像与并发使用 |
| 2. 自动发现与验收 | 后台任务、完整候选、签发切换、推荐版恢复和人工覆盖。核对 HA-01～02、05～07、13，含再次升级和关机中断 |
| 3. 连接与首问 | 管理员绑定、目录补排、来源开关、首问受理和跨账号隔离。核对 HA-09～12、14，按仓库规则覆盖相关权限、凭据、隔离、迁移与恢复专项 |
| 4. 多端呈现 | 默认只显示主程序，必要操作与静默接入按 HA-07～10、14 在宽窄屏、多个设备和弱网场景核对 |

优先扩展[程序与验收](../../../app/backend/tests/test_account_programs.py)、[本机连接](../../../app/backend/tests/test_local_connections.py)、[目录启动](../../../app/backend/tests/test_personal_connections.py)及[设置交互](../../../app/frontend/tests/components/accountSettings.test.ts)已有用例。按环境分别记录真实程序、模拟上游和真实账号结果。当前[执行平台](../../../app/backend/src/isolation/platforms/catalog.py)覆盖 Linux 和 WSL2 x86_64。其他平台的环境脚本可用性与真实 Harness 执行资格分别验收。

# Windows 原生适配技术设计

> **AC-50 已接入，分项验收中**　[三端执行](个人AI工作台.md#平台职责)移除 Curio 的 AppContainer 依赖。继续核对两种 Windows 版本的原生行为和[未通过事项](../../技术验证/个人AI工作台验证方案.md#平台与遗留问题)。

AC-47 · 2026-12-26 · **实施中，未放行**　[PRD](../../产品设计/Windows原生适配PRD.md) · [已确认范围](../../docs-for-agents/开发计划.md#windows-原生适配) · [验证与放行](../../技术验证/Windows原生适配验证方案.md) · [平台公共边界](跨平台执行解耦.md#后续接入点)

## 本次实现

[平台选择](../../../app/backend/src/isolation/platforms/__init__.py)中的 `WINDOWS_RELEASED` 保持关闭。只有测试在本进程显式传入 [Windows 实现](../../../app/backend/src/isolation/platforms/windows/)。没有请求参数、环境变量或用户设置可以提前启用。机器身份 `windows`、架构 `x86_64` 和安装包 `windows-x64` 独立登记。Windows 不加入 Linux 与 WSL2 的资格共享组。[管理员开发入口](../../../app/backend/src/development/host.py)有独立的 Windows 发布决定，当前同样关闭。

| 已接入部分 | 关键约束 | 还需验证 |
| --- | --- | --- |
| [主机与资源组](../../../app/backend/src/isolation/platforms/windows/host.py) | 仅识别 Windows 11 客户端家庭版、专业版原生 x64。本轮 Job 最多 192 个进程，共享 2 GiB 内存和至多两个逻辑处理器的 CPU 配额。普通账号进程持有最后句柄 | 资源耗尽、任务管理器强制结束、临时盘空间限额和整机重启 |
| [受限启动](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/AppContainer.cs)与[会话](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/session.py) | 启动器进入 Job 后才收到启动字节。为每次调用创建全新 AppContainer，不复用已有 SID，不授予旧版单用户使用的 `internetClient`。核验挂起子进程后恢复。只传本次文件、环境和标准流 | 受限的签名组件、其他系统账号和复杂撤权竞争 |
| [客体转发](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/guest.py)与[宿主通道](../../../app/backend/src/isolation/platforms/windows/channel.py) | 客体回环端口独占绑定。显式来源和 HTTPS CONNECT 都映射为已有 `Binding` 的序号，宿主终止 TLS 并复核协议、授权和地址。接收帧不能指定宿主拨号目标。管理进程与问答进程用不同目录和端口 | 直连拒绝矩阵、固定域名不接受代理的客户端、OAuth 回调和系统代理 |
| [解析](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/reader.py)与[命令](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/offline.py) | 独立暂存解释器和必需库。读取器只收到一份原件，未随镜像提供的 PDF、OCR 和旧 Office 工具不声明可用。计算按需获得只读输入、解析结果和工作目录，用相对路径向模型说明位置。受管公网代理沿用[公共策略](../../../app/backend/src/isolation/platforms/public_web.py) | 依赖安装、所有格式、磁盘与输出上限、异常交付 |
| [验收工作进程](../../../app/backend/src/isolation/platforms/windows/supervisor.py) | 经继承管道向指定进程传递套接字，导入确认后关闭源端。跳过虚拟环境的转发进程，用基础解释器继承虚拟环境，确保套接字接收者和父进程检查使用真实 PID。父管道断开即退出。独立签发日志支持中断后核实 | 四款完整 HQ 及签发流程、异常恢复和异机复核 |

[分项结果与失败原因](../../技术验证/Windows原生适配验证方案.md#原生账号版实测)按系统和程序分别记录。下文列出完整设计与尚待验证的要求。

### 专业版兼容处理

- AppContainer 会把临时路径重定向到合成 `LOCALAPPDATA` 下的 `Packages/<容器名>/AC/Temp`。[启动器](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/windows_host.py)在授权前为本次容器创建该目录，SQLite 迁移可创建临时表。回收只对已核对的本地根使用扩展路径删除深层文件，继续拒绝外部传入的设备路径。
- Node 配套适配器在创建子进程时使用[同容器标准流](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/stdio.cjs)。[固定版本 libuv](https://github.com/nodejs/node/blob/v22.22.2/deps/uv/src/win/pipe.c)会把部分访问拒绝当作管道重名重试。预加载仅为本次已暂存的配套程序建立 [LOCAL 管道](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-createnamedpipea)，将已连接的描述符交给原生 spawn。其他启动方式保持原语义，子进程仍由原 Job 约束。
- 目标提供 `Target.acp_exchange` 且对端声明支持时，Codex 使用 [MCP over ACP](../../../app/backend/src/isolation/acp_tools.py)。发现与列举可在建会期间进行，调用须绑定本次服务标识、当前会话、活跃提问和工具调用 ID。按[发现协议](https://py.sdk.modelcontextprotocol.io/api/mcp_types/DiscoverResult/)声明不共享缓存。只允许经已登记的私有端点访问原有读取器和操作授权，参数不能选择端点或传入令牌。结果交付前再复核授权。不支持该协议时拒绝依赖它的工具调用。其他平台保留标准流。
- PowerShell 的初始位置可能落在其他盘。只在本次运行空间内创建指向已授权工作目录的 `Curio:` 文件系统驱动器，标准输入和输出统一用 UTF-8，脚本错误中止运行。此设置不创建系统盘符或网络映射。
- dsh 的 PyPI 标签为 `win_amd64`，包内[程序与助手前缀](../../../app/backend/src/harness_versions/metadata.py)使用 `win-x64`。按平台核对助手后缀与摘要。测试副本经过现有解包校验，尚未授予 Windows 发行资格。

- [本机程序目录](../../../app/backend/src/account_programs/inventory.py)按终端顺序后检查插件声明的标准安装位置，覆盖未刷新 PATH 的独立 agy。DeepSeek 桌面端依赖可能超过 MAX_PATH。[扩展路径](../../../app/backend/src/windows_files.py)仅在校验盘符和组件后用于内部文件操作，原始设备路径仍被拒绝。
- 当前实机[四款短问答和开发项目](../../技术验证/Windows原生适配验证方案.md#专业版合并后验收)与真实浏览器、模拟上游分别记录。

### 嵌入式 Node 的会话目录

[受管 dsh](../../../app/backend/src/isolation/dsh/runtime.py) 声明 `Image.node_store` 为本次 `DSH_HOME/sessions`。问答不加载祖先工作区指令、文件系统技能、会话日志上传和遥测采集，保留原有工具许可和出站字段校验。只影响受管问答配置，开发项目另行处理。

1. [Windows 会话](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/session.py)先核对存储目录在私有 HOME 内且其父目录已经建立。只在有声明的容器中预加载[本地模块](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/node-profile.cjs)。模块文件放在只读暂存根，私有 HOME 内的包清单限定插件清单查找范围。
2. 仅对已暂存的顶层 mjs 文件使用原生真实路径解析，返回路径必须相同。存储库逐级建目录时，对规范化的指定存储路径及其子路径从私有父目录开始遍历。其余路径仍用原始解析。stat、文件读写和目录创建由系统检查，不给宿主父目录授权，不映射盘符。
3. 注册了读取器或操作工具时，[标准流适配](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/stdio.cjs)按实际命令和完整参数匹配 Python 子进程。标准输入、输出使用容器内的 LOCAL 管道，错误流保留原有管道、忽略或继承语义。未知命令、shell 和其他布局不使用此转换。工具仍需要本次令牌和对应授权。
4. 内嵌运行时会把原生模块解包到带长摘要的子目录。`PKG_NATIVE_CACHE_PATH` 只指向本次私有 HOME 内的 `.cache`，对这个由平台生成的路径使用 Windows 扩展长度格式，避免原生模块加载受 MAX_PATH 影响。退出时随同一容器目录删除，用户提供的设备路径继续拒绝。

复验时分开核对插件加载、会话写入、首次推理、工具进程及中断清理，见 [WIN-16](../../技术验证/Windows原生适配验证方案.md#win-16-建会与工具复验)。

## 入口与依赖方向

```text
现有 UI / API → 账号、工作区、任务票据、调度、插件协议
                         ├─ 受管问答 → Process + Network → Platform / Session
                         │                                 ├─ Reader / compute
                         │                                 └─ Supervisor
                         └─ 已授权开发项目正文 → development.host → Backend / Terminal

程序管理 → 文件校验、受管运行时、执行证据 → 对应平台实现
```

下表列出公共入口和各阶段的职责。操作系统层不按品牌选择策略，插件不自行创建沙箱。公共层继续决定谁能读什么、外发到哪里、何时撤权。

| 部分 | 已有入口 | Windows 改动 |
| --- | --- | --- |
| 启动 | [PowerShell](../../../scripts/windows/)、[主入口](../../../app/backend/src/main.py)、[开发进程](../../../app/backend/src/development_supervisor.py) | 共用模式、端口、锁和资源版本。核对静默进程、监听句柄交接、退出与重启 |
| 受管执行 | [平台选择](../../../app/backend/src/isolation/platforms/__init__.py)、[执行契约](../../../app/backend/src/isolation/platforms/contract.py) | 在 [Windows 平台](../../../app/backend/src/isolation/platforms/windows/)实现目标布局、会话、资源组、私有通信、读取器、计算和验收进程。按系统延迟导入 |
| 数据与程序 | [系统库](../../../app/backend/src/identity/storage.py)、[工作区路径](../../../app/backend/src/workspaces/paths.py)、[程序文件](../../../app/backend/src/account_programs/host_files.py) | 提取 Windows 句柄、文件身份、访问控制和安全替换实现。按用途分别传入校验策略，禁止用普通导入的宽松条件检查密钥 |
| 开发项目 | [开发接口](../../../app/backend/src/development/host.py)、[会话层](../../../app/backend/src/development/sessions.py) | 拟建 `development/windows.py` 和专用工作进程。复用任务授权、输出游标和幂等，不导入 Linux 的 PTY 或 sudo 实现 |
| 版本与资格 | [平台清单](../../../app/backend/src/isolation/platforms/catalog.py)、[组合](../../../app/backend/src/account_programs/execution.py)、[签名报告](../../../app/backend/src/account_programs/receipts.py) | 显式区分主机、处理器、包格式、运行时摘要、执行协议和验收结果。下载、自动接入、原生登录、实际执行分别检查 |

## P0 启动与存储

- [安装器](../../../scripts/windows/setup.ps1)遇到已有 uv 目录缺少主程序时，只从经摘要校验的下载包补入缺件，拒绝重解析目录。并发写入时不覆盖已出现的目标。Node 首次安装、替换和旧目录清理对内部 ZIP、暂存及旧目录使用本地扩展路径；启动时返回通常的盘符路径。引导阶段尚未安装 pywin32，因此仅用标准库处理本机生成路径。
- 保留 `setup.ps1`、`setup-cn.ps1`、`dev.ps1`、`stop.ps1` 和双击入口。部署账号为普通用户。核对 Windows PowerShell 5.1 与 PowerShell 7 的编码、空格、参数引用、退出码和子进程 PATH 还原。依赖锁、下载源、摘要、原子更新与离线预检共用现有流程。配置只准备工具，不扫描个人凭据或发模型请求。
- [本机证书](../../../app/backend/src/local_https.py)沿用[当前用户信任](../../../app/backend/src/local_trust.py)，只交付需要信任的公开证书，私钥留在受保护位置。开发与生产共用数据但会话按站点隔开。开发模式保留 Windows 监听套接字交接。公网只交付打包资源，沿用专用回环上游、精确域名和外层认证。业务数据不落浏览器持久缓存。
- 系统库已有 Windows 所有者、DACL 和字节锁检查。沿调用链核对个人库、凭据、附件、日志、备份暂存和恢复目录，创建时就限制访问。首次初始化、迁移与恢复使用同一实例排他锁。进程结束后可重获锁，不能按锁文件是否存在删除实例锁。按[整机恢复](../../../app/backend/src/site_recovery/README.md)验证更换系统账号后的权限、密钥和重新授权。
- [Python 3.12 的 Windows 事件循环](https://docs.python.org/3.12/library/asyncio-platforms.html)对管道、子进程和文件描述符有不同支持范围。保留支持子进程的事件循环，阻塞 Win32 I/O 交给受控工作线程或异步句柄，回调切回所属循环。取消必须唤醒等待并回收句柄。开发重载、生产服务和独立运行器分别验证。

## P1 隔离、资源与出站

### 启动与回收

1. `current()` 选择实现。`machine()` 只识别目标，`installed()` 检查可用条件，执行前再核对程序、权限、任务代次与必要能力。无实现、无资格、停用和暂时不可用保留各自原因。平台诊断不改变普通用户访问开关。
2. 复用[启动组件信任检查](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/windows_host.py)。按[Windows 源码依据](../../docs-for-agents/开发日志/2026-12-22-25-Windows沙箱源码校验.md)分别处理 Git、可信源码包和签名组件，不混用信任来源。只传固定入口、显式参数、最小环境与必要句柄。为每个隔离会话分配独有身份和私有目录。启动前清除宿主代理、登录路径和无关凭据。
3. 参考 [AppContainer 启动模型](https://learn.microsoft.com/en-us/windows/win32/secauthz/implementing-an-appcontainer)和[资源隔离](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation)。先挂起，核对容器 SID、令牌、能力、继承句柄和作业归属后再继续。验证普通容器可见的公共资源，必要时评估 LPAC 的兼容性。命令、解析和持有登录材料的进程分身份，不给任意代码同一份 HOME 或凭据。
4. [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)承载本轮共享的进程与资源预算。核对嵌套作业、子进程归属、CPU、内存和进程数。用[作业限制](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_limit_information)设置最后句柄关闭时终止，保护持有者句柄。临时存储、输出量、外发和活动时限另按公共调度与文件预算执行。验证启动器崩溃时挂起进程也可回收。无法约束时拒绝启动。
5. 撤权先阻止交付和新出站，关闭绑定，再中止相应进程树。排空管道、等待子进程、回收句柄和临时授权，最后删除本次私有目录与容器配置。杀进程与关闭可重复调用。清理中断后仅识别带实例归属、已无活动租约的资源，无法核实则隔离保留。禁止按同名进程、目录前缀或通用配置名批量删除。

### 私有通信与网络

| 流量 | 方案与必须验证的条件 |
| --- | --- |
| 标准输入输出、工具、验收 | 优先用显式继承的匿名管道。需连接的端点评估[命名管道访问控制](https://learn.microsoft.com/en-us/windows/win32/ipc/named-pipe-security-and-access-rights)，仅本机，按会话身份设置最小 DACL，复核对端身份和本次授权。不以随机名称代替认证 |
| 模型、登录、目录、额度 | 每次调用由公共策略生成 `Binding`。先验证无直接网络权限的容器内桥接进程能否用仅本次可达的端点把字节送入宿主处理函数。宿主按协议核对目标、身份、正文和额度后才外发。系统的 HTTP(S) 代理仅由受控宿主使用 |
| 固定域名、管理回环与 TLS | 分开验证支持显式端点、支持代理和固定域名的客户端。测试局部路由、名称解析、证书信任、流式响应、回调和并发端口冲突。临时 CA 仅给本次 CLI，TLS 私钥只在受保护的宿主侧。管理通道和外部 OAuth 回调各自校验。禁止修改系统 hosts、全局根证书、全局回环豁免或向局域网开放管理端口 |
| 读取与计算 | 解析器和无工作区的计算任务断网。获准工作区的命令只通过受控公网代理。拦截私网、回环、元数据目标及重定向后的越界访问。已批准的管理员本机连接例外只在对应连接中生效，不能下放给计算或读取进程 |

**未知项与退出条件。** Windows 未验证可等价实现 Linux 的隔离区网络视图。必须分别证明真实程序正常握手、未授权直连失败、宿主只收到授权请求、同机另一个会话无法复用端点。固定域名无法安全接管时，仅关闭该组合。Q3 已排除常驻服务。任何一款未通过时按 Q2 保持四款首发关闭。

### 文件与程序副本

[私有目录](../../../app/backend/src/identity/storage.py)先核对所有者为当前账号，再接受该所有者、系统、管理员和 [OWNER RIGHTS](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/understand-security-identifiers) 的允许项，兼容 [Python 按 0700 创建的目录](https://docs.python.org/3.12/library/os.html#os.mkdir)。拒绝空 DACL 指针及其他账号的允许项。

查询所有权时，Windows 的文件或路径不存在（2、3）与其他平台一样按 FileNotFoundError 处理。分支删除提交后，[历史清理](../../../app/backend/src/acp_proxy/history.py)允许尚未建立的原生历史目录缺席，继续回收附件并通知变更。其他访问错误仍拒绝。

[附件原件和成品](../../../app/backend/src/attachments.py)在替换前先把暂存设为只读。删除或替换已有只读对象时固定父目录，核对私有文件、链接数和所有者，在持有文件句柄时处理只读属性。替换失败时只对仍是同一文件的旧对象恢复只读。清理锁定文件失败时按[引用与回收](../数据库设计.md#53-引用与回收)留待重试。见[家庭版复验](../../docs-for-agents/开发日志/2026-12-27-07-Windows文件回收.md)。

[Windows 文件操作](../../../app/backend/src/windows_files.py)先拒绝设备、网络路径、保留名和备用流。按 [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew) 逐层持有禁止删除的目录句柄，检查重解析点，源文件拒绝写共享与额外硬链接。工作目录授权前也要固定目录。读取直接转交同一文件句柄。Windows 的路径和句柄查询对执行位与旧 `ctime` 报告不同，使用卷、文件 ID、类型和写权限、链接数、创建与修改时间、长度核对身份。重新读取内容，禁用 Windows 程序按时间戳缓存摘要。签发日志刷新同目录暂存后用 [MoveFileExW](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-movefileexw) 请求写穿替换。断电恢复仍需单独验证。

在创建、打开、复制、发布、恢复和清理时按用途重查文件身份。Windows 上对受管根和每级成员用句柄核对卷、文件 ID、类型、所有者、DACL 与链接数。按[重解析点与文件操作](https://learn.microsoft.com/en-us/windows/win32/fileio/reparse-points-and-file-operations)核对父目录联接和叶子替换。拒绝越界路径、设备路径、备用数据流、大小写或尾部字符归一后冲突、受管目录中的非预期链接和可变换目录。不能仅靠字符串前缀或一次路径解析。

已打开的源从同一稳定句柄限量读取，验证前后身份与摘要，写入受保护的同卷暂存，核对内容和权限后再切换。文件占用、磁盘满或替换中止时保留旧版本。为 Windows 单独验证刷新、替换、崩溃恢复和回滚语义，包括带 WAL 的库和签发记录。不能以空实现代替目录同步。宿主程序只读复制，不能改写现有安装或扩大用户目录权限。

## P2 程序与执行资格

- [程序缓存](../../../app/backend/src/harness_versions/files.py)将摘要文件名保留为逻辑路径，在文件系统读写、续传、校验、旧缓存认领和删除时转换为 Windows 可用的长路径。修复实例内只读 Node 时，在受控目录暂存并复核新副本，不对原文件解除只读。占用或链接时拒绝切换，若旧文件已移出且新目标仍为空则回滚。发生名称冲突时保留旧件，不覆盖其他进程的写入。
- 按[主机及进程架构](https://learn.microsoft.com/en-us/windows/win32/api/wow64apiset/nf-wow64apiset-iswow64process2)核对 Python、CLI、助手和 Node 的实际类型。只接受 Windows 11 x64 家庭版与专业版的原生 x64 进程。区分安装器的 `win-x64`、程序包的 `windows-x64` 和执行身份的架构字段。现有 `BUILDS` 每台机器标识只映射一个架构。后续如需多架构，在扩展前明确每个目标的唯一键或改为按机器和架构查找，保留旧签名序列化和身份摘要，禁止后注册项覆盖先前架构。
- [受管运行时](../../../app/backend/src/account_programs/dependency.py)按包格式登记 Node 文件名、版本及执行文件摘要。[环境脚本的归档](../../../app/backend/src/node_runtime.py)不单独授予执行资格。检查 PATH、已选路径、官方安装目录、桌面程序和 npm 布局。解析包装器只定位受信实际入口，不运行任意 `.cmd`、`.ps1` 或用户 shell。保留来源、助手与依赖树身份，替换后重新核对。
- [后台发现](../../../app/backend/src/account_programs/automatic.py)遵守显式停用和升级绑定。先复用有效证据，超出区间或同版本文件变化时在本机独立验收。运行器、签发端与 Web 进程分开，宿主退出时子进程退出，恢复前核对未决签发记录。Windows 不进入 Linux 与 WSL2 的仓库共享组。版本清单的下载许可、实例执行资格、用户连接与管理员授权分别判定。
- 核对 [WheelEvidence](../../../scripts/harness/reports.py)、[资格表](../../../app/backend/src/account_programs/qualification.py)和[签名元数据](../../../app/backend/src/harness_versions/metadata.py)。已有 Windows 审核矩阵不能提供账号版 wheel 资格。若新增发行格式，先补端到端证据、旧清单回读、撤销和回退。无可用包时不得用别的平台包代替。

[订阅复验](../../技术验证/Windows原生适配验证方案.md#专业版订阅复验)分别覆盖 Codex 和 Google。前者只在[管理员本机来源](管理员本机原生复用.md#适配范围与限制)核准默认配置的继承只读组，后者通过独立 Google 授权保持账号隔离。两者都不要求修改宿主文件权限。

## P3 问答、资料与文件

- 四款共用[受管代理](../../../app/backend/src/acp_proxy/managed.py)与平台 `Layout`。用 Windows 客体路径区分工作目录、解析结果、原始附件只读副本和输出目录。新建与恢复共用同一目录。传输中的下载引用继续为 `outputs/文件名`。读取器、MCP、工作进程的端点若不能用现有 `Path` 表达，先在契约层抽象私有端点，不能把管道名当普通磁盘路径处理。
- [个人连接](../../../app/backend/src/personal_connections/)区分服务账号的有效本机来源、显式导入和个人新授权。管理员来源按 AC-46 处理，普通用户和体验用户不得扫描宿主凭据。网页登录回调、设备码、Key、续签及身份变化按插件分别验证。未支持来源保留相应缺口。
- [资料代理](../../../app/backend/src/reader_broker.py)和[回答文件](../../../app/backend/src/answer_files.py)继续核对授权与版本。在同一回答内试验输入只读、脚本、依赖、文档和图片生成，公开成品前按句柄重新取证。停止、撤权和结果不明不发布。恢复只读已匹配的状态，分叉不得写穿父目录。原生历史不可用时按既有重建规则处理。
- 按[四款矩阵](../../技术验证/Windows原生适配验证方案.md#逐款验证)分开核实登录、真实模型、能力与桌面来源。主问题、标题、摘要、后台目录与验证任务分别取得授权。沿用 API、状态管理和按需读取，不增设 Windows 专用页面或独立凭据表。

## P4 管理员开发执行器

正式管理员绑定后，受理时冻结项目、目录身份、执行账号、程序和来源。执行前在实际账号下重查卷与文件 ID。切换目录、换盘、另一个账号看不到映射或工作树已替换时拒绝旧操作。保持默认启动账号和可选独立开发账号的差别。无法委托时禁止回退，不能通过 Web 收集密码。

- **目录和 Git。** 从本地盘符开始，处理中文、空格、长路径、大小写、换行、锁和并发保存。保留目录绑定、编辑版本、冲突提示与工作树归属。按 Q4 在访问前拒绝 UNC、映射网络盘与指向共享目录的联接。不能借此访问 WSL 凭据或把共享盘当成受管存储。
- **终端和后台任务。** 参考 [ConPTY 生命周期](https://learn.microsoft.com/en-us/windows/console/creating-a-pseudoconsole-session)，读写分别处理，调整尺寸、排空剩余字节后再报告退出。交互终端优先现有可用 PowerShell，明确记录实际解释器及编码。原生工具自带命令保持其语义。显式后台任务由工作区独立持有，普通回答进程结束不误杀。停止、撤权、项目移除和停服按现有生命周期回收。

[ConPTY 前置实测](../../技术验证/Windows原生适配验证方案.md#专业版复验)发现父进程的标准流重定向可能使 PowerShell 直接读写父端。在单独的临时进程中消除这三处重定向后验证中文输入、调整尺寸、排空和退出码。后续实现要隔离启动器，不能修改并发运行中的 Web 进程或其他终端的标准句柄。

### 专业版开发项目实现

- [家庭版复验](../../docs-for-agents/开发日志/2026-12-27-08-Windows安装恢复.md)后，浏览、绑定和编辑改用持有目录句柄期间核对的绝对路径，不再要求进程能把该目录设为工作目录。向前端返回普通盘符路径，文件操作使用内部长路径，保存时沿用实际文件名拼写。目录身份包括本机 Windows 用户，环境名不取 WSL 变量。Git、终端和实际程序仍依赖其工作目录支持。ConPTY 辅助进程在启动所选 PowerShell 前移除继承的模块目录变量，让该版本自行构造默认模块列表，不影响 Web 进程和其他终端。
- [进程入口](../../../app/backend/src/development/windows.py)只选择符合首批条件的主机。服务持有 Job 的唯一句柄，先绑定基础解释器的实际 PID，再通过标准输入交付任务。ACP 和终端使用同一个目录身份校验。启动用户的 SID 参与绑定，指定其他账号无法取得身份时返回 `DEVELOPMENT_ACCOUNT`。目前尚不支持切换至另一 Windows 账号运行。
- [文件工作进程](../../../app/backend/src/development/windows_worker.py)在访问前核对本地固定盘，逐层固定目录并校验文件身份。目录选择器只列固定盘，隐藏重解析点。保存按卷和目录文件 ID 串行化。复核旧内容和换行后，用 [ReplaceFileW](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-replacefilew) 保留目标文件属性和命名流。原文件采用旧式访问列表时，系统可能补上[自动继承标记](https://learn.microsoft.com/en-us/windows/win32/secauthz/automatic-propagation-of-inheritable-aces)。工作进程固定目标后核对卷、暂存文件 ID、授权主体、掩码、条目顺序及其他标记，仅在差异确认为这一转换时恢复并复查原 DACL。不会将旧列表应用到其他文件或覆盖已变化的授权。详见 [N06 复验](../../docs-for-agents/开发日志/2026-12-27-11-Windows保存权限.md)。Git 入口在进入项目之前确定。
- [ConPTY](../../../app/backend/src/development/conpty.py)在独立辅助进程中创建。输入和调整尺寸通过同一有序通道，输出另行读取，排空后才报告退出码。优先 PowerShell 7 的标准安装位置，其次系统 Windows PowerShell。显式后台命令由工作区持有独立 Job。附件工具和后台命令分别使用本轮认证的临时回环端口，读取请求转给原有代理，启动或交付时复查权限。

### 代理及命令依赖

宿主出口按[统一代理规则](../../../app/backend/src/isolation/README.md#代理的虚拟地址)处理系统固定代理与虚拟地址。上游、已批准的端点和获准联网的命令复用解析与传输，Guest 只能看到任务内的回环桥。

[Windows 命令运行时](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/runtime.py)在本轮可安装依赖时为隔离解释器准备只读的[目录兼容模块](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/isolation/platforms/windows/command_dirs.py)。将 TMPDIR 放在短的私有运行目录下。命令在受限的临时、工作和包目录内创建 0700 子目录时继承父目录授权，供 pip 的临时目录使用。已存在的包根按原语义处理，不要求上级目录可列举。仅此解释器加载，个人站点和包目录中的 .pth 不作为启动钩子。应用进程、CLI 与阅读器行为不变。

## 交付和回退

每阶段通过对应 WIN 用例后才扩大范围。原生实验使用隔离实例、受控上游和独立配置，不写入用户生产状态。若需要改变数据库、外部接口、执行 ABI 或签名格式，先补迁移、旧版兼容与停用设计。发布资料按已通过的系统、架构、版本、程序来源、登录方式和功能标注。发现越权立即撤销受影响资格，阻止新交付并核实在途任务，保留历史和审计。仅允许恢复仍符合当前权限和资格的旧组合。回退程序不回滚用户数据。

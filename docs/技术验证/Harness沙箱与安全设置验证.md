# Harness 沙箱与安全设置验证

> 本文是 v0.3.x 的历史证据。当前程序已移除三端专用组件与安全开关，原生运行见 [AC-50](个人AI工作台验证方案.md#本版证据)。

2026-12-17 · [需求与 HS-01～08](../产品设计/Harness沙箱与安全设置PRD.md#5-验收标准) · [后端](../系统设计/后端架构设计.md#harness-沙箱策略) · [本机 API](../系统设计/接口设计.md#harness-安全设置)

**已用真实 OpenCode 2.5.1 验证 WSL2 和原生 Windows 的沙箱、直接运行及切换。** 模型端为本机测试服务，使用合成凭据。未使用真实账户、扣费、放开防火墙、修改系统软件源或执行管理员安装。macOS 缺少签名和真机证据，暂不计入系统隔离通过范围。

## 环境与结论

| 后端系统 | 实测方式 | 证据与限制 |
| --- | --- | --- |
| WSL2，Ubuntu 20.04，x86_64，Linux 6.18.58.1，Python 3.12.16 | Bubblewrap 0.4.0 与本机直接运行 | 用外层网络命名空间只保留回环。验证管理接口、ACP、目录、并发、切换、工具、授权附件与 OCR。另在测试进程内遮蔽 bwrap 可执行文件，确认检测为未安装、可安装，真实问答、取消、错误处理与重启通过 |
| 原生 Windows 11，10.0.26300.0，x64，Python 3.12.16 | AppContainer 与本机直接运行 | 通过 Windows 本机 Python、PowerShell 和 OpenCode.exe 执行。实测系统签名、合成私有文件不可读、配置不可改、临时目录可写、回环管理接口未认证返回 401、回环模型可用。启动器先检查子进程令牌和容器身份。退出后检查本次测试的容器身份已清理 |
| macOS | 签名组件源码、构建脚本及模拟测试 | 缺少兼容包时保留所选 CLI，本机直接运行，暂停远端调用。已覆盖模拟的安装校验、不兼容与结果不明，未在 macOS 编译、签名或运行 |
| 原生 Linux、其他架构 | 与 WSL2 共用 Linux 路径 | 未在独立 Linux 桌面和 ARM 机器上实测。Ubuntu Ports 的 ARM64 选源使用合成索引验证 |

## 按需求核对

| 编号 | 结果与复核入口 |
| --- | --- |
| HS-01 | [策略与接入](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/tests/test_sandbox.py)覆盖缺少偏好、共享策略、关闭与恢复。不同系统缺组件时版本检查与程序安装入口可用。真实 CLI 缺组件测试中，本机问答、远端重生成、远端提问合计产生一次模型请求 |
| HS-02 | [页面测试](../../app/frontend/tests/components/accountSettings.test.ts)覆盖自动保存、失败恢复、迟到响应、损坏偏好修复、任务与进程状态、取消和重新打开。Chromium 实测宽度 1220、375、320 像素。两个独立浏览器上下文用键盘切换，均通过 WS 收到能力刷新并同步选择。第三个经回环代理模拟局域网，安全页无管理控件，读取、保存和复检均返回 403 |
| HS-03 | 旧单用户接口上的回环验证属于历史记录。现有[原生目录测试](../../app/backend/tests/test_opencode_native.py)核对离线模型与 ACP 选择，[账号版隔离验证](../../app/backend/tests/check_isolated_opencode.py)覆盖个人连接与读搜。外部模型服务联网仍待逐平台验证 |
| HS-04 | WSL2 两种运行方式分别验证工具限制、跨会话授权、继承资料和 OCR。外网受限时搜索按失败处理。读取器不可用时停用文档解析和 OCR，原生图片独立判断，失效的会话授权不复用。见[读取器验证](../../app/backend/tests/test_reader_and_isolation.py)。原生 Windows 和 macOS 没有本次实测通过的附件解析器 |
| HS-05 | 模拟未执行目标程序的启动故障，最多一次复检和一次再启动。认证、程序配置、超时、取消、结果不明都不触发直接重试。WSL2、Windows 各自执行「远端沙箱任务等待 → 关闭后本机问答 → 自动后远端问答」，三次有效提问恰好三次模型请求。旧任务完成，切换期间拒绝的请求未发送，重建保留历史 |
| HS-06 | [授权回归](../../app/backend/tests/test_opencode.py)和策略测试覆盖远端问答、排队后失权、重试、重生成、可选标题、必要摘要、额度过滤、已撤销授权与连接替换。摘要、压缩等沿用相同服务端来源校验。物理局域网双端及真实长历史压缩仍待验 |
| HS-07 | [安装测试](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/tests/test_sandbox_install.py)覆盖单任务、取消、系统拒绝授权、缺少授权代理和校验失败。[跨平台测试](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/tests/test_sandbox_platforms.py)覆盖签名包暂存、完整性与探测失败。Windows 实机编译两份 C# 程序，用正确大小和摘要的未签名包确认拒绝安装。正式签名包和管理员授权全过程待验 |
| HS-08 | 见下方实测。模拟覆盖超时、断点续传、国内镜像缺包、回退、手动切换、缓存复用、不同架构、错误摘要与缓存硬链接。未验证所有发行版和网络区域 |

## 下载与授权

同一 WSL2 环境，分别用空缓存预取发行版索引指定的 `bubblewrap 0.4.0-1ubuntu4.1 amd64`。下列耗时为本轮预取值，不含授权、系统安装和复检。网络出口地域未独立确认。

| 选择 | 实际来源 | 耗时 | 结果 |
| --- | --- | --- | --- |
| 国内优先 | 国内镜像 | 约 0.34 秒 | 35,292 字节，SHA-256 匹配，APT 再校验通过 |
| 官方源 | Ubuntu 官方源 | 约 1.86 秒 | 同样大小和摘要，APT 再校验通过 |

[下载器](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/debian.py)只为匹配的 Debian / Ubuntu HTTP 仓库启用加速。预取走 HTTPS，默认先清华再中科大，缺包或传输异常可回退官方。依照 [APT HTTP 传输选项](https://manpages.debian.org/stable/apt/apt-transport-http.1.en.html)，只在本次命令中给匹配仓库指定回环代理，代理只返回校验过的指定归档。APT 仍按包名安装并使用发行版索引。测试用 `apt-get download` 在临时目录验证，没有调用 `install`。

HTTPS 仓库、无匹配索引的环境和其他发行版走[系统包管理器](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/packages.py)已有软件源，该路径无法保证指定地区或续传。Windows 和 macOS 走应用随附组件，无独立组件下载地址。应用不收集管理员口令。

## 发布前复验

- **Linux 与 WSL2**　在干净的测试机分别验证点击安装、授权取消、安装成功、缺少包索引、内核禁止命名空间和应用重启。确认没有改动系统源或全局内核策略。核对受限环境下「关闭」不会被安装或复检重置。
- **Windows**　在发布机使用 [构建脚本](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/scripts/windows/build-sandbox.ps1)和代码签名证书生成组件及清单。验证一键配置、签名异常、旧版保留、连接间隔离和真实外网模型。参照 [AppContainer 实现](https://learn.microsoft.com/en-us/windows/win32/secauthz/implementing-an-appcontainer)及[网络隔离](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation)。[源码校验](../docs-for-agents/开发日志/2026-12-22-25-Windows沙箱源码校验.md)使用微软签名系统宿主。核对 Git 提交更新后重启生效、拒绝未提交的 C# 修改，以及无 Git 源码包安装后替换文件会被拒绝。
- **macOS**　在装有 Xcode 的发布机指定 `CURIO_SIGN_IDENTITY`，运行 [构建脚本](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/scripts/macos/build-sandbox.sh)。复核签名、权限、[目录书签](https://developer.apple.com/documentation/security/accessing-files-from-the-macos-app-sandbox)与[子进程隔离](https://developer.apple.com/documentation/xcode/embedding-a-helper-tool-in-a-sandboxed-app)。分别使用可兼容和不兼容的用户 CLI，核对原路径和摘要不变、禁止访问合成的私人文件和其他连接、回环管理认证及撤销权限。
- **共同项**　在隔离数据目录按[后端说明](../../app/backend/README.md#接入-opencode)运行真实程序套件。使用物理双端复验远端来源、恢复前撤权、含摘要和历史压缩的调用次数。单独完成 S01。真实提供商、费用及跨账号行为沿用 OC 验收。

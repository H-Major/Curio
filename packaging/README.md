# Curio 统一组包

三端组包使用包内 Python 核对后端导出的远程接口与代理清单。若提示清单过期，按[远程构建说明](../app/remote/README.md#本地构建)同步并复核，再重新组包。

在目标机器的仓库根目录运行：

```sh
uv run --python 3.12 packaging/build.py
```

需要 `uv`、Go 1.26+。Windows 和 macOS 需要支持 `--require-build-hashes` 的 `uv`，用于构建只发布源码包的桌面依赖。没有预构建前端时，先在 `app/frontend` 执行 `pnpm install --frozen-lockfile`；组包入口会构建生产前端和兼容包。已有构建可传 `--frontend-dist <目录>`，同时在相邻目录提供 `pnpm build:mount` 生成的 `portal-mount/`。普通前端的版本、生产模式及每个资产摘要都会重新校验。

| 目标 | 默认格式 | 额外工具 |
| --- | --- | --- |
| Windows x64 | `inno,portable-zip` | `inno` 需要 Inno Setup 6（完整品牌样式使用 6.7.1 或更新的 6.x 版，6.3 起可用基础样式，`iscc`）及 Windows PowerShell |
| Windows ARM64 | `inno,portable-zip` | [预演](../.github/workflows/windows-arm64.yml)检查原生程序、语音识别依赖和 CLI 启动，仅测试便携包 |
| Linux x86_64 | `appimage,deb,tar-gz` | `appimage` 需要 `appimagetool`，`deb` 需要 `nfpm`；发行基线 Ubuntu 22.04 |
| Linux ARM64 | `appimage,deb,tar-gz` | Ubuntu 22.04 ARM64，见[独立预演](../.github/workflows/linux-arm64.yml) |
| macOS ARM64 | `dmg` | Xcode 命令行工具（含 `SetFile`）、`codesign`、`hdiutil`、`tiffutil`。未配置 Apple 证书时使用 ad-hoc 签名 |

`--formats` 可选逗号分隔的子集，例如 `--formats tar-gz` 或 `--formats portable-zip`。`--target` 默认按本机检测，原生模块不支持跨平台组包。`--cn` 优先镜像，失败回退官方源。`--cache-dir` 默认 `.local/packaging-cache`，归档每次按锁定 SHA-256 复验；Windows Bootstrapper 由系统校验 Microsoft Authenticode 签名。安装包默认写入 `dist/packaging/<target>`，可用 `--out` 覆盖。

六项冒烟门禁在带空格与中文的临时目录验证真实包；POSIX 环境把安装树设为只读。`--skip-smoke` 仅用于本地调试，CI 拒绝使用。验证不会安装 Curio、修改系统启动项或使用当前实例数据。Windows 交互安装完成后，点击「完成并打开」即可启动 Curio。静默安装和需要重启系统时不启动。Windows 安装器在升级与卸载前尝试停止原服务；卸载保留用户数据。便携包可由 `Curio --stop` 停服。

安装包附带[远程连接代理](../app/remote/README.md)，构建时核对兼容包与投影指纹。SM-02 会在重定位后的安装目录检查兼容入口和代理握手、退出。中转站单独部署。

手动运行 **Windows ARM64 build trial** 会在 Windows 11 ARM64 上生成 `Curio-<版本>-windows-arm64-portable.zip`。解压后运行 `Curio.exe`，默认打开浏览器。Actions 保留 3 天。检查 Codex、Codex ACP、OpenCode 和 Antigravity 的版本命令。DeepSeek 暂缺 Windows ARM64 原生 wheel。

在 GitHub Actions 手动运行 **Linux ARM64 build trial**，使用原生 ARM64 运行器构建 `Curio-<版本>-linux-arm64.tar.gz`，通过包内冒烟后解包检查启动器与 Node。试用包保留 3 天，独立于正式版和自动更新。随后从官方源下载四款 CLI 与 Codex ACP，在临时目录验证版本命令。该检查无需账号，登录和模型问答需另行验收。

## GitHub 一键发布

版本号与 CHANGELOG 随目标提交进入默认分支后，在 [GitHub Actions → Release packages](https://github.com/H-Major/Curio/actions/workflows/release.yml) 选择 **Run workflow** 和目标分支。可查看[工作流源码](../.github/workflows/release.yml)。

| 目的 | 手动选项 | 结果 |
| --- | --- | --- |
| 只验证打包 | 勾选 `dry_run`，其余选项忽略 | 三端构建、冒烟、汇总和单文件下载复验。跳过正式签名、公证和 Release 写入，已发布版本也能预演 |
| 生成草稿 | 保持默认 | 先检查版本冲突，再构建和上传十一个安装包。推送匹配版本的 `v<版本>` 标签也走此路径 |
| 直接公开 | 保持 `dry_run` 关闭，取消 `draft` | 远端附件复验通过后公开，再检查标签指向和发布状态 |

`prerelease` 可将草稿或公开版本标为预发行。已验收草稿请直接在 GitHub 点击 **Publish release**，保留验收过的附件。重新运行工作流会重新构建。

工作流共享一次生产前端构建，五个原生构建各自运行六项包内冒烟。通过后上传 Windows x64 与 ARM64 各两包（EXE 和 ZIP）、Linux x86_64 与 ARM64 各三包（AppImage、DEB、tar.gz）、macOS ARM64 DMG。在 Actions 摘要中可下载保留 7 天的 `Curio-v<版本>` 汇总包，包含十一个安装包和 `RELEASE_NOTES.md`。只有发布任务申请仓库写权限，发布说明用作正文，不另作附件。草稿可以重跑续传，未打标签的草稿可在附件复验后更新目标提交。公开前按[发版规程](../docs/Agent协作/git推送规范.md#三端安装包发布)复核三端冒烟结果、十一个安装包、签名状态及双语发布说明。真机安装检查可按需执行。

预演成功后，登录 GitHub，在运行摘要「单文件下载」中直接获取任一安装包，保留 7 天。工作流在汇总包上传后统一下载十一个安装包，关闭自动解压，按原文件名逐字节比对。Windows 便携 ZIP 和 Linux tar.gz 保留原归档格式。

公开发布后，Release 正文、介绍页和中英文 README 中的按钮直接下载对应版本附件。每次发包按[同步介绍页与下载信息](../docs/Agent协作/git推送规范.md#同步介绍页与下载信息)更新版本、预发行标记和平台说明，核对标签与十一个文件名。按[安装包分发要求](../AGENTS.md#按改动验证)直接提供安装包。

| 平台 | 可选 Actions Secrets |
| --- | --- |
| Windows | `WINDOWS_SIGN_CERT_BASE64`（PFX 的 Base64）、`WINDOWS_SIGN_CERT_PASSWORD`。可另设 `WINDOWS_SIGN_TIMESTAMP_URL`，缺省使用 DigiCert RFC 3161 时间戳服务。 |
| macOS | `APPLE_CERT_BASE64`（Developer ID Application P12 的 Base64）、`APPLE_CERT_PASSWORD`、`APPLE_SIGN_IDENTITY`、`APPLE_NOTARY_KEY_BASE64`（App Store Connect API P8 的 Base64）、`APPLE_NOTARY_KEY_ID`、`APPLE_NOTARY_ISSUER_ID`。 |

每端必需项全空时分别生成未签名 Windows 包或 ad-hoc macOS 包。部分填写会中止该端，完整填写会自动签名复验，macOS 另进行公证与票据装订。macOS ARM64 的原生问答和本地开发项目均已开放。公证状态单独标注，未公证的应用首次打开时可能被系统阻止。正式签名保留内置 Node 的上游签名，避免改变受审摘要。桌面窗口的 Python 路径配置保存在应用资源目录，可执行文件旁保留符号链接。

### 配置 macOS 发布签名

1. 在仓库根目录创建 `macos-signing/`。将包含私钥的 **Developer ID Application** 证书导出为 `macos-signing/developer-id.p12`，将 App Store Connect **团队 API 密钥**的 `.p8` 保存为 `macos-signing/notary-key.p8`。
2. 首次配置时复制 `.env.example` 为 `.env`，按示例填写 `APPLE_CERT_PASSWORD`、`APPLE_SIGN_IDENTITY`、`APPLE_NOTARY_KEY_ID`、`APPLE_NOTARY_ISSUER_ID`。已有 `.env` 时补齐这四项。签名身份可用 `security find-identity -v -p codesigning` 查看。Git 会忽略证书目录和 `.env`。
3. 用有权管理目标仓库 Actions Secrets 的账号执行 `gh auth login`，然后从仓库根目录运行：

   ```sh
   uv run --no-project --python 3.12 --env-file .env python -B packaging/upload_macos_signing.py --repo H-Major/Curio
   ```

导出 P12 时可包含匹配的 Apple Developer ID 中间证书，以便 CI 构建完整证书链。脚本在内存中把两个文件转为 Base64，再通过 GitHub CLI 写入六项 Actions Secrets。签名期间，macOS CI 会将临时钥匙串加入搜索列表，并在结束时恢复原配置。本地材料变更后可重新运行。正式 Release packages 工作流会自动签名、提交公证并装订票据。Actions 摘要中 `macOS Developer ID` 和 `macOS notarized` 都应为 `true`。需要单独设置时也可按上表在仓库的 Actions Secrets 页面录入。

仅预演校验可从仓库根目录运行：

```sh
uv run --python 3.12 python -B packaging/release_tools.py check-meta
uv run --python 3.12 python -B packaging/release_tools.py assemble --version 0.4.3 --macos-released \
  --inputs dist/windows-x64 dist/linux-x64 dist/macos-arm64 dist/linux-arm64 dist/windows-arm64 --out dist/release-review
uv run scripts/check.py --group packaging
```

发布前在 [中文日志](../CHANGELOG.md) 和 [英文日志](../CHANGELOG.en.md) 同步填写同一版本的 `## [<版本>]` 节。`check-meta` 与 `assemble` 都会检查两份正文。自定义 `--changelog` 时，英文稿在同目录、扩展名前加 `.en`。签名申请状态见[发版核对](../docs/Agent协作/git推送规范.md#三端安装包发布)。

`assemble` 使用一个新的输出目录，只写入本地附件和发布说明。将路径和版本替换为本次产物，签名状态参数见 `assemble --help`。

## 客户端更新

官方仓库的非预演 Release 构建在冒烟通过后写入发行标记。普通本地打包、源码部署和预演默认关闭。旧安装首次手动升级至支持更新的版本后，可在桌面窗口「设置 → 检查更新」手动检查或分别关闭自动下载与自动安装。v0.4.9 本机浏览器在「设置 → 本地访问密码」查看更新。v0.4.6～v0.4.8 对应入口使用「设置 → 我的账号 → 客户端更新」。只跟踪 GitHub Latest 正式版，匿名 API 限流时通过官方网页跳转和附件信息核对。三端按当前安装格式下载。默认在工作区空闲后倒计时 15 秒自动安装，可选择稍后。系统安装向导与授权提示保留。迁移前请停服备份，遇到部分写入切勿直接降级。见[交接与恢复](../docs/系统设计/专题设计/客户端自动更新.md#当前实现)。

## 桌面安装界面

- Windows 品牌向导在欢迎页展示版本、开发者署名和离线项目工作台。点击整组署名可在系统浏览器打开 [Glenn 的 GitHub 主页](https://github.com/H-Major)。仅欢迎页显示预览，进度页只保留安装状态、百分比和进度条。预览只展示示例，既不读取账号数据，也不启动应用。即使没有 WebView2 也能查看。
- Windows 安装器自动为当前用户创建桌面和开始菜单快捷方式，不额外询问。桌面已有同名 `Curio.lnk` 时保留原文件。两个新入口都从 `Curio.exe` 读取图标。组包时[嵌入脚本](windows/embed_icon.py)使用包内 Python 和已有的 pywin32，将六种尺寸的图标写入启动程序。便携版也带图标，解压不会创建快捷方式。
- Windows 首次安装默认启用「开机自启动」，当前用户登录后静默驻留托盘。可在托盘右键菜单关闭。覆盖安装和自动更新保留原设置，已有同名启动项不会被覆盖。便携版需手动开启。
- Windows 首次安装可连续点「下一步」，仅更改路径时点「手动选择」。覆盖安装沿用已装位置。默认自动选择语言，`/LANG=zhcn` 和 `/LANG=english` 可覆盖。
- 许可页读取 `licenses/LICENSE.txt`。已有 WebView2 时标题为「AGPL-3.0」。缺少时可点「查看 WebView2 协议」离线阅读，点「同意并安装」授权安装桌面组件，或选「仅安装 Curio」使用浏览器。静默部署默认不安装缺失的 WebView2，已获授权时可显式传 `/INSTALLWEBVIEW2=1`。只有缺少 WebView2 时才在许可页底部显示 SmartScreen 和隐私声明链接。安装目录中的 `licenses/THIRD_PARTY_NOTICES.md` 和第三方许可文件始终保留。
- macOS 直接拖动 Curio 到 Applications。更新或重装时保留原安装位置。窗口的[程序坞入口](launcher/dock/main.go)随包安装，成品冒烟通过它检查外层启动壳版本和桌面依赖。打包时 `uv` 根据 [dmg.py.lock](macos/dmg.py.lock) 隔离运行 [DMG 构建脚本](macos/dmg.py)，首次构建需要下载工具。应用无需安装这些工具。使用 `hdiutil verify` 校验压缩卷。封装及可选公证完成后，[只读挂载复验](macos/verify.py)会检查安装替身、签名、版本与 Node 摘要，并从镜像运行启动壳、内置 Python 和 WebKit 导入检查，验证已开放的开发项目可以解析临时目录。
- 两端沿用介绍页的 [星空与波纹](../app/frontend/src/components/intro/IntroSky.vue) 和 [品牌配色](../app/frontend/src/brand.css)。Windows 使用[静态蓝色背景](windows/blue-sky.png)。[DMG 背景源](macos/install.html) 使用[原版背景](windows/intro-sky.png)。调整后按 680 × 440 CSS 像素分别以 1×、2× 渲染为 `install.png` 和 `install@2x.png`。保持两处图标位为空，Finder 按 `layout()` 放置可拖动的真实应用和替身。

### 更新 Windows 向导素材

常规组包直接使用已提交的 PNG。仅在介绍页或预览内容变化后，使用有中文字体的环境在仓库根目录执行下列命令。首次导出需安装 Playwright 对应的 Chromium。

```sh
pnpm --dir app/frontend build
uv run --with playwright==1.48.0 python -m playwright install chromium
uv run --with playwright==1.48.0 python packaging/windows/render.py
```

[导出脚本](windows/render.py) 从本地生产构建加载[介绍页工作台](../app/frontend/src/components/intro/WorkspacePreview.vue)的内嵌演示。按 Windows 窗口布局显示「全部设备」、Windows 和 Linux 间的消息及右栏源码。导出时打开「前端 · 搜索页」的提问选项，模拟悬停在 Harness 图标上，从离线导出时在多端互联画框内生成的[完整菜单](../app/frontend/src/demo/ModelScene.vue)补齐选项。Harness 列表与模型及思考强度面板并排，相隔 8 px。工作台外框为 1060 × 660，含阴影留白的图片为 1120 × 720。检查 `workspace.png` 的项目列表、对话、跨会话消息、中文、圆角、四项图标和选中标记，确保无裁切或演示工具栏。开发者署名直接取自[介绍页首屏署名](../app/frontend/src/components/intro/IntroAuthor.vue)，仅在离线导出时去掉头像、院校行和卡片外框、底色。检查 `developer-zhcn.png` 和 `developer-english.png` 的姓名、角色标签和账号是否对齐。作者变动时同步核对 [Inno 脚本](windows/curio.iss) 中的账号、按钮标题和发布者网址。所有页面共用的星空和波纹以 65% 亮度导出为 `blue-sky.png`，文字和控件单独绘制。调整工作台截图尺寸时同步核对[欢迎页预览比例](windows/welcome.iss)。单独更新这些素材无需重做 macOS 背景。

重新组包后查看中英文欢迎页、开发者署名的链接和键盘焦点。各页背景应保持静止。核对交互窗口宽高为 Inno 基准的 1.275 倍、署名图逻辑高度为 80 像素，并检查底部按钮和预览边界。屏幕空间不足时按工作区限制放大幅度。检查[许可滑块](windows/reader.iss)随滚动和拖动同步，进度条下方不显示功能介绍。验收进度与完成页请用隔离安装环境，避免覆盖已有安装。

### 组包验证

定向单测：`uv run --python 3.12 python -B -m unittest discover -s packaging/tests -v`。验收口径见[三端打包方案](../docs/系统设计/专题设计/三端打包发布方案.md#5-m3-统一打包脚本三端封装与冒烟门禁规格)。

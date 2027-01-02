# Curio 第三方组件与许可声明

Curio 自有代码采用 [GNU AGPLv3](LICENSE.txt)。第三方代码、字体、图形及附带材料保留各自的版权与许可。点击组件名可查看对应版本的发布来源，点击许可名可离线阅读 [license/](license/) 下的全文与附带声明。

| 依赖清单 | 收录记录 | 分类 |
| --- | ---: | --- |
| [前端 pnpm](app/frontend/pnpm-lock.yaml) | 572 | [直接依赖](#前端直接依赖) · [开发工具](#前端开发工具) · [间接及平台依赖](#前端间接及平台依赖) |
| [后端 uv](app/backend/uv.lock) | 69 + 1 项可选恢复工具 | [直接依赖](#后端直接依赖) · [可选恢复工具](#可选恢复工具) · [开发工具](#后端开发工具) · [间接依赖](#后端间接依赖) |
| [桌面 uv](app/desktop/uv.lock) | 21（含共用项） | [桌面客户端及打包工具](#桌面客户端及打包工具) |
| [启动壳 Go](packaging/launcher/go.mod) | 2 | [安装包启动壳](#安装包启动壳) |
| [远程连接 Go](app/remote/go.mod) | 32 | [远程连接与中转站](#远程连接与中转站) |
| [实验 npm](experiments/acp-verify/package-lock.json) | 30 | [ACP 验证实验](#acp-验证实验) |

统计日期为 2026-12-20，语音依赖更新于 2027-01-01。按各锁文件的第三方包和版本计数，另列可选恢复工具 pyrage，排除 Curio 本身。开发、测试、实验和平台专用包也在表内，实际交付内容取决于构建与安装方式。另见[字体与高亮资源](#字体与高亮资源)、[品牌图标](#品牌图标)和[收录方法](#收录方法)。

## 桌面客户端及打包工具

2026-12-27 · Windows 与 macOS 按系统安装。与后端同版的 [pywin32](license/pypi/pywin32.txt)、[packaging](license/pypi/packaging.txt)、[cffi](license/pypi/cffi.txt)、[pycparser](license/pypi/pycparser.txt) 和 [typing-extensions](license/pypi/typing-extensions.txt) 复用下方记录。系统 WebView2 Runtime 和 WKWebView 由平台提供。

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [pywebview](https://pypi.org/project/pywebview/6.2.1/) | 6.2.1 | Roman Sirokov | [BSD-3-Clause](license/pypi/pywebview.txt) |
| [bottle](https://pypi.org/project/bottle/0.13.5/) | 0.13.5 | Marcel Hellkamp | [MIT](license/pypi/bottle.txt) |
| [proxy-tools](https://pypi.org/project/proxy-tools/0.1.0/) | 0.1.0 | Armin Ronacher、Jonathan Tushman | 发布包标注 MIT，未附全文。另保留[上游仓库](https://github.com/jtushman/proxy_tools/blob/master/LICENSE.txt)的 [BSD 声明](license/pypi/proxy-tools.txt) |
| [pythonnet](https://pypi.org/project/pythonnet/3.2.1/) | 3.2.1 | Python.NET contributors | [MIT 与作者名单](license/pypi/pythonnet.txt) |
| [clr-loader](https://pypi.org/project/clr-loader/0.3.1/) | 0.3.1 | Benedikt Reinartz | [MIT](license/pypi/clr-loader.txt) |
| [PyObjC](https://github.com/ronaldoussoren/pyobjc) 的 core、Cocoa、Quartz、Security、UniformTypeIdentifiers、WebKit | 13.1 | Bill Bumgarner、Ronald Oussoren 等 | [MIT 共用声明](license/pypi/pyobjc.txt) |
| [PyInstaller](https://pypi.org/project/pyinstaller/6.22.3/) | 6.22.3 | PyInstaller Development Team 等 | [GPL-2.0-or-later、引导程序例外和组件声明](license/pypi/pyinstaller.txt) |
| [pyinstaller-hooks-contrib](https://pypi.org/project/pyinstaller-hooks-contrib/2026.11/) | 2026.11 | PyInstaller Community Hooks | [GPL-2.0-or-later 与运行时 Apache-2.0](license/pypi/pyinstaller-hooks-contrib.txt) |
| [altgraph](https://pypi.org/project/altgraph/0.17.5/) | 0.17.5 | Istvan Albert、Bob Ippolito、Ronald Oussoren 等 | [MIT](license/pypi/altgraph.txt) |
| [macholib](https://pypi.org/project/macholib/1.16.4/) | 1.16.4 | Bob Ippolito、Ronald Oussoren | [MIT](license/pypi/macholib.txt) |
| [setuptools](https://pypi.org/project/setuptools/84.2.1/) | 84.2.1 | setuptools contributors | [MIT](license/pypi/setuptools.txt) |

## 安装包启动壳

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [Go 运行时及标准库](https://github.com/golang/go) | 1.23+（M2 验证用 1.25.7） | The Go Authors | [BSD-3-Clause](license/go/go.txt) · [PATENTS](license/go/go-patents.txt) |
| [godbus/dbus](https://github.com/godbus/dbus/tree/v5.2.2) | 5.2.2 | Georg Reinke、Google | [BSD-2-Clause](license/go/godbus-dbus.txt) |
| [golang.org/x/sys](https://github.com/golang/sys/tree/v0.35.0) | 0.35.0 | The Go Authors | [BSD-3-Clause](license/go/golang-x-sys.txt) · [PATENTS](license/go/golang-x-sys-patents.txt) |

## 远程连接与中转站

2027-01-02 · 按 [Go 模块](app/remote/go.mod) 的直接依赖和间接依赖列出，涵盖各平台的代理与独立站点。运行时及标准库沿用[启动壳的 Go 许可](#安装包启动壳)。本表仅使用 quic-go 的代码，未打包上游品牌资产。

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [github.com/Microsoft/go-winio](https://pkg.go.dev/github.com/Microsoft/go-winio@v0.6.2) | 0.6.2 | Microsoft | [MIT](license/go/microsoft-go-winio.txt) |
| [github.com/cenkalti/backoff](https://pkg.go.dev/github.com/cenkalti/backoff@v2.2.1+incompatible) | 2.2.1+incompatible | Cenk Altı | [MIT](license/go/cenkalti-backoff.txt) |
| [github.com/coder/websocket](https://pkg.go.dev/github.com/coder/websocket@v1.8.17) | 1.8.17 | Coder | [ISC](license/go/coder-websocket.txt) |
| [github.com/dustin/go-humanize](https://pkg.go.dev/github.com/dustin/go-humanize@v1.0.1) | 1.0.1 | Dustin Sallings | [MIT](license/go/dustin-go-humanize.txt) |
| [github.com/google/uuid](https://pkg.go.dev/github.com/google/uuid@v1.6.0) | 1.6.0 | Google Inc. | [BSD-3-Clause](license/go/google-uuid.txt) |
| [github.com/grandcat/zeroconf](https://pkg.go.dev/github.com/grandcat/zeroconf@v1.0.0) | 1.0.0 | Stefan Smarzly、Oleksandr Lobunets | [MIT](license/go/grandcat-zeroconf.txt) |
| [github.com/mattn/go-isatty](https://pkg.go.dev/github.com/mattn/go-isatty@v0.0.20) | 0.0.20 | Yasuhiro MATSUMOTO | [MIT](license/go/mattn-go-isatty.txt) |
| [github.com/miekg/dns](https://pkg.go.dev/github.com/miekg/dns@v1.1.27) | 1.1.27 | The Go Authors、Miek Gieben、CloudFlare | [BSD-3-Clause 与署名](license/go/miekg-dns.txt) |
| [github.com/ncruces/go-strftime](https://pkg.go.dev/github.com/ncruces/go-strftime@v0.1.9) | 0.1.9 | Nuno Cruces | [MIT](license/go/ncruces-go-strftime.txt) |
| [github.com/pelletier/go-toml/v2](https://pkg.go.dev/github.com/pelletier/go-toml/v2@v2.2.4) | 2.2.4 | Thomas Pelletier | [MIT](license/go/pelletier-go-toml-v2.txt) |
| [github.com/pion/dtls/v3](https://pkg.go.dev/github.com/pion/dtls/v3@v3.1.14) | 3.1.14 | The Pion community | [MIT](license/go/pion-2026.txt) |
| [github.com/pion/ice/v4](https://pkg.go.dev/github.com/pion/ice/v4@v4.4.13) | 4.4.13 | The Pion community | [MIT](license/go/pion-2026.txt) |
| [github.com/pion/logging](https://pkg.go.dev/github.com/pion/logging@v0.2.4) | 0.2.4 | The Pion community | [MIT](license/go/pion-2023.txt) |
| [github.com/pion/mdns/v2](https://pkg.go.dev/github.com/pion/mdns/v2@v2.2.2) | 2.2.2 | The Pion community | [MIT](license/go/pion-2018.txt) |
| [github.com/pion/randutil](https://pkg.go.dev/github.com/pion/randutil@v0.1.0) | 0.1.0 | The Pion community | [MIT](license/go/pion-2020.txt) |
| [github.com/pion/stun/v4](https://pkg.go.dev/github.com/pion/stun/v4@v4.0.1) | 4.0.1 | The Pion community、The Go Authors | [MIT](license/go/pion-2026.txt) · [BSD-3-Clause](license/go/golang-x-sys.txt) |
| [github.com/pion/transport/v5](https://pkg.go.dev/github.com/pion/transport/v5@v5.1.7) | 5.1.7 | The Pion community、The Go Authors | [MIT](license/go/pion-2026.txt) · [BSD-3-Clause](license/go/golang-x-sys.txt) |
| [github.com/pion/turn/v5](https://pkg.go.dev/github.com/pion/turn/v5@v5.1.5) | 5.1.5 | The Pion community | [MIT](license/go/pion-2026.txt) |
| [github.com/quic-go/quic-go](https://pkg.go.dev/github.com/quic-go/quic-go@v0.67.0) | 0.67.0 | the quic-go authors、Google, Inc. | [MIT](license/go/quic-go-quic-go.txt) |
| [github.com/remyoudompheng/bigfft](https://pkg.go.dev/github.com/remyoudompheng/bigfft@v0.0.0-20230129092748-24d4a6f8daec) | 0.0.0-20230129092748-24d4a6f8daec | The Go Authors | [BSD-3-Clause](license/go/remyoudompheng-bigfft.txt) |
| [github.com/wlynxg/anet](https://pkg.go.dev/github.com/wlynxg/anet@v0.0.5) | 0.0.5 | wlynxg | [BSD-3-Clause](license/go/wlynxg-anet.txt) |
| [golang.org/x/crypto](https://pkg.go.dev/golang.org/x/crypto@v0.60.0) | 0.60.0 | The Go Authors | [BSD-3-Clause](license/go/golang-x-sys.txt) · [PATENTS](license/go/golang-x-sys-patents.txt) |
| [golang.org/x/exp](https://pkg.go.dev/golang.org/x/exp@v0.0.0-20250620022241-b7579e27df2b) | 0.0.0-20250620022241-b7579e27df2b | The Go Authors | [BSD-3-Clause](license/go/golang-x-sys.txt) · [PATENTS](license/go/golang-x-sys-patents.txt) |
| [golang.org/x/net](https://pkg.go.dev/golang.org/x/net@v0.64.0) | 0.64.0 | The Go Authors | [BSD-3-Clause](license/go/golang-x-sys.txt) · [PATENTS](license/go/golang-x-sys-patents.txt) |
| [golang.org/x/sys](https://pkg.go.dev/golang.org/x/sys@v0.50.0) | 0.50.0 | The Go Authors | [BSD-3-Clause](license/go/golang-x-sys.txt) · [PATENTS](license/go/golang-x-sys-patents.txt) |
| [golang.org/x/term](https://pkg.go.dev/golang.org/x/term@v0.48.0) | 0.48.0 | The Go Authors | [BSD-3-Clause](license/go/golang-x-sys.txt) · [PATENTS](license/go/golang-x-sys-patents.txt) |
| [golang.org/x/text](https://pkg.go.dev/golang.org/x/text@v0.44.0) | 0.44.0 | The Go Authors | [BSD-3-Clause](license/go/golang-x-sys.txt) · [PATENTS](license/go/golang-x-sys-patents.txt) |
| [golang.org/x/time](https://pkg.go.dev/golang.org/x/time@v0.14.0) | 0.14.0 | The Go Authors | [BSD-3-Clause](license/go/golang-x-sys.txt) · [PATENTS](license/go/golang-x-sys-patents.txt) |
| [modernc.org/libc](https://pkg.go.dev/modernc.org/libc@v1.66.3) | 1.66.3 | The Libc Authors、The Go Authors、Rich Felker 等 | [BSD-3-Clause / MIT 与 musl、netdb 声明](license/go/modernc-libc.txt) |
| [modernc.org/mathutil](https://pkg.go.dev/modernc.org/mathutil@v1.7.1) | 1.7.1 | The mathutil Authors | [BSD-3-Clause 与署名](license/go/modernc-mathutil.txt) |
| [modernc.org/memory](https://pkg.go.dev/modernc.org/memory@v1.11.0) | 1.11.0 | The Memory Authors、The Go Authors、Evan Shaw | [BSD-3-Clause 与署名](license/go/modernc-memory.txt) |
| [modernc.org/sqlite](https://pkg.go.dev/modernc.org/sqlite@v1.38.2) | 1.38.2 | The Sqlite Authors | [BSD-3-Clause 与 SQLite 公有领域声明](license/go/modernc-sqlite.txt) |

## 安装包内嵌运行时

| 组件与来源 | 交付范围 | 许可全文与附带声明 |
| --- | --- | --- |
| [python-build-standalone 20261215](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) 与 CPython 3.12.16 | 三端均带便携解释器、标准库和对应平台原生库；运行时归档与摘要见 [runtimes.json](packaging/runtimes.json) | [构建项目 MPL-2.0](license/runtimes/python-build-standalone.txt) · [CPython PSF-2.0 与历史许可](license/runtimes/cpython.txt) · [对应上游源代码](https://github.com/astral-sh/python-build-standalone/tree/20261215) |
| [Node.js 22.22.2](https://nodejs.org/dist/v22.22.2/) | 三端均只带受审 Node 可执行文件，归档及二进制摘要见 [node_runtime.py](app/backend/src/node_runtime.py) | [MIT 与编译入二进制的第三方声明](license/runtimes/node.txt) |
| [Microsoft Edge WebView2 Evergreen Bootstrapper](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution#deploying-the-evergreen-webview2-runtime) | Windows 安装器内嵌微软原始签名引导程序，缺少 WebView2 Runtime 且获准安装时才运行；便携包沿用系统环境 | [Microsoft Software License Terms](license/runtimes/webview2.txt)（[可核对副本](https://scancode-licensedb.aboutcode.org/ms-edge-webview2.html)）。WebView2 包含 [Microsoft Defender SmartScreen](https://learn.microsoft.com/en-us/microsoft-edge/privacy-whitepaper#smartscreen)，按 [Microsoft 隐私声明](https://aka.ms/privacy)收集并发送相关信息。 |
| [Inno Setup 6](https://github.com/jrsoftware/issrc/tree/is-6_7_3) 与 [简体中文翻译](https://github.com/kira-96/Inno-Setup-Chinese-Simplified-Translation) | Windows 安装器及其语言资源 | [Inno Setup 许可](license/runtimes/inno-setup.txt) · [翻译 MIT 许可](license/runtimes/chinese-translation-license.txt) |
| [AppImage type2-runtime 20251108](https://github.com/AppImage/type2-runtime/tree/20251108) | Linux AppImage 可执行入口，GitHub Release 使用已校验的 x86_64 运行时 | [MIT 与静态链接库声明](license/runtimes/appimage-type2-runtime.txt) · [对应上游源码和构建说明](https://github.com/AppImage/type2-runtime/blob/20251108/BUILD.md) |

## 按需安装的语音模型

[SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) 由 FunAudioLLM 团队提供，使用 [sherpa-onnx 转换的 INT8 权重和词表](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17)，见模型卡的 FunASR Model License v1.1 及特别说明。[Silero VAD v5.1.2](https://github.com/snakers4/silero-vad/tree/v5.1.2) 由 Silero Team 提供，见 [MIT 许可](https://github.com/snakers4/silero-vad/blob/v5.1.2/LICENSE)。模型由管理员另行下载，仓库仅包含[来源和校验值](app/backend/src/speech/models.py)。

## 字体与高亮资源

| 来源与用途 | 版权或署名 | 许可全文 |
| --- | --- | --- |
| [Geist 1.800](https://github.com/google/fonts/tree/main/ofl/geist) 桌面界面与数字，完整可变 WOFF2 | © 2024 The Geist Project Authors | [SIL OFL 1.1](license/assets/Geist-OFL.txt) |
| [Noto Sans SC 2.004-H2](https://github.com/google/fonts/tree/main/ofl/notosanssc) 桌面中文，完整可变 WOFF2 | © 2014–2021 Adobe，保留名称 Source | [SIL OFL 1.1](license/assets/NotoSansSC-OFL.txt) |
| [JetBrains Mono 2.211](https://github.com/google/fonts/tree/main/ofl/jetbrainsmono) 桌面代码与终端，完整可变 WOFF2 | © 2020 The JetBrains Mono Project Authors | [SIL OFL 1.1](license/assets/JetBrainsMono-OFL.txt) |
| [KaTeX 0.16.47](https://www.npmjs.com/package/katex/v/0.16.47) 的 20 款字体与衍生 SVG 字形 | Design Science, Inc.、Khan Academy，保留字体名称见原文 | [SIL OFL 1.1 及字体内嵌声明](license/assets/katex-fonts.txt) |
| [Resource Han Rounded CN v0.990](https://github.com/CyanoHao/Resource-Han-Rounded/releases/tag/v0.990) 的首页问句 WOFF2 字符子集 | Cyano Hao、Adobe | [SIL OFL 1.1](app/frontend/public/resource-han-rounded-OFL.txt) |
| [Noto Sans SC](https://github.com/google/fonts/tree/main/ofl/notosanssc) 的首页邀请语 WOFF2 字符子集 | Adobe | [SIL OFL 1.1](app/frontend/public/notosanssc-OFL.txt) |
| [tm-grammars 1.31.0](https://www.npmjs.com/package/tm-grammars/v/1.31.0) 的 TypeScript、JavaScript、Python、Shell、JSON、HTML、CSS、SQL、Rust、Go 和 Markdown | Microsoft Corporation | [MIT 与来源](license/assets/tm-grammars.txt) |
| [TextMate YAML](https://github.com/textmate/yaml.tmbundle/blob/e54ceae3b719506dba7e481a77cea4a8b576ae46/README.mdown#license) | TextMate YAML 项目（来源） | [TextMate 授权及例外](license/assets/tm-grammars.txt) |
| [tm-themes 1.12.0](https://www.npmjs.com/package/tm-themes/v/1.12.0) 的 Vitesse Light、GitHub Light / Dark / Dark Dimmed、Everforest Light / Dark、Kanagawa Lotus / Wave | Anthony Fu、Primer、sainnhe、Pierre-Alain Castella | [各主题 MIT 声明](license/assets/tm-themes.txt) |

语法和主题按 [Curio 的导入列表](app/frontend/src/engine/markdown.ts)及 [Shiki 3.23.0 的锁文件](https://github.com/shikijs/shiki/blob/v3.23.0/pnpm-lock.yaml)核对。上游 NOTICE 将同一来源的多个文件合并列出，这里保留相关条目的完整文件列表和条款。

## 品牌图标

[HarnessIcon.vue](app/frontend/src/components/modals/HarnessIcon.vue) 与侧栏复用 [Harness 图标](app/frontend/src/assets/icons/harness)。[模型图标](app/frontend/src/assets/icons/models)独立保存，逐项来源和修改见 [sources.json](app/frontend/src/assets/icons/models/sources.json)，主要来自 [LobeHub Icons 1.107.0](https://github.com/lobehub/lobe-icons)（[MIT](license/assets/lobehub-icons.txt)）。部分标志取自 [Models.dev](https://github.com/anomalyco/models.dev)（[MIT](license/assets/models-dev.txt)）、OpenRouter 图标目录以及 QuiverAI、Paper Instruments、OpenBMB 官网。单色素材按主题适配前景色。默认方块由 Curio 绘制。下列代码仓库许可证仅供核对项目来源，不代表品牌方授权使用商标，也不表示合作或背书。

[API Key 提供商图标](app/frontend/src/assets/icons/providers)单独保存，复用品牌时复制本地模型或 Harness 素材，新增图标来自官方站点、LobeHub Icons 或 Models.dev。自定义服务的插头来自 [Lucide](license/npm/lucide-vue-next.txt)。逐项来源、主题版本和修改见[提供商素材清单](app/frontend/src/assets/icons/providers/sources.json)。

| 标识 | 来源或权利方 | 核对依据 |
| --- | --- | --- |
| Codex | [Devicons 彩色云形图标](https://devicons.io/devicons/icons/codex-icon.svg)，第三方整理。Curio 将深色版本的终端符号填充为白色 | [MIT](license/assets/devicons.txt) · [OpenAI 品牌指南](https://openai.com/brand/) |
| OpenCode | [OpenCode](https://opencode.ai/brand) | [代码仓库](https://github.com/anomalyco/opencode) · [MIT](license/assets/opencode.txt) |
| Antigravity | [Google 官方图标](https://antigravity.google/favicon.svg) · [全彩素材](https://antigravity.google/press/) | [Google 品牌指南](https://about.google/brand-resource-center/guidance/) |
| DeepSeek Harness | [DeepSeek 官方源码](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/web/public/favicon.svg) · [官网 Harness 标签图标](https://deepseek.com/harness/favicon.svg) | [仓库 MIT](license/assets/deepseek-harness.txt) |
| [四款 Harness 单色图标](app/frontend/src/assets/icons/harness/mono) | [LobeHub Icons 1.107.0](https://www.npmjs.com/package/@lobehub/icons-static-svg/v/1.107.0) 的 Codex、OpenCode、Antigravity 和 DeepSeek 原始 SVG | [MIT](license/assets/lobehub-icons.txt) |
| [南京航空航天大学校徽](app/frontend/src/assets/icons/providers/nuaa.svg) | [南京航空航天大学官方校标素材](https://vi.nuaa.edu.cn/2020/0618/c12488a204768/page.htm)中的「南航VI-04标志及释义」AI 文件。Curio 提取蓝色校徽路径，略加线宽并加白色圆角底 | [南航视觉形象识别系统使用规范](https://vi.nuaa.edu.cn/2020/0619/c12488a205427/page.htm) |

[介绍页页眉](app/frontend/src/components/intro/shared/IntroContent.vue)使用 GitHub, Inc. 的[白色 Invertocat](app/frontend/src/components/intro/github-invertocat-white.svg)链接至项目仓库。原始 SVG 来自 [GitHub 官方品牌包](https://brand.github.com/GitHub_Logos.zip)中的 `GitHub_Invertocat_White.svg`，见 [GitHub 标志使用指南](https://brand.github.com/foundations/logo)。

[介绍页下载区](app/frontend/src/components/intro/shared/content.ts)使用 [Simple Icons 11.15.0](https://github.com/simple-icons/simple-icons/tree/11.15.0/icons) 的 Linux、Windows 11 与 Apple 图标，见 [CC0-1.0](license/assets/simple-icons.txt) 和 [图标使用说明](https://github.com/simple-icons/simple-icons/blob/11.15.0/DISCLAIMER.md)。

图标的单色改绘和再分发权限仍需按品牌方规则核实。仓库未收录独立的品牌授权书。

## 收录方法

- 优先保留对应版本发布包内的 LICENSE、LICENCE、COPYING、NOTICE 及相关源文件声明。版权列为简写，标注“作者”的信息来自包元数据，“未单列”表示没有提取到独立的权利人署名。原文保留上游署名，不以维护者替代权利人。
- 同一文件内以分隔行区分多个上游文本。仅统一换行、行尾空白等排版。相同文本共用一份副本，跨组件共用的文件名以内容的 SHA-256 前十位区分。许可栏中的 OR 表示上游允许选择，斜线分列不同部分的条款。
- 发布包未附单独文件时，使用源码头、README 或上游仓库文本，包括 [Vue 2](https://github.com/vuejs/vue/blob/v2.7.16/LICENSE)、[Vue Devtools](https://github.com/vuejs/vue-devtools/blob/v6.6.4/LICENSE)、[boolbase](https://github.com/fb55/boolbase/blob/master/LICENSE) 和 [saxes](https://github.com/lddubeau/saxes/blob/v6.0.0/LICENSE)。de-indent、keyv、natural-compare、stackback 按包声明补入 [MIT 正文](https://spdx.org/licenses/MIT.html)，保留可查署名。@humanfs/types 使用 [Apache 2.0 全文](https://www.apache.org/licenses/LICENSE-2.0.txt)。
- esbuild、Rollup、Tailwind Oxide、Lightning CSS 及 Codex 的平台包沿用对应版本的项目许可。另收录 [Codex 0.177.4](https://github.com/openai/codex/tree/rust-v0.177.4) 的 [Linux x64 语音库声明与许可](license/assets/codex-voice.txt)。pywin32 的文本取自 312 版 Windows x64 wheel 和 [ISAPI 说明](https://github.com/mhammond/pywin32/blob/b312/isapi/README.txt)。
- 此清单覆盖依赖锁定记录及上述素材。单独安装的外部程序、操作系统组件和用户自行配置的服务遵循各自条款。分发构建包时应随附适用的许可与声明，另行核对目标平台原生库、安装程序及对应源码要求。更新依赖时同步核对版本、署名、附带声明和本地链接。

## 前端直接依赖

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [@tanstack/vue-virtual](https://www.npmjs.com/package/@tanstack/vue-virtual/v/3.13.60) | 3.13.60 | 2021-present Tanner Linsley | [MIT](license/shared/MIT-a405ee70c6.txt) |
| [@xterm/addon-fit](https://www.npmjs.com/package/@xterm/addon-fit/v/0.11.0) | 0.11.0 | 2019 The xterm.js authors | [MIT](license/npm/xterm--addon-fit.txt) |
| [@xterm/xterm](https://www.npmjs.com/package/@xterm/xterm/v/6.0.0) | 6.0.0 | The xterm.js authors、SourceLair、Christopher Jeffrey | [MIT](license/npm/xterm--xterm.txt) |
| [axios](https://www.npmjs.com/package/axios/v/1.22.0) | 1.22.0 | 2014-present Matt Zabriskie & Collaborators | [MIT](license/npm/axios.txt) |
| [class-variance-authority](https://www.npmjs.com/package/class-variance-authority/v/0.7.1) | 0.7.1 | 2022 Joe Bell | [Apache-2.0](license/npm/class-variance-authority.txt) |
| [clsx](https://www.npmjs.com/package/clsx/v/2.1.1) | 2.1.1 | Luke Edwards | [MIT](license/npm/clsx.txt) |
| [dompurify](https://www.npmjs.com/package/dompurify/v/3.5.1) | 3.5.1 | Cure53 and other contributors | [MPL-2.0 OR Apache-2.0](license/npm/dompurify.txt) |
| [katex](https://www.npmjs.com/package/katex/v/0.16.47) | 0.16.47 | 2013-2020 Khan Academy and other contributors | [MIT](license/npm/katex.txt) |
| [lucide-vue-next](https://www.npmjs.com/package/lucide-vue-next/v/0.479.0) | 0.479.0 | Lucide Contributors 与 Cole Bemis（Feather） | [ISC / MIT](license/npm/lucide-vue-next.txt) |
| [markdown-it](https://www.npmjs.com/package/markdown-it/v/14.3.3) | 14.3.3 | 2014 Vitaly Puzrin, Alex Kocharin | [MIT](license/npm/markdown-it.txt) |
| [mermaid](https://www.npmjs.com/package/mermaid/v/11.17.2) | 11.17.2 | 2014 - 2022 Knut Sveidqvist | [MIT](license/npm/mermaid.txt) |
| [pinia](https://www.npmjs.com/package/pinia/v/3.0.4) | 3.0.4 | 2019-present Eduardo San Martin Morote | [MIT](license/shared/MIT-91a2845c4d.txt) |
| [reka-ui](https://www.npmjs.com/package/reka-ui/v/2.12.0) | 2.12.0 | 2023 UnoVue · 含 vercel-labs/ui 声明 | [MIT / Apache-2.0](license/npm/reka-ui.txt) |
| [shiki](https://www.npmjs.com/package/shiki/v/3.23.0) | 3.23.0 | 2021 Pine Wu / 2023 Anthony Fu | [MIT](license/shared/MIT-7a9d8d0103.txt) |
| [tailwind-merge](https://www.npmjs.com/package/tailwind-merge/v/3.7.3) | 3.7.3 | 2021 Dany Castillo | [MIT](license/npm/tailwind-merge.txt) |
| [vue-router](https://www.npmjs.com/package/vue-router/v/4.6.5) | 4.6.5 | 2019-present Eduardo San Martin Morote | [MIT](license/shared/MIT-91a2845c4d.txt) |
| [vue](https://www.npmjs.com/package/vue/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |

## 后端直接依赖

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [agent-client-protocol](https://pypi.org/project/agent-client-protocol/1.1.0/) | 1.1.0 | 作者 Chojan Shang、Frost Ming | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [aiosqlite](https://pypi.org/project/aiosqlite/0.22.1/) | 0.22.1 | 2022 Amethyst Reese | [MIT](license/pypi/aiosqlite.txt) |
| [alembic](https://pypi.org/project/alembic/1.20.1/) | 1.20.1 | 2009-2026 Michael Bayer | [MIT](license/pypi/alembic.txt) |
| [anyio](https://pypi.org/project/anyio/4.16.0/) | 4.16.0 | 2018 Alex Grönholm | [MIT](license/pypi/anyio.txt) |
| [argon2-cffi](https://pypi.org/project/argon2-cffi/25.1.0/) | 25.1.0 | 2015 Hynek Schlawack and the argon2-cffi contributors | [MIT](license/pypi/argon2-cffi.txt) |
| [certifi](https://pypi.org/project/certifi/2026.11.20/) | 2026.11.20 | Mozilla CA 根证书集（来源） | [MPL-2.0](license/pypi/certifi.txt) |
| [cryptography](https://pypi.org/project/cryptography/51.0.1/) | 51.0.1 | Individual contributors | [Apache-2.0 OR BSD-3-Clause](license/pypi/cryptography.txt) |
| [fastapi](https://pypi.org/project/fastapi/0.168.0/) | 0.168.0 | 2018 Sebastián Ramírez | [MIT](license/pypi/fastapi.txt) |
| [h11](https://pypi.org/project/h11/0.16.0/) | 0.16.0 | 2016 Nathaniel J. Smith and other contributors | [MIT](license/pypi/h11.txt) |
| [httpx](https://pypi.org/project/httpx/0.29.0/) | 0.29.0 | 2019, Encode OSS Ltd | [BSD-3-Clause](license/pypi/httpx.txt) |
| [itsdangerous](https://pypi.org/project/itsdangerous/2.2.0/) | 2.2.0 | 2011 Pallets | [BSD-3-Clause](license/pypi/itsdangerous.txt) |
| [markdown-it-py](https://pypi.org/project/markdown-it-py/4.3.0/) | 4.3.0 | 2020 ExecutableBookProject | [MIT](license/pypi/markdown-it-py.txt) |
| [numpy](https://pypi.org/project/numpy/2.5.5/) | 2.5.5 | 2005–2025 NumPy Developers | [BSD-3-Clause 与 Linux x64 wheel 附带声明](license/pypi/numpy.txt) |
| [openpyxl](https://pypi.org/project/openpyxl/3.1.5/) | 3.1.5 | 2010 openpyxl | [MIT](license/pypi/openpyxl.txt) |
| [packaging](https://pypi.org/project/packaging/26.4/) | 26.4 | Donald Stufft and individual contributors | [Apache-2.0 OR BSD-2-Clause](license/pypi/packaging.txt) |
| [pillow](https://pypi.org/project/pillow/13.0.0/) | 13.0.0 | Secret Labs AB、Fredrik Lundh、Jeffrey “Alex” Clark 及贡献者 | [MIT-CMU](license/pypi/pillow.txt) |
| [platformdirs](https://pypi.org/project/platformdirs/4.14.10/) | 4.14.10 | 2010-202x The platformdirs developers | [MIT](license/pypi/platformdirs.txt) |
| [pydantic-settings](https://pypi.org/project/pydantic-settings/2.16.4/) | 2.16.4 | 2022 Samuel Colvin and other contributors | [MIT](license/pypi/pydantic-settings.txt) |
| [pydantic](https://pypi.org/project/pydantic/2.14.4/) | 2.14.4 | 2017 to present Pydantic Services Inc. and individual contributors | [MIT](license/pypi/pydantic.txt) |
| [python-docx](https://pypi.org/project/python-docx/1.2.0/) | 1.2.0 | 2013 Steve Canny | [MIT](license/shared/MIT-7652f271e4.txt) |
| [python-pptx](https://pypi.org/project/python-pptx/1.0.2/) | 1.0.2 | 2013 Steve Canny | [MIT](license/shared/MIT-7652f271e4.txt) |
| [pywin32](https://pypi.org/project/pywin32/312/) | 312 | Greg Stein、Mark Hammond 等，按子组件列示 | [PSF / BSD / MIT / LGPL-2.1 等](license/pypi/pywin32.txt) |
| [pyyaml](https://pypi.org/project/pyyaml/6.0.4/) | 6.0.4 | 2017-2021 Ingy döt Net / 2006-2016 Kirill Simonov | [MIT](license/pypi/pyyaml.txt) |
| [ruopus](https://pypi.org/project/ruopus/0.2.0/) | 0.2.0 | 2025- Jack Geraghty | [MIT](license/pypi/ruopus.txt) |
| [sherpa-onnx](https://pypi.org/project/sherpa-onnx/2.0.4/) | 2.0.4 | The sherpa-onnx development team | [Apache-2.0](license/pypi/sherpa-onnx.txt) |
| [sqlalchemy](https://pypi.org/project/sqlalchemy/2.1.10/) | 2.1.10 | 2005–2026 SQLAlchemy authors and contributors | [MIT](license/pypi/sqlalchemy.txt) |
| [uvicorn](https://pypi.org/project/uvicorn/0.56.0/) | 0.56.0 | 2017-present, Encode OSS Ltd | [BSD-3-Clause](license/pypi/uvicorn.txt) |
| [zstandard](https://pypi.org/project/zstandard/0.26.0/) | 0.26.0 | 2016, Gregory Szorc | [BSD-3-Clause](license/pypi/zstandard.txt) |

## ACP 验证实验

[实验目录](experiments/acp-verify/README.md)的 [Python 要求](experiments/acp-verify/requirements.txt)为 `agent-client-protocol>=1.1.0,<2`，本表采用[后端锁定的 1.1.0](license/shared/Apache-2.0-c71d239df9.txt)作为参考。下列 npm 项含 Codex 的平台别名，来源链接指向实际发布包。

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [@agentclientprotocol/codex-acp](https://www.npmjs.com/package/@agentclientprotocol/codex-acp/v/2.14.1) | 2.14.1 | 2025 JetBrains s.r.o | [Apache-2.0](license/npm/agentclientprotocol--codex-acp.txt) |
| [@agentclientprotocol/sdk](https://www.npmjs.com/package/@agentclientprotocol/sdk/v/2.14.0) | 2.14.0 | 2025 Zed Industries, Inc. and contributors | [Apache-2.0](license/npm/agentclientprotocol--sdk.txt) |
| [@openai/codex-darwin-arm64](https://www.npmjs.com/package/@openai/codex/v/0.177.4-darwin-arm64) | 0.177.4-darwin-arm64 | 2025 OpenAI · Ratatui 详见原文 | [Apache-2.0](license/npm/openai--codex.txt) |
| [@openai/codex-darwin-x64](https://www.npmjs.com/package/@openai/codex/v/0.177.4-darwin-x64) | 0.177.4-darwin-x64 | 2025 OpenAI · Ratatui 详见原文 | [Apache-2.0](license/npm/openai--codex.txt) |
| [@openai/codex-linux-arm64](https://www.npmjs.com/package/@openai/codex/v/0.177.4-linux-arm64) | 0.177.4-linux-arm64 | 2025 OpenAI · Ratatui 详见原文 | [Apache-2.0](license/npm/openai--codex.txt) |
| [@openai/codex-linux-x64](https://www.npmjs.com/package/@openai/codex/v/0.177.4-linux-x64) | 0.177.4-linux-x64 | 2025 OpenAI · Ratatui 详见原文 | [Apache-2.0](license/npm/openai--codex.txt) |
| [@openai/codex-win32-arm64](https://www.npmjs.com/package/@openai/codex/v/0.177.4-win32-arm64) | 0.177.4-win32-arm64 | 2025 OpenAI · Ratatui 详见原文 | [Apache-2.0](license/npm/openai--codex.txt) |
| [@openai/codex-win32-x64](https://www.npmjs.com/package/@openai/codex/v/0.177.4-win32-x64) | 0.177.4-win32-x64 | 2025 OpenAI · Ratatui 详见原文 | [Apache-2.0](license/npm/openai--codex.txt) |
| [@openai/codex](https://www.npmjs.com/package/@openai/codex/v/0.177.4) | 0.177.4 | 2025 OpenAI · Ratatui 详见原文 | [Apache-2.0](license/npm/openai--codex.txt) |
| [bundle-name](https://www.npmjs.com/package/bundle-name/v/4.1.1) | 4.1.1 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [cross-spawn](https://www.npmjs.com/package/cross-spawn/v/7.1.2) | 7.1.2 | 2018 Made With MOXY Lda | [MIT](license/npm/cross-spawn.txt) |
| [default-browser-id](https://www.npmjs.com/package/default-browser-id/v/5.0.1) | 5.0.1 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [default-browser](https://www.npmjs.com/package/default-browser/v/5.5.1) | 5.5.1 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [define-lazy-prop](https://www.npmjs.com/package/define-lazy-prop/v/3.0.0) | 3.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [diff](https://www.npmjs.com/package/diff/v/9.0.0) | 9.0.0 | 2009-2015, Kevin Decker | [BSD-3-Clause](license/npm/diff.txt) |
| [is-docker](https://www.npmjs.com/package/is-docker/v/3.0.0) | 3.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [is-in-ssh](https://www.npmjs.com/package/is-in-ssh/v/1.0.0) | 1.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [is-inside-container](https://www.npmjs.com/package/is-inside-container/v/1.0.0) | 1.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [is-wsl](https://www.npmjs.com/package/is-wsl/v/3.1.1) | 3.1.1 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [isexe](https://www.npmjs.com/package/isexe/v/2.0.0) | 2.0.0 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [open](https://www.npmjs.com/package/open/v/11.0.4) | 11.0.4 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [path-key](https://www.npmjs.com/package/path-key/v/3.1.1) | 3.1.1 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [powershell-utils](https://www.npmjs.com/package/powershell-utils/v/0.2.1) | 0.2.1 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [run-applescript](https://www.npmjs.com/package/run-applescript/v/7.1.0) | 7.1.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [shebang-command](https://www.npmjs.com/package/shebang-command/v/2.0.0) | 2.0.0 | Kevin Mårtensson (github.com/kevva) | [MIT](license/npm/shebang-command.txt) |
| [shebang-regex](https://www.npmjs.com/package/shebang-regex/v/3.0.0) | 3.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [vscode-jsonrpc](https://www.npmjs.com/package/vscode-jsonrpc/v/9.0.3) | 9.0.3 | Microsoft Corporation | [MIT](license/npm/vscode-jsonrpc.txt) |
| [which](https://www.npmjs.com/package/which/v/2.0.2) | 2.0.2 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [wsl-utils](https://www.npmjs.com/package/wsl-utils/v/1.0.1) | 1.0.1 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [zod](https://www.npmjs.com/package/zod/v/4.6.7) | 4.6.7 | 2025 Colin McDonnell | [MIT](license/npm/zod.txt) |

## 可选恢复工具

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [pyrage](https://pypi.org/project/pyrage/1.4.0/) | 1.4.0 | 2022 William Woodruff | [MIT](license/pypi/pyrage.txt) |

## 后端开发工具

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [httpx2](https://pypi.org/project/httpx2/2.18.1/) | 2.18.1 | Pydantic Services Inc.、贡献者及 Encode OSS Ltd | [BSD-3-Clause](license/shared/BSD-3-Clause-7e7d6dbaf7.txt) |
| [pyright](https://pypi.org/project/pyright/1.1.414/) | 1.1.414 | Robert Craigie、Microsoft Corporation 等 | [MIT / Apache-2.0](license/pypi/pyright.txt) |
| [pytest-asyncio](https://pypi.org/project/pytest-asyncio/1.5.0/) | 1.5.0 | 作者 Tin Tvrtković | [Apache-2.0](license/pypi/pytest-asyncio.txt) |
| [pytest](https://pypi.org/project/pytest/9.2.0/) | 9.2.0 | 2004 Holger Krekel and others | [MIT](license/pypi/pytest.txt) |
| [ruff](https://pypi.org/project/ruff/0.17.7/) | 0.17.7 | 2022 Charles Marsh / 2025-2026 Astral Software Inc. / 2026 OpenAI | [MIT](license/pypi/ruff.txt) |

## 后端间接依赖

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [annotated-doc](https://pypi.org/project/annotated-doc/0.0.7/) | 0.0.7 | 2025 Sebastián Ramírez | [MIT](license/pypi/annotated-doc.txt) |
| [annotated-types](https://pypi.org/project/annotated-types/0.8.0/) | 0.8.0 | 2022 the contributors | [MIT](license/pypi/annotated-types.txt) |
| [argon2-cffi-bindings](https://pypi.org/project/argon2-cffi-bindings/26.2.0/) | 26.2.0 | 2021 Hynek Schlawack and the argon2-cffi-bindings contributors | [MIT](license/pypi/argon2-cffi-bindings.txt) |
| [cffi](https://pypi.org/project/cffi/2.1.1/) | 2.1.1 | 未单列 | [MIT-0](license/pypi/cffi.txt) |
| [click](https://pypi.org/project/click/8.5.1/) | 8.5.1 | 2014 Pallets | [BSD-3-Clause](license/pypi/click.txt) |
| [colorama](https://pypi.org/project/colorama/0.4.6/) | 0.4.6 | 2010 Jonathan Hartley | [BSD-3-Clause](license/pypi/colorama.txt) |
| [et-xmlfile](https://pypi.org/project/et-xmlfile/2.0.0/) | 2.0.0 | 2010 openpyxl · Python Software Foundation | [MIT / PSF](license/pypi/et-xmlfile.txt) |
| [greenlet](https://pypi.org/project/greenlet/3.5.6/) | 3.5.6 | Armin Rigo, Christian Tismer and contributors | [MIT AND PSF-2.0](license/pypi/greenlet.txt) |
| [httpcore2](https://pypi.org/project/httpcore2/2.18.1/) | 2.18.1 | Pydantic Services Inc.、贡献者及 Encode OSS Ltd | [BSD-3-Clause](license/pypi/httpcore2.txt) |
| [httpcore](https://pypi.org/project/httpcore/1.0.9/) | 1.0.9 | 2020, Encode OSS Ltd | [BSD-3-Clause](license/pypi/httpcore.txt) |
| [httptools](https://pypi.org/project/httptools/0.9.0/) | 0.9.0 | 2015 MagicStack Inc | [MIT](license/pypi/httptools.txt) |
| [httpx2-jsfetch](https://pypi.org/project/httpx2-jsfetch/1.0/) | 1.0 | Pydantic Services Inc.、贡献者及 Encode OSS Ltd | [BSD-3-Clause](license/shared/BSD-3-Clause-7e7d6dbaf7.txt) |
| [idna](https://pypi.org/project/idna/3.22/) | 3.22 | 2013-2026, Kim Davies and contributors | [BSD-3-Clause](license/pypi/idna.txt) |
| [iniconfig](https://pypi.org/project/iniconfig/2.3.1/) | 2.3.1 | 2010 - 2023 Holger Krekel and others | [MIT](license/pypi/iniconfig.txt) |
| [linkify-it-py](https://pypi.org/project/linkify-it-py/2.2.1/) | 2.2.1 | 2020 tsutsu3 | [MIT](license/pypi/linkify-it-py.txt) |
| [lxml](https://pypi.org/project/lxml/6.2.1/) | 6.2.1 | 2004 Infrae | [BSD-3-Clause](license/pypi/lxml.txt) |
| [mako](https://pypi.org/project/mako/1.4.3/) | 1.4.3 | 2006-2026 the Mako authors and contributors | [MIT](license/pypi/mako.txt) |
| [markupsafe](https://pypi.org/project/markupsafe/3.0.4/) | 3.0.4 | 2010 Pallets | [BSD-3-Clause](license/pypi/markupsafe.txt) |
| [maturin](https://pypi.org/project/maturin/1.17.3/) | 1.17.3 | 2018 konstin | [MIT](license/pypi/maturin.txt) |
| [mdurl](https://pypi.org/project/mdurl/0.1.2/) | 0.1.2 | 2015 Vitaly Puzrin, Alex Kocharin. / 2021 Taneli Hukkinen | [MIT](license/pypi/mdurl-0.1.2.txt) |
| [nodeenv](https://pypi.org/project/nodeenv/1.12.0/) | 1.12.0 | 2011, Eugene Kalinin | [BSD-3-Clause](license/pypi/nodeenv.txt) |
| [opentelemetry-api](https://pypi.org/project/opentelemetry-api/1.46.1/) | 1.46.1 | 作者 OpenTelemetry Authors | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [pluggy](https://pypi.org/project/pluggy/1.7.0/) | 1.7.0 | 2015 holger krekel (rather uses bitbucket/hpk42) | [MIT](license/pypi/pluggy.txt) |
| [pycparser](https://pypi.org/project/pycparser/3.12/) | 3.12 | 2008-2027, Eli Bendersky | [BSD-3-Clause](license/pypi/pycparser.txt) |
| [pydantic-core](https://pypi.org/project/pydantic-core/2.50.5/) | 2.50.5 | 2022 Samuel Colvin | [MIT](license/pypi/pydantic-core.txt) |
| [pygments](https://pypi.org/project/pygments/2.21.0/) | 2.21.0 | 2006–2022 Pygments authors | [BSD-2-Clause](license/pypi/pygments.txt) |
| [python-dotenv](https://pypi.org/project/python-dotenv/1.2.4/) | 1.2.4 | Saurabh Kumar、Ted Tieken、Jacob Kaplan-Moss | [BSD-3-Clause](license/pypi/python-dotenv.txt) |
| [sherpa-onnx-core](https://pypi.org/project/sherpa-onnx-core/2.0.4/) | 2.0.4 | The sherpa-onnx development team | [Apache-2.0](license/pypi/sherpa-onnx.txt) |
| [starlette](https://pypi.org/project/starlette/1.10.0/) | 1.10.0 | 2018, Encode OSS Ltd | [BSD-3-Clause](license/pypi/starlette.txt) |
| [truststore](https://pypi.org/project/truststore/0.10.5/) | 0.10.5 | 2022 Seth Michael Larson | [MIT](license/pypi/truststore.txt) |
| [typing-extensions](https://pypi.org/project/typing-extensions/4.16.0/) | 4.16.0 | Python Software Foundation 等 | [PSF-2.0](license/pypi/typing-extensions.txt) |
| [typing-inspection](https://pypi.org/project/typing-inspection/0.4.5/) | 0.4.5 | Pydantic Services Inc. 2025 to present | [MIT](license/pypi/typing-inspection.txt) |
| [uvloop](https://pypi.org/project/uvloop/0.24.0/) | 0.24.0 | 2016-present the uvloop authors and contributors | [MIT OR Apache-2.0](license/pypi/uvloop.txt) |
| [watchfiles](https://pypi.org/project/watchfiles/1.3.0/) | 1.3.0 | 2017 to present Samuel Colvin | [MIT](license/pypi/watchfiles.txt) |
| [websockets](https://pypi.org/project/websockets/17.4/) | 17.4 | Aymeric Augustin and contributors | [BSD-3-Clause](license/pypi/websockets.txt) |
| [xlsxwriter](https://pypi.org/project/xlsxwriter/3.3.6/) | 3.3.6 | 2013-2026, John McNamara | [BSD-2-Clause](license/pypi/xlsxwriter.txt) |

## 前端开发工具

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [@eslint/js](https://www.npmjs.com/package/@eslint/js/v/9.39.5) | 9.39.5 | OpenJS Foundation and other contributors | [MIT](license/shared/MIT-3b6be04f86.txt) |
| [@tailwindcss/vite](https://www.npmjs.com/package/@tailwindcss/vite/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@types/dompurify](https://www.npmjs.com/package/@types/dompurify/v/3.2.0) | 3.2.0 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/katex](https://www.npmjs.com/package/@types/katex/v/0.16.8) | 0.16.8 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/markdown-it](https://www.npmjs.com/package/@types/markdown-it/v/14.2.0) | 14.2.0 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/node](https://www.npmjs.com/package/@types/node/v/22.20.8) | 22.20.8 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@vitejs/plugin-vue](https://www.npmjs.com/package/@vitejs/plugin-vue/v/5.2.4) | 5.2.4 | 2019-present, Yuxi (Evan) You and Vite contributors | [MIT](license/npm/vitejs--plugin-vue.txt) |
| [@vue/test-utils](https://www.npmjs.com/package/@vue/test-utils/v/2.6.0) | 2.6.0 | 2021-present vuejs | [MIT](license/npm/vue--test-utils.txt) |
| [eslint-config-prettier](https://www.npmjs.com/package/eslint-config-prettier/v/10.2.0) | 10.2.0 | 2017, 2018, 2019, 2020, 2021, 2022, 2023 Simon Lydell and contributors | [MIT](license/npm/eslint-config-prettier.txt) |
| [eslint-plugin-vue](https://www.npmjs.com/package/eslint-plugin-vue/v/9.33.0) | 9.33.0 | 2017 Toru Nagashima | [MIT](license/npm/eslint-plugin-vue.txt) |
| [eslint](https://www.npmjs.com/package/eslint/v/9.39.5) | 9.39.5 | OpenJS Foundation and other contributors | [MIT](license/shared/MIT-3b6be04f86.txt) |
| [globals](https://www.npmjs.com/package/globals/v/16.5.0) | 16.5.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [jsdom](https://www.npmjs.com/package/jsdom/v/26.1.0) | 26.1.0 | 2010 Elijah Insua | [MIT](license/npm/jsdom.txt) |
| [prettier](https://www.npmjs.com/package/prettier/v/3.10.2) | 3.10.2 | James Long and contributors | [MIT](license/npm/prettier.txt) |
| [tailwindcss](https://www.npmjs.com/package/tailwindcss/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [typescript-eslint](https://www.npmjs.com/package/typescript-eslint/v/8.75.0) | 8.75.0 | 2019 typescript-eslint and other contributors | [MIT](license/shared/MIT-2eb5c7a0bb.txt) |
| [typescript](https://www.npmjs.com/package/typescript/v/5.7.3) | 5.7.3 | Microsoft · 第三方声明见原文 | [Apache-2.0](license/npm/typescript.txt) |
| [vite](https://www.npmjs.com/package/vite/v/6.4.6) | 6.4.6 | 2019-present, VoidZero Inc. and Vite contributors | [MIT](license/npm/vite.txt) |
| [vitest](https://www.npmjs.com/package/vitest/v/3.2.7) | 3.2.7 | 2021-Present Vitest Team | [MIT](license/npm/vitest.txt) |
| [vue-tsc](https://www.npmjs.com/package/vue-tsc/v/2.2.12) | 2.2.12 | 2021-present Johnson Chu | [MIT](license/shared/MIT-a56351045b.txt) |

## 前端间接及平台依赖

<details>
<summary>展开 535 条记录，包含构建与测试工具的依赖</summary>

| 组件与来源 | 版本 | 版权摘要或署名 | 许可全文与附带声明 |
| --- | --- | --- | --- |
| [@antfu/install-pkg](https://www.npmjs.com/package/@antfu/install-pkg/v/2.1.0) | 2.1.0 | 2021 Anthony Fu | [MIT](license/shared/MIT-67cd5e903c.txt) |
| [@asamuzakjp/css-color](https://www.npmjs.com/package/@asamuzakjp/css-color/v/3.2.0) | 3.2.0 | 2024 asamuzaK (Kazz) | [MIT](license/npm/asamuzakjp--css-color.txt) |
| [@babel/helper-string-parser](https://www.npmjs.com/package/@babel/helper-string-parser/v/7.29.17) | 7.29.17 | 2014-present Sebastian McKenzie and other contributors | [MIT](license/shared/MIT-117da2af0d.txt) |
| [@babel/helper-validator-identifier](https://www.npmjs.com/package/@babel/helper-validator-identifier/v/7.29.17) | 7.29.17 | 2014-present Sebastian McKenzie and other contributors | [MIT](license/shared/MIT-117da2af0d.txt) |
| [@babel/parser](https://www.npmjs.com/package/@babel/parser/v/7.29.19) | 7.29.19 | 2012-2014 by various contributors (see AUTHORS) | [MIT](license/npm/babel--parser.txt) |
| [@babel/types](https://www.npmjs.com/package/@babel/types/v/7.29.18) | 7.29.18 | 2014-present Sebastian McKenzie and other contributors | [MIT](license/shared/MIT-117da2af0d.txt) |
| [@braintree/sanitize-url](https://www.npmjs.com/package/@braintree/sanitize-url/v/7.1.2) | 7.1.2 | 2017 Braintree | [MIT](license/npm/braintree--sanitize-url.txt) |
| [@chevrotain/types](https://www.npmjs.com/package/@chevrotain/types/v/11.1.2) | 11.1.2 | 作者 Shahar Soel | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@csstools/color-helpers](https://www.npmjs.com/package/@csstools/color-helpers/v/5.1.0) | 5.1.0 | CSSTools Contributors | [MIT-0](license/npm/csstools--color-helpers.txt) |
| [@csstools/css-calc](https://www.npmjs.com/package/@csstools/css-calc/v/2.1.4) | 2.1.4 | 2022 Romain Menke, Antonio Laguna | [MIT](license/shared/MIT-d00d032f51.txt) |
| [@csstools/css-color-parser](https://www.npmjs.com/package/@csstools/css-color-parser/v/3.1.0) | 3.1.0 | 2022 Romain Menke, Antonio Laguna | [MIT](license/shared/MIT-d00d032f51.txt) |
| [@csstools/css-parser-algorithms](https://www.npmjs.com/package/@csstools/css-parser-algorithms/v/3.0.5) | 3.0.5 | 2022 Romain Menke, Antonio Laguna | [MIT](license/shared/MIT-d00d032f51.txt) |
| [@csstools/css-tokenizer](https://www.npmjs.com/package/@csstools/css-tokenizer/v/3.0.4) | 3.0.4 | 2022 Romain Menke, Antonio Laguna | [MIT](license/shared/MIT-d00d032f51.txt) |
| [@esbuild/aix-ppc64](https://www.npmjs.com/package/@esbuild/aix-ppc64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/android-arm64](https://www.npmjs.com/package/@esbuild/android-arm64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/android-arm](https://www.npmjs.com/package/@esbuild/android-arm/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/android-x64](https://www.npmjs.com/package/@esbuild/android-x64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/darwin-arm64](https://www.npmjs.com/package/@esbuild/darwin-arm64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/darwin-x64](https://www.npmjs.com/package/@esbuild/darwin-x64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/freebsd-arm64](https://www.npmjs.com/package/@esbuild/freebsd-arm64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/freebsd-x64](https://www.npmjs.com/package/@esbuild/freebsd-x64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-arm64](https://www.npmjs.com/package/@esbuild/linux-arm64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-arm](https://www.npmjs.com/package/@esbuild/linux-arm/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-ia32](https://www.npmjs.com/package/@esbuild/linux-ia32/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-loong64](https://www.npmjs.com/package/@esbuild/linux-loong64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-mips64el](https://www.npmjs.com/package/@esbuild/linux-mips64el/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-ppc64](https://www.npmjs.com/package/@esbuild/linux-ppc64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-riscv64](https://www.npmjs.com/package/@esbuild/linux-riscv64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-s390x](https://www.npmjs.com/package/@esbuild/linux-s390x/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/linux-x64](https://www.npmjs.com/package/@esbuild/linux-x64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/netbsd-arm64](https://www.npmjs.com/package/@esbuild/netbsd-arm64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/netbsd-x64](https://www.npmjs.com/package/@esbuild/netbsd-x64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/openbsd-arm64](https://www.npmjs.com/package/@esbuild/openbsd-arm64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/openbsd-x64](https://www.npmjs.com/package/@esbuild/openbsd-x64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/openharmony-arm64](https://www.npmjs.com/package/@esbuild/openharmony-arm64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/sunos-x64](https://www.npmjs.com/package/@esbuild/sunos-x64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/win32-arm64](https://www.npmjs.com/package/@esbuild/win32-arm64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/win32-ia32](https://www.npmjs.com/package/@esbuild/win32-ia32/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@esbuild/win32-x64](https://www.npmjs.com/package/@esbuild/win32-x64/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [@eslint-community/eslint-utils](https://www.npmjs.com/package/@eslint-community/eslint-utils/v/4.10.1) | 4.10.1 | 2018 Toru Nagashima | [MIT](license/shared/MIT-fcf6eabf68.txt) |
| [@eslint-community/regexpp](https://www.npmjs.com/package/@eslint-community/regexpp/v/4.12.4) | 4.12.4 | 2018 Toru Nagashima | [MIT](license/shared/MIT-fcf6eabf68.txt) |
| [@eslint/config-array](https://www.npmjs.com/package/@eslint/config-array/v/0.21.2) | 0.21.2 | 作者 Nicholas C. Zakas | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@eslint/config-helpers](https://www.npmjs.com/package/@eslint/config-helpers/v/0.4.2) | 0.4.2 | 未单列 | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@eslint/core](https://www.npmjs.com/package/@eslint/core/v/0.17.0) | 0.17.0 | 作者 Nicholas C. Zakas | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@eslint/eslintrc](https://www.npmjs.com/package/@eslint/eslintrc/v/3.3.7) | 3.3.7 | OpenJS Foundation and other contributors | [MIT](license/shared/MIT-3b6be04f86.txt) |
| [@eslint/object-schema](https://www.npmjs.com/package/@eslint/object-schema/v/2.1.7) | 2.1.7 | 作者 Nicholas C. Zakas | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@eslint/plugin-kit](https://www.npmjs.com/package/@eslint/plugin-kit/v/0.4.1) | 0.4.1 | 作者 Nicholas C. Zakas | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@floating-ui/core](https://www.npmjs.com/package/@floating-ui/core/v/1.8.0) | 1.8.0 | 2021-present Floating UI contributors | [MIT](license/shared/MIT-0e4c9a9b6c.txt) |
| [@floating-ui/dom](https://www.npmjs.com/package/@floating-ui/dom/v/1.8.0) | 1.8.0 | 2021-present Floating UI contributors | [MIT](license/shared/MIT-0e4c9a9b6c.txt) |
| [@floating-ui/utils](https://www.npmjs.com/package/@floating-ui/utils/v/0.2.12) | 0.2.12 | 2021-present Floating UI contributors | [MIT](license/shared/MIT-0e4c9a9b6c.txt) |
| [@floating-ui/vue](https://www.npmjs.com/package/@floating-ui/vue/v/2.0.1) | 2.0.1 | 2021 Floating UI contributors | [MIT](license/npm/floating-ui--vue.txt) |
| [@humanfs/core](https://www.npmjs.com/package/@humanfs/core/v/0.19.2) | 0.19.2 | 作者 Nicholas C. Zakas | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@humanfs/node](https://www.npmjs.com/package/@humanfs/node/v/0.16.8) | 0.16.8 | 作者 Nicholas C. Zakas | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@humanfs/types](https://www.npmjs.com/package/@humanfs/types/v/0.15.0) | 0.15.0 | 作者 Nicholas C. Zakas | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@humanwhocodes/module-importer](https://www.npmjs.com/package/@humanwhocodes/module-importer/v/1.0.1) | 1.0.1 | 作者 Nicholas C. Zaks | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@humanwhocodes/retry](https://www.npmjs.com/package/@humanwhocodes/retry/v/0.4.3) | 0.4.3 | 作者 Nicholas C. Zaks | [Apache-2.0](license/shared/Apache-2.0-c71d239df9.txt) |
| [@iconify/types](https://www.npmjs.com/package/@iconify/types/v/2.0.0) | 2.0.0 | 2021 - 2022 Vjacheslav Trushkin / Iconify OÜ | [MIT](license/npm/iconify--types.txt) |
| [@iconify/utils](https://www.npmjs.com/package/@iconify/utils/v/3.1.8) | 3.1.8 | 2021-PRESENT Vjacheslav Trushkin | [MIT](license/npm/iconify--utils.txt) |
| [@internationalized/date](https://www.npmjs.com/package/@internationalized/date/v/3.12.4) | 3.12.4 | 2019 Adobe | [Apache-2.0](license/shared/Apache-2.0-7dfe652688.txt) |
| [@internationalized/number](https://www.npmjs.com/package/@internationalized/number/v/3.6.10) | 3.6.10 | 2019 Adobe | [Apache-2.0](license/shared/Apache-2.0-7dfe652688.txt) |
| [@isaacs/nonrecursive-glob-match](https://www.npmjs.com/package/@isaacs/nonrecursive-glob-match/v/1.1.0) | 1.1.0 | 未单列 | [BlueOak-1.0.0](license/shared/BlueOak-1.0.0-8a1af140fd.txt) |
| [@jridgewell/gen-mapping](https://www.npmjs.com/package/@jridgewell/gen-mapping/v/0.3.13) | 0.3.13 | 2024 Justin Ridgewell | [MIT](license/shared/MIT-769d154fbd.txt) |
| [@jridgewell/remapping](https://www.npmjs.com/package/@jridgewell/remapping/v/2.3.5) | 2.3.5 | 2024 Justin Ridgewell | [MIT](license/shared/MIT-769d154fbd.txt) |
| [@jridgewell/resolve-uri](https://www.npmjs.com/package/@jridgewell/resolve-uri/v/3.1.3) | 3.1.3 | 2019 Justin Ridgewell | [MIT](license/npm/jridgewell--resolve-uri.txt) |
| [@jridgewell/sourcemap-codec](https://www.npmjs.com/package/@jridgewell/sourcemap-codec/v/1.6.0) | 1.6.0 | 2024 Justin Ridgewell | [MIT](license/shared/MIT-769d154fbd.txt) |
| [@jridgewell/trace-mapping](https://www.npmjs.com/package/@jridgewell/trace-mapping/v/0.3.31) | 0.3.31 | 2024 Justin Ridgewell | [MIT](license/shared/MIT-769d154fbd.txt) |
| [@mermaid-js/parser](https://www.npmjs.com/package/@mermaid-js/parser/v/1.2.1) | 1.2.1 | 2023 Yokozuna59 | [MIT](license/npm/mermaid-js--parser.txt) |
| [@one-ini/wasm](https://www.npmjs.com/package/@one-ini/wasm/v/0.2.1) | 0.2.1 | 2019 Jed Mao | [MIT](license/npm/one-ini--wasm.txt) |
| [@rollup/rollup-android-arm-eabi](https://www.npmjs.com/package/@rollup/rollup-android-arm-eabi/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-android-arm64](https://www.npmjs.com/package/@rollup/rollup-android-arm64/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-android-x64](https://www.npmjs.com/package/@rollup/rollup-android-x64/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-darwin-arm64](https://www.npmjs.com/package/@rollup/rollup-darwin-arm64/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-darwin-x64](https://www.npmjs.com/package/@rollup/rollup-darwin-x64/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-freebsd-arm64](https://www.npmjs.com/package/@rollup/rollup-freebsd-arm64/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-freebsd-x64](https://www.npmjs.com/package/@rollup/rollup-freebsd-x64/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-arm-gnueabihf](https://www.npmjs.com/package/@rollup/rollup-linux-arm-gnueabihf/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-arm-musleabihf](https://www.npmjs.com/package/@rollup/rollup-linux-arm-musleabihf/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-arm64-gnu](https://www.npmjs.com/package/@rollup/rollup-linux-arm64-gnu/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-arm64-musl](https://www.npmjs.com/package/@rollup/rollup-linux-arm64-musl/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-loong64-gnu](https://www.npmjs.com/package/@rollup/rollup-linux-loong64-gnu/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-loong64-musl](https://www.npmjs.com/package/@rollup/rollup-linux-loong64-musl/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-ppc64-gnu](https://www.npmjs.com/package/@rollup/rollup-linux-ppc64-gnu/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-ppc64-musl](https://www.npmjs.com/package/@rollup/rollup-linux-ppc64-musl/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-riscv64-gnu](https://www.npmjs.com/package/@rollup/rollup-linux-riscv64-gnu/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-riscv64-musl](https://www.npmjs.com/package/@rollup/rollup-linux-riscv64-musl/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-s390x-gnu](https://www.npmjs.com/package/@rollup/rollup-linux-s390x-gnu/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-x64-gnu](https://www.npmjs.com/package/@rollup/rollup-linux-x64-gnu/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-linux-x64-musl](https://www.npmjs.com/package/@rollup/rollup-linux-x64-musl/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-openbsd-x64](https://www.npmjs.com/package/@rollup/rollup-openbsd-x64/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-openharmony-arm64](https://www.npmjs.com/package/@rollup/rollup-openharmony-arm64/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-win32-arm64-msvc](https://www.npmjs.com/package/@rollup/rollup-win32-arm64-msvc/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-win32-ia32-msvc](https://www.npmjs.com/package/@rollup/rollup-win32-ia32-msvc/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-win32-x64-gnu](https://www.npmjs.com/package/@rollup/rollup-win32-x64-gnu/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@rollup/rollup-win32-x64-msvc](https://www.npmjs.com/package/@rollup/rollup-win32-x64-msvc/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [@shikijs/core](https://www.npmjs.com/package/@shikijs/core/v/3.23.0) | 3.23.0 | 2021 Pine Wu / 2023 Anthony Fu | [MIT](license/shared/MIT-7a9d8d0103.txt) |
| [@shikijs/engine-javascript](https://www.npmjs.com/package/@shikijs/engine-javascript/v/3.23.0) | 3.23.0 | 2021 Pine Wu / 2023 Anthony Fu | [MIT](license/shared/MIT-7a9d8d0103.txt) |
| [@shikijs/engine-oniguruma](https://www.npmjs.com/package/@shikijs/engine-oniguruma/v/3.23.0) | 3.23.0 | 2021 Pine Wu / 2023 Anthony Fu | [MIT](license/shared/MIT-7a9d8d0103.txt) |
| [@shikijs/langs](https://www.npmjs.com/package/@shikijs/langs/v/3.23.0) | 3.23.0 | 2021 Pine Wu / 2023 Anthony Fu | [MIT](license/shared/MIT-7a9d8d0103.txt) |
| [@shikijs/themes](https://www.npmjs.com/package/@shikijs/themes/v/3.23.0) | 3.23.0 | 2021 Pine Wu / 2023 Anthony Fu | [MIT](license/shared/MIT-7a9d8d0103.txt) |
| [@shikijs/types](https://www.npmjs.com/package/@shikijs/types/v/3.23.0) | 3.23.0 | 2021 Pine Wu / 2023 Anthony Fu | [MIT](license/shared/MIT-7a9d8d0103.txt) |
| [@shikijs/vscode-textmate](https://www.npmjs.com/package/@shikijs/vscode-textmate/v/10.1.0) | 10.1.0 | Microsoft Corporation | [MIT](license/npm/shikijs--vscode-textmate.txt) |
| [@swc/helpers](https://www.npmjs.com/package/@swc/helpers/v/0.5.24) | 0.5.24 | 2024 SWC contributors | [Apache-2.0](license/npm/swc--helpers.txt) |
| [@tailwindcss/node](https://www.npmjs.com/package/@tailwindcss/node/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-android-arm64](https://www.npmjs.com/package/@tailwindcss/oxide-android-arm64/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-darwin-arm64](https://www.npmjs.com/package/@tailwindcss/oxide-darwin-arm64/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-darwin-x64](https://www.npmjs.com/package/@tailwindcss/oxide-darwin-x64/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-freebsd-x64](https://www.npmjs.com/package/@tailwindcss/oxide-freebsd-x64/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-linux-arm-gnueabihf](https://www.npmjs.com/package/@tailwindcss/oxide-linux-arm-gnueabihf/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-linux-arm64-gnu](https://www.npmjs.com/package/@tailwindcss/oxide-linux-arm64-gnu/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-linux-arm64-musl](https://www.npmjs.com/package/@tailwindcss/oxide-linux-arm64-musl/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-linux-x64-gnu](https://www.npmjs.com/package/@tailwindcss/oxide-linux-x64-gnu/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-linux-x64-musl](https://www.npmjs.com/package/@tailwindcss/oxide-linux-x64-musl/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-wasm32-wasi](https://www.npmjs.com/package/@tailwindcss/oxide-wasm32-wasi/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-win32-arm64-msvc](https://www.npmjs.com/package/@tailwindcss/oxide-win32-arm64-msvc/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide-win32-x64-msvc](https://www.npmjs.com/package/@tailwindcss/oxide-win32-x64-msvc/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tailwindcss/oxide](https://www.npmjs.com/package/@tailwindcss/oxide/v/4.3.5) | 4.3.5 | Tailwind Labs, Inc | [MIT](license/shared/MIT-60e0b68c0f.txt) |
| [@tanstack/virtual-core](https://www.npmjs.com/package/@tanstack/virtual-core/v/3.20.0) | 3.20.0 | 2021-present Tanner Linsley | [MIT](license/shared/MIT-a405ee70c6.txt) |
| [@types/chai](https://www.npmjs.com/package/@types/chai/v/5.2.3) | 5.2.3 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-array](https://www.npmjs.com/package/@types/d3-array/v/3.2.2) | 3.2.2 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-axis](https://www.npmjs.com/package/@types/d3-axis/v/3.0.6) | 3.0.6 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-brush](https://www.npmjs.com/package/@types/d3-brush/v/3.0.6) | 3.0.6 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-chord](https://www.npmjs.com/package/@types/d3-chord/v/3.0.6) | 3.0.6 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-color](https://www.npmjs.com/package/@types/d3-color/v/3.1.3) | 3.1.3 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-contour](https://www.npmjs.com/package/@types/d3-contour/v/3.0.6) | 3.0.6 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-delaunay](https://www.npmjs.com/package/@types/d3-delaunay/v/6.0.4) | 6.0.4 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-dispatch](https://www.npmjs.com/package/@types/d3-dispatch/v/3.0.7) | 3.0.7 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-drag](https://www.npmjs.com/package/@types/d3-drag/v/3.0.7) | 3.0.7 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-dsv](https://www.npmjs.com/package/@types/d3-dsv/v/3.0.7) | 3.0.7 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-ease](https://www.npmjs.com/package/@types/d3-ease/v/3.0.2) | 3.0.2 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-fetch](https://www.npmjs.com/package/@types/d3-fetch/v/3.0.7) | 3.0.7 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-force](https://www.npmjs.com/package/@types/d3-force/v/3.0.10) | 3.0.10 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-format](https://www.npmjs.com/package/@types/d3-format/v/3.0.4) | 3.0.4 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-geo](https://www.npmjs.com/package/@types/d3-geo/v/3.1.1) | 3.1.1 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-hierarchy](https://www.npmjs.com/package/@types/d3-hierarchy/v/3.1.7) | 3.1.7 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-interpolate](https://www.npmjs.com/package/@types/d3-interpolate/v/3.0.4) | 3.0.4 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-path](https://www.npmjs.com/package/@types/d3-path/v/3.1.1) | 3.1.1 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-polygon](https://www.npmjs.com/package/@types/d3-polygon/v/3.0.2) | 3.0.2 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-quadtree](https://www.npmjs.com/package/@types/d3-quadtree/v/3.0.6) | 3.0.6 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-random](https://www.npmjs.com/package/@types/d3-random/v/3.0.4) | 3.0.4 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-scale-chromatic](https://www.npmjs.com/package/@types/d3-scale-chromatic/v/3.1.0) | 3.1.0 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-scale](https://www.npmjs.com/package/@types/d3-scale/v/4.0.9) | 4.0.9 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-selection](https://www.npmjs.com/package/@types/d3-selection/v/3.0.14) | 3.0.14 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-shape](https://www.npmjs.com/package/@types/d3-shape/v/3.2.0) | 3.2.0 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-time-format](https://www.npmjs.com/package/@types/d3-time-format/v/4.0.3) | 4.0.3 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-time](https://www.npmjs.com/package/@types/d3-time/v/3.0.4) | 3.0.4 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-timer](https://www.npmjs.com/package/@types/d3-timer/v/3.0.2) | 3.0.2 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-transition](https://www.npmjs.com/package/@types/d3-transition/v/3.0.9) | 3.0.9 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3-zoom](https://www.npmjs.com/package/@types/d3-zoom/v/3.0.9) | 3.0.9 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/d3](https://www.npmjs.com/package/@types/d3/v/7.4.3) | 7.4.3 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/deep-eql](https://www.npmjs.com/package/@types/deep-eql/v/4.0.2) | 4.0.2 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/estree](https://www.npmjs.com/package/@types/estree/v/1.0.11) | 1.0.11 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/geojson](https://www.npmjs.com/package/@types/geojson/v/7946.0.16) | 7946.0.16 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/hast](https://www.npmjs.com/package/@types/hast/v/3.0.5) | 3.0.5 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/json-schema](https://www.npmjs.com/package/@types/json-schema/v/7.0.15) | 7.0.15 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/linkify-it](https://www.npmjs.com/package/@types/linkify-it/v/5.0.0) | 5.0.0 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/mdast](https://www.npmjs.com/package/@types/mdast/v/4.0.4) | 4.0.4 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/mdurl](https://www.npmjs.com/package/@types/mdurl/v/2.0.0) | 2.0.0 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/trusted-types](https://www.npmjs.com/package/@types/trusted-types/v/2.0.7) | 2.0.7 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/unist](https://www.npmjs.com/package/@types/unist/v/3.0.3) | 3.0.3 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@types/web-bluetooth](https://www.npmjs.com/package/@types/web-bluetooth/v/0.0.21) | 0.0.21 | Microsoft Corporation | [MIT](license/shared/MIT-c2cfccb812.txt) |
| [@typescript-eslint/eslint-plugin](https://www.npmjs.com/package/@typescript-eslint/eslint-plugin/v/8.75.0) | 8.75.0 | 2019 typescript-eslint and other contributors | [MIT](license/shared/MIT-2eb5c7a0bb.txt) |
| [@typescript-eslint/parser](https://www.npmjs.com/package/@typescript-eslint/parser/v/8.75.0) | 8.75.0 | 2019 typescript-eslint and other contributors | [MIT](license/shared/MIT-2eb5c7a0bb.txt) |
| [@typescript-eslint/project-service](https://www.npmjs.com/package/@typescript-eslint/project-service/v/8.75.0) | 8.75.0 | 2025 typescript-eslint and other contributors | [MIT](license/shared/MIT-053a75a14b.txt) |
| [@typescript-eslint/scope-manager](https://www.npmjs.com/package/@typescript-eslint/scope-manager/v/8.75.0) | 8.75.0 | 2019 typescript-eslint and other contributors | [MIT](license/shared/MIT-2eb5c7a0bb.txt) |
| [@typescript-eslint/tsconfig-utils](https://www.npmjs.com/package/@typescript-eslint/tsconfig-utils/v/8.75.0) | 8.75.0 | 2025 typescript-eslint and other contributors | [MIT](license/shared/MIT-053a75a14b.txt) |
| [@typescript-eslint/type-utils](https://www.npmjs.com/package/@typescript-eslint/type-utils/v/8.75.0) | 8.75.0 | 2021 typescript-eslint and other contributors | [MIT](license/npm/typescript-eslint--type-utils.txt) |
| [@typescript-eslint/types](https://www.npmjs.com/package/@typescript-eslint/types/v/8.75.0) | 8.75.0 | 2019 typescript-eslint and other contributors | [MIT](license/shared/MIT-2eb5c7a0bb.txt) |
| [@typescript-eslint/typescript-estree](https://www.npmjs.com/package/@typescript-eslint/typescript-estree/v/8.75.0) | 8.75.0 | 2019 typescript-eslint and other contributors | [MIT](license/shared/MIT-2eb5c7a0bb.txt) |
| [@typescript-eslint/utils](https://www.npmjs.com/package/@typescript-eslint/utils/v/8.75.0) | 8.75.0 | 2019 typescript-eslint and other contributors | [MIT](license/shared/MIT-2eb5c7a0bb.txt) |
| [@typescript-eslint/visitor-keys](https://www.npmjs.com/package/@typescript-eslint/visitor-keys/v/8.75.0) | 8.75.0 | 2019 typescript-eslint and other contributors | [MIT](license/shared/MIT-2eb5c7a0bb.txt) |
| [@ungap/structured-clone](https://www.npmjs.com/package/@ungap/structured-clone/v/1.4.0) | 1.4.0 | 2021, Andrea Giammarchi, @WebReflection | [ISC](license/npm/ungap--structured-clone.txt) |
| [@upsetjs/venn.js](https://www.npmjs.com/package/@upsetjs/venn.js/v/2.0.0) | 2.0.0 | 2013 Ben Frederickson / 2021 Samuel Gratzl | [MIT](license/npm/upsetjs--venn.js.txt) |
| [@vitest/expect](https://www.npmjs.com/package/@vitest/expect/v/3.2.7) | 3.2.7 | 2021-Present Vitest Team | [MIT](license/shared/MIT-ddc110f3b8.txt) |
| [@vitest/mocker](https://www.npmjs.com/package/@vitest/mocker/v/3.2.7) | 3.2.7 | 2021-Present Vitest Team | [MIT](license/shared/MIT-ddc110f3b8.txt) |
| [@vitest/pretty-format](https://www.npmjs.com/package/@vitest/pretty-format/v/3.2.7) | 3.2.7 | 2021-Present Vitest Team | [MIT](license/shared/MIT-ddc110f3b8.txt) |
| [@vitest/runner](https://www.npmjs.com/package/@vitest/runner/v/3.2.7) | 3.2.7 | 2021-Present Vitest Team | [MIT](license/shared/MIT-ddc110f3b8.txt) |
| [@vitest/snapshot](https://www.npmjs.com/package/@vitest/snapshot/v/3.2.7) | 3.2.7 | 2021-Present Vitest Team | [MIT](license/shared/MIT-ddc110f3b8.txt) |
| [@vitest/spy](https://www.npmjs.com/package/@vitest/spy/v/3.2.7) | 3.2.7 | 2021-Present Vitest Team | [MIT](license/shared/MIT-ddc110f3b8.txt) |
| [@vitest/utils](https://www.npmjs.com/package/@vitest/utils/v/3.2.7) | 3.2.7 | 2021-Present Vitest Team | [MIT](license/shared/MIT-ddc110f3b8.txt) |
| [@volar/language-core](https://www.npmjs.com/package/@volar/language-core/v/2.4.15) | 2.4.15 | 2021-present Johnson Chu | [MIT](license/shared/MIT-a56351045b.txt) |
| [@volar/source-map](https://www.npmjs.com/package/@volar/source-map/v/2.4.15) | 2.4.15 | 2021-present Johnson Chu | [MIT](license/shared/MIT-a56351045b.txt) |
| [@volar/typescript](https://www.npmjs.com/package/@volar/typescript/v/2.4.15) | 2.4.15 | 2021-present Johnson Chu | [MIT](license/shared/MIT-a56351045b.txt) |
| [@vue/compiler-core](https://www.npmjs.com/package/@vue/compiler-core/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vue/compiler-dom](https://www.npmjs.com/package/@vue/compiler-dom/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vue/compiler-sfc](https://www.npmjs.com/package/@vue/compiler-sfc/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vue/compiler-ssr](https://www.npmjs.com/package/@vue/compiler-ssr/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vue/compiler-vue2](https://www.npmjs.com/package/@vue/compiler-vue2/v/2.7.16) | 2.7.16 | 2013-present, Yuxi (Evan) You | [MIT](license/npm/vue--compiler-vue2.txt) |
| [@vue/devtools-api](https://www.npmjs.com/package/@vue/devtools-api/v/6.6.4) | 6.6.4 | 2014-present Evan You | [MIT](license/npm/vue--devtools-api-6.6.4.txt) |
| [@vue/devtools-api](https://www.npmjs.com/package/@vue/devtools-api/v/7.7.10) | 7.7.10 | 2023 webfansplz | [MIT](license/shared/MIT-d0ac09e8df.txt) |
| [@vue/devtools-kit](https://www.npmjs.com/package/@vue/devtools-kit/v/7.7.10) | 7.7.10 | 2023 webfansplz | [MIT](license/shared/MIT-d0ac09e8df.txt) |
| [@vue/devtools-shared](https://www.npmjs.com/package/@vue/devtools-shared/v/7.7.10) | 7.7.10 | 2023 webfansplz | [MIT](license/shared/MIT-d0ac09e8df.txt) |
| [@vue/language-core](https://www.npmjs.com/package/@vue/language-core/v/2.2.12) | 2.2.12 | 2021-present Johnson Chu | [MIT](license/shared/MIT-a56351045b.txt) |
| [@vue/reactivity](https://www.npmjs.com/package/@vue/reactivity/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vue/runtime-core](https://www.npmjs.com/package/@vue/runtime-core/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vue/runtime-dom](https://www.npmjs.com/package/@vue/runtime-dom/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vue/server-renderer](https://www.npmjs.com/package/@vue/server-renderer/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vue/shared](https://www.npmjs.com/package/@vue/shared/v/3.5.47) | 3.5.47 | 2018-present, Yuxi (Evan) You | [MIT](license/shared/MIT-1bb85cc9b1.txt) |
| [@vueuse/core](https://www.npmjs.com/package/@vueuse/core/v/14.4.0) | 14.4.0 | 2019-PRESENT Anthony Fu | [MIT](license/shared/MIT-0f844b1160.txt) |
| [@vueuse/metadata](https://www.npmjs.com/package/@vueuse/metadata/v/14.4.0) | 14.4.0 | 2019-PRESENT Anthony Fu | [MIT](license/shared/MIT-0f844b1160.txt) |
| [@vueuse/shared](https://www.npmjs.com/package/@vueuse/shared/v/14.4.0) | 14.4.0 | 2019-PRESENT Anthony Fu | [MIT](license/shared/MIT-0f844b1160.txt) |
| [abbrev](https://www.npmjs.com/package/abbrev/v/5.0.0) | 5.0.0 | Isaac Z. Schlueter and Contributors | [ISC](license/npm/abbrev.txt) |
| [acorn-jsx](https://www.npmjs.com/package/acorn-jsx/v/5.3.2) | 5.3.2 | 2012-2017 by Ingvar Stepanyan | [MIT](license/npm/acorn-jsx.txt) |
| [acorn](https://www.npmjs.com/package/acorn/v/8.19.2) | 8.19.2 | 2012-2022 by various contributors (see AUTHORS) | [MIT](license/npm/acorn.txt) |
| [agent-base](https://www.npmjs.com/package/agent-base/v/6.0.2) | 6.0.2 | 2013 Nathan Rajlich | [MIT](license/shared/MIT-a5f6715b87.txt) |
| [agent-base](https://www.npmjs.com/package/agent-base/v/7.1.4) | 7.1.4 | 2013 Nathan Rajlich | [MIT](license/shared/MIT-71368fd0f5.txt) |
| [ajv](https://www.npmjs.com/package/ajv/v/6.15.0) | 6.15.0 | 2015-2017 Evgeny Poberezkin | [MIT](license/npm/ajv.txt) |
| [alien-signals](https://www.npmjs.com/package/alien-signals/v/1.0.13) | 1.0.13 | 2024-present Johnson Chu | [MIT](license/npm/alien-signals.txt) |
| [ansi-styles](https://www.npmjs.com/package/ansi-styles/v/4.3.0) | 4.3.0 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [argparse](https://www.npmjs.com/package/argparse/v/2.0.1) | 2.0.1 | 2010–2020 Python Software Foundation、2020 argparse.js authors | [Python-2.0](license/npm/argparse.txt) |
| [aria-hidden](https://www.npmjs.com/package/aria-hidden/v/1.2.6) | 1.2.6 | 2017 Anton Korzunov | [MIT](license/npm/aria-hidden.txt) |
| [assertion-error](https://www.npmjs.com/package/assertion-error/v/2.0.1) | 2.0.1 | 2013 Jake Luer | [MIT](license/npm/assertion-error.txt) |
| [asynckit](https://www.npmjs.com/package/asynckit/v/0.4.0) | 0.4.0 | 2016 Alex Indigo | [MIT](license/npm/asynckit.txt) |
| [balanced-match](https://www.npmjs.com/package/balanced-match/v/1.0.2) | 1.0.2 | 2013 Julian Gruber | [MIT](license/npm/balanced-match-1.0.2.txt) |
| [balanced-match](https://www.npmjs.com/package/balanced-match/v/4.0.4) | 4.0.4 | Julian Gruber、Isaac Z. Schlueter | [MIT](license/npm/balanced-match-4.0.4.txt) |
| [birpc](https://www.npmjs.com/package/birpc/v/2.9.0) | 2.9.0 | 2021 Anthony Fu | [MIT](license/shared/MIT-67cd5e903c.txt) |
| [boolbase](https://www.npmjs.com/package/boolbase/v/1.0.0) | 1.0.0 | 2014-2015, Felix Boehm | [ISC](license/npm/boolbase.txt) |
| [brace-expansion](https://www.npmjs.com/package/brace-expansion/v/1.1.22) | 1.1.22 | 2013 Julian Gruber | [MIT](license/npm/brace-expansion-1.1.22.txt) |
| [brace-expansion](https://www.npmjs.com/package/brace-expansion/v/2.1.8) | 2.1.8 | 2013 Julian Gruber | [MIT](license/npm/brace-expansion-1.1.22.txt) |
| [brace-expansion](https://www.npmjs.com/package/brace-expansion/v/5.1.4) | 5.1.4 | Julian Gruber | [MIT](license/npm/brace-expansion-5.1.4.txt) |
| [cac](https://www.npmjs.com/package/cac/v/6.7.14) | 6.7.14 | EGOIST | [MIT](license/npm/cac.txt) |
| [call-bind-apply-helpers](https://www.npmjs.com/package/call-bind-apply-helpers/v/1.0.2) | 1.0.2 | 2024 Jordan Harband | [MIT](license/shared/MIT-5e325595b4.txt) |
| [callsites](https://www.npmjs.com/package/callsites/v/3.1.0) | 3.1.0 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [ccount](https://www.npmjs.com/package/ccount/v/2.0.1) | 2.0.1 | 2015 Titus Wormer | [MIT](license/shared/MIT-63cb98b3f6.txt) |
| [chai](https://www.npmjs.com/package/chai/v/5.3.3) | 5.3.3 | 2017 Chai.js Assertion Library | [MIT](license/npm/chai.txt) |
| [chalk](https://www.npmjs.com/package/chalk/v/4.1.2) | 4.1.2 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [character-entities-html4](https://www.npmjs.com/package/character-entities-html4/v/2.1.0) | 2.1.0 | 2015 Titus Wormer | [MIT](license/shared/MIT-63cb98b3f6.txt) |
| [character-entities-legacy](https://www.npmjs.com/package/character-entities-legacy/v/3.0.0) | 3.0.0 | 2015 Titus Wormer | [MIT](license/shared/MIT-63cb98b3f6.txt) |
| [check-error](https://www.npmjs.com/package/check-error/v/2.1.3) | 2.1.3 | 2013 Jake Luer | [MIT](license/shared/MIT-e5aee0714b.txt) |
| [color-convert](https://www.npmjs.com/package/color-convert/v/2.0.1) | 2.0.1 | 2011-2016 Heather Arthur | [MIT](license/npm/color-convert.txt) |
| [color-name](https://www.npmjs.com/package/color-name/v/1.1.4) | 1.1.4 | 2015 Dmitry Ivanov | [MIT](license/npm/color-name.txt) |
| [combined-stream](https://www.npmjs.com/package/combined-stream/v/1.0.8) | 1.0.8 | 2011 Debuggable Limited | [MIT](license/shared/MIT-47eb8ca82c.txt) |
| [comma-separated-tokens](https://www.npmjs.com/package/comma-separated-tokens/v/2.0.3) | 2.0.3 | 2016 Titus Wormer | [MIT](license/shared/MIT-ca4662cb5d.txt) |
| [commander](https://www.npmjs.com/package/commander/v/14.0.3) | 14.0.3 | 2011 TJ Holowaychuk | [MIT](license/npm/commander.txt) |
| [commander](https://www.npmjs.com/package/commander/v/7.2.0) | 7.2.0 | 2011 TJ Holowaychuk | [MIT](license/npm/commander.txt) |
| [commander](https://www.npmjs.com/package/commander/v/8.3.0) | 8.3.0 | 2011 TJ Holowaychuk | [MIT](license/npm/commander.txt) |
| [concat-map](https://www.npmjs.com/package/concat-map/v/0.0.1) | 0.0.1 | 作者 James Halliday | [MIT](license/shared/MIT-435a6722c7.txt) |
| [config-chain](https://www.npmjs.com/package/config-chain/v/1.1.13) | 1.1.13 | 2011 Dominic Tarr | [MIT](license/npm/config-chain.txt) |
| [copy-anything](https://www.npmjs.com/package/copy-anything/v/4.1.5) | 4.1.5 | 2018 Luca Ban - Mesqueeb | [MIT](license/npm/copy-anything.txt) |
| [cose-base](https://www.npmjs.com/package/cose-base/v/1.0.3) | 1.0.3 | 2019 - present | [MIT](license/npm/cose-base.txt) |
| [cose-base](https://www.npmjs.com/package/cose-base/v/2.2.0) | 2.2.0 | 2019 - present | [MIT](license/npm/cose-base.txt) |
| [cross-spawn](https://www.npmjs.com/package/cross-spawn/v/7.1.2) | 7.1.2 | 2018 Made With MOXY Lda | [MIT](license/npm/cross-spawn.txt) |
| [cssstyle](https://www.npmjs.com/package/cssstyle/v/4.6.0) | 4.6.0 | Chad Walker | [MIT](license/npm/cssstyle.txt) |
| [csstype](https://www.npmjs.com/package/csstype/v/3.2.4) | 3.2.4 | 2017-2018 Fredrik Nicol | [MIT](license/npm/csstype.txt) |
| [cytoscape-cose-bilkent](https://www.npmjs.com/package/cytoscape-cose-bilkent/v/4.1.0) | 4.1.0 | 2016-2018, The Cytoscape Consortium | [MIT](license/npm/cytoscape-cose-bilkent.txt) |
| [cytoscape-fcose](https://www.npmjs.com/package/cytoscape-fcose/v/2.2.0) | 2.2.0 | 2018 - present, iVis-at-Bilkent | [MIT](license/npm/cytoscape-fcose.txt) |
| [cytoscape](https://www.npmjs.com/package/cytoscape/v/3.35.1) | 3.35.1 | 2016-2026, The Cytoscape Consortium | [MIT](license/npm/cytoscape.txt) |
| [d3-array](https://www.npmjs.com/package/d3-array/v/2.12.1) | 2.12.1 | 2010-2020 Mike Bostock | [BSD-3-Clause](license/npm/d3-array-2.12.1.txt) |
| [d3-array](https://www.npmjs.com/package/d3-array/v/3.2.5) | 3.2.5 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-axis](https://www.npmjs.com/package/d3-axis/v/3.0.1) | 3.0.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-brush](https://www.npmjs.com/package/d3-brush/v/3.0.1) | 3.0.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-chord](https://www.npmjs.com/package/d3-chord/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-color](https://www.npmjs.com/package/d3-color/v/3.1.1) | 3.1.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-contour](https://www.npmjs.com/package/d3-contour/v/4.0.3) | 4.0.3 | 2012-2026 Mike Bostock | [ISC](license/npm/d3-contour.txt) |
| [d3-delaunay](https://www.npmjs.com/package/d3-delaunay/v/6.0.6) | 6.0.6 | 2018-2026 Observable, Inc. / 2021 Mapbox | [ISC](license/npm/d3-delaunay.txt) |
| [d3-dispatch](https://www.npmjs.com/package/d3-dispatch/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-drag](https://www.npmjs.com/package/d3-drag/v/3.0.1) | 3.0.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-dsv](https://www.npmjs.com/package/d3-dsv/v/3.0.2) | 3.0.2 | 2013-2026 Mike Bostock | [ISC](license/npm/d3-dsv.txt) |
| [d3-ease](https://www.npmjs.com/package/d3-ease/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock / 2001 Robert Penner | [BSD-3-Clause](license/npm/d3-ease.txt) |
| [d3-fetch](https://www.npmjs.com/package/d3-fetch/v/3.0.2) | 3.0.2 | 2016-2026 Mike Bostock | [ISC](license/npm/d3-fetch.txt) |
| [d3-force](https://www.npmjs.com/package/d3-force/v/3.0.1) | 3.0.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-format](https://www.npmjs.com/package/d3-format/v/3.1.3) | 3.1.3 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-geo](https://www.npmjs.com/package/d3-geo/v/3.1.2) | 3.1.2 | 2010-2026 Mike Bostock | [ISC](license/npm/d3-geo.txt) |
| [d3-hierarchy](https://www.npmjs.com/package/d3-hierarchy/v/3.1.3) | 3.1.3 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-interpolate](https://www.npmjs.com/package/d3-interpolate/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-path](https://www.npmjs.com/package/d3-path/v/1.0.9) | 1.0.9 | 2015-2016 Mike Bostock | [BSD-3-Clause](license/npm/d3-path-1.0.9.txt) |
| [d3-path](https://www.npmjs.com/package/d3-path/v/3.1.1) | 3.1.1 | 2015-2026 Mike Bostock | [ISC](license/npm/d3-path-3.1.1.txt) |
| [d3-polygon](https://www.npmjs.com/package/d3-polygon/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-quadtree](https://www.npmjs.com/package/d3-quadtree/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-random](https://www.npmjs.com/package/d3-random/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-sankey](https://www.npmjs.com/package/d3-sankey/v/0.12.3) | 0.12.3 | 2015, Mike Bostock | [BSD-3-Clause](license/npm/d3-sankey.txt) |
| [d3-scale-chromatic](https://www.npmjs.com/package/d3-scale-chromatic/v/3.1.1) | 3.1.1 | 2010-2026 Mike Bostock | [ISC](license/npm/d3-scale-chromatic.txt) |
| [d3-scale](https://www.npmjs.com/package/d3-scale/v/4.0.3) | 4.0.3 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-selection](https://www.npmjs.com/package/d3-selection/v/3.0.1) | 3.0.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-shape](https://www.npmjs.com/package/d3-shape/v/1.3.7) | 1.3.7 | 2010-2015 Mike Bostock | [BSD-3-Clause](license/npm/d3-shape-1.3.7.txt) |
| [d3-shape](https://www.npmjs.com/package/d3-shape/v/3.2.1) | 3.2.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-time-format](https://www.npmjs.com/package/d3-time-format/v/4.1.1) | 4.1.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-time](https://www.npmjs.com/package/d3-time/v/3.1.1) | 3.1.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-timer](https://www.npmjs.com/package/d3-timer/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-transition](https://www.npmjs.com/package/d3-transition/v/3.0.2) | 3.0.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3-zoom](https://www.npmjs.com/package/d3-zoom/v/3.0.1) | 3.0.1 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [d3](https://www.npmjs.com/package/d3/v/7.9.2) | 7.9.2 | 2010-2026 Mike Bostock | [ISC](license/shared/ISC-2a6d2d5f32.txt) |
| [dagre-d3-es](https://www.npmjs.com/package/dagre-d3-es/v/7.0.14) | 7.0.14 | 2022-2024 Thibaut Lassalle, David Newell, Alois Klink, Sidharth Vinod and dagre-es contributors | [MIT](license/npm/dagre-d3-es.txt) |
| [data-urls](https://www.npmjs.com/package/data-urls/v/5.0.0) | 5.0.0 | Domenic Denicola | [MIT](license/shared/MIT-528eec83cb.txt) |
| [dayjs](https://www.npmjs.com/package/dayjs/v/1.11.23) | 1.11.23 | 2018-present, iamkun | [MIT](license/npm/dayjs.txt) |
| [de-indent](https://www.npmjs.com/package/de-indent/v/1.0.2) | 1.0.2 | 作者 Evan You | [MIT](license/npm/de-indent.txt) |
| [debug](https://www.npmjs.com/package/debug/v/4.4.3) | 4.4.3 | 2014-2017 TJ Holowaychuk / 2018-2021 Josh Junon | [MIT](license/npm/debug.txt) |
| [decimal.js](https://www.npmjs.com/package/decimal.js/v/10.6.0) | 10.6.0 | 2025 Michael Mclaughlin | [MIT](license/npm/decimal.js.txt) |
| [deep-eql](https://www.npmjs.com/package/deep-eql/v/5.0.2) | 5.0.2 | 2013 Jake Luer | [MIT](license/shared/MIT-e5aee0714b.txt) |
| [deep-is](https://www.npmjs.com/package/deep-is/v/0.1.4) | 0.1.4 | 2012, 2013 Thorsten Lorenz / 2012 James Halliday / 2009 Thomas Robinson | [MIT](license/npm/deep-is.txt) |
| [defu](https://www.npmjs.com/package/defu/v/6.1.7) | 6.1.7 | Pooya Parsa | [MIT](license/shared/MIT-46231df5a7.txt) |
| [delaunator](https://www.npmjs.com/package/delaunator/v/5.1.0) | 5.1.0 | 2026, Mapbox | [ISC](license/npm/delaunator.txt) |
| [delayed-stream](https://www.npmjs.com/package/delayed-stream/v/1.0.0) | 1.0.0 | 2011 Debuggable Limited | [MIT](license/shared/MIT-47eb8ca82c.txt) |
| [dequal](https://www.npmjs.com/package/dequal/v/2.0.3) | 2.0.3 | Luke Edwards | [MIT](license/npm/dequal.txt) |
| [detect-libc](https://www.npmjs.com/package/detect-libc/v/2.1.2) | 2.1.2 | 作者 Lovell Fuller | [Apache-2.0](license/npm/detect-libc.txt) |
| [devlop](https://www.npmjs.com/package/devlop/v/1.1.0) | 1.1.0 | 2023 Titus Wormer | [MIT](license/npm/devlop.txt) |
| [dunder-proto](https://www.npmjs.com/package/dunder-proto/v/1.0.1) | 1.0.1 | 2024 ECMAScript Shims | [MIT](license/shared/MIT-2b770a704c.txt) |
| [editorconfig](https://www.npmjs.com/package/editorconfig/v/3.0.2) | 3.0.2 | 2012 EditorConfig Team | [MIT](license/npm/editorconfig.txt) |
| [enhanced-resolve](https://www.npmjs.com/package/enhanced-resolve/v/5.27.2) | 5.27.2 | JS Foundation and other contributors | [MIT](license/npm/enhanced-resolve.txt) |
| [entities](https://www.npmjs.com/package/entities/v/4.5.0) | 4.5.0 | Felix Böhm | [BSD-2-Clause](license/shared/BSD-2-Clause-cb99234594.txt) |
| [entities](https://www.npmjs.com/package/entities/v/6.0.1) | 6.0.1 | Felix Böhm | [BSD-2-Clause](license/shared/BSD-2-Clause-cb99234594.txt) |
| [entities](https://www.npmjs.com/package/entities/v/7.0.1) | 7.0.1 | Felix Böhm | [BSD-2-Clause](license/shared/BSD-2-Clause-cb99234594.txt) |
| [es-define-property](https://www.npmjs.com/package/es-define-property/v/1.0.1) | 1.0.1 | 2024 Jordan Harband | [MIT](license/shared/MIT-5e325595b4.txt) |
| [es-errors](https://www.npmjs.com/package/es-errors/v/1.3.0) | 1.3.0 | 2024 Jordan Harband | [MIT](license/shared/MIT-5e325595b4.txt) |
| [es-module-lexer](https://www.npmjs.com/package/es-module-lexer/v/1.7.0) | 1.7.0 | 2018-2022 Guy Bedford | [MIT](license/npm/es-module-lexer.txt) |
| [es-object-atoms](https://www.npmjs.com/package/es-object-atoms/v/1.1.2) | 1.1.2 | 2024 Jordan Harband | [MIT](license/shared/MIT-5e325595b4.txt) |
| [es-set-tostringtag](https://www.npmjs.com/package/es-set-tostringtag/v/2.1.0) | 2.1.0 | 2022 ECMAScript Shims | [MIT](license/npm/es-set-tostringtag.txt) |
| [es-toolkit](https://www.npmjs.com/package/es-toolkit/v/1.54.0) | 1.54.0 | 2024 Viva Republica, Inc | [MIT](license/npm/es-toolkit.txt) |
| [esbuild](https://www.npmjs.com/package/esbuild/v/0.25.12) | 0.25.12 | 2020 Evan Wallace | [MIT](license/npm/esbuild.txt) |
| [escape-string-regexp](https://www.npmjs.com/package/escape-string-regexp/v/4.0.0) | 4.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [eslint-scope](https://www.npmjs.com/package/eslint-scope/v/7.2.2) | 7.2.2 | JS Foundation and other contributors, / 2012-2013 Yusuke Suzuki and other contributors | [BSD-2-Clause](license/npm/eslint-scope.txt) |
| [eslint-scope](https://www.npmjs.com/package/eslint-scope/v/8.4.0) | 8.4.0 | JS Foundation and other contributors, / 2012-2013 Yusuke Suzuki and other contributors | [BSD-2-Clause](license/npm/eslint-scope.txt) |
| [eslint-visitor-keys](https://www.npmjs.com/package/eslint-visitor-keys/v/3.4.3) | 3.4.3 | Contributors | [Apache-2.0](license/npm/eslint-visitor-keys.txt) |
| [eslint-visitor-keys](https://www.npmjs.com/package/eslint-visitor-keys/v/4.2.1) | 4.2.1 | Contributors | [Apache-2.0](license/npm/eslint-visitor-keys.txt) |
| [eslint-visitor-keys](https://www.npmjs.com/package/eslint-visitor-keys/v/5.0.1) | 5.0.1 | Contributors | [Apache-2.0](license/npm/eslint-visitor-keys.txt) |
| [espree](https://www.npmjs.com/package/espree/v/10.4.0) | 10.4.0 | Open JS Foundation | [BSD-2-Clause](license/npm/espree.txt) |
| [espree](https://www.npmjs.com/package/espree/v/9.6.1) | 9.6.1 | Open JS Foundation | [BSD-2-Clause](license/npm/espree.txt) |
| [esquery](https://www.npmjs.com/package/esquery/v/1.7.0) | 1.7.0 | 2013, Joel Feenstra | [BSD-3-Clause](license/npm/esquery.txt) |
| [esrecurse](https://www.npmjs.com/package/esrecurse/v/4.3.0) | 4.3.0 | 2014 Yusuke Suzuki | [BSD-2-Clause](license/npm/esrecurse.txt) |
| [estraverse](https://www.npmjs.com/package/estraverse/v/5.3.0) | 5.3.0 | Yusuke Suzuki、Ariya Hidayat | [BSD-2-Clause](license/npm/estraverse.txt) |
| [estree-walker](https://www.npmjs.com/package/estree-walker/v/2.0.2) | 2.0.2 | 2015-20 these people | [MIT](license/npm/estree-walker.txt) |
| [estree-walker](https://www.npmjs.com/package/estree-walker/v/3.0.3) | 3.0.3 | 2015-20 these people | [MIT](license/npm/estree-walker.txt) |
| [esutils](https://www.npmjs.com/package/esutils/v/2.0.3) | 2.0.3 | Yusuke Suzuki、Ivan Nikulin | [BSD-2-Clause](license/npm/esutils.txt) |
| [expect-type](https://www.npmjs.com/package/expect-type/v/1.4.0) | 1.4.0 | 2024 Misha Kaletsky | [Apache-2.0](license/npm/expect-type.txt) |
| [fast-deep-equal](https://www.npmjs.com/package/fast-deep-equal/v/3.1.3) | 3.1.3 | 2017 Evgeny Poberezkin | [MIT](license/shared/MIT-7bf9b2de73.txt) |
| [fast-json-stable-stringify](https://www.npmjs.com/package/fast-json-stable-stringify/v/2.1.0) | 2.1.0 | 2017 Evgeny Poberezkin / 2013 James Halliday | [MIT](license/npm/fast-json-stable-stringify.txt) |
| [fast-levenshtein](https://www.npmjs.com/package/fast-levenshtein/v/2.0.6) | 2.0.6 | 2013 Ramesh Nair | [MIT](license/npm/fast-levenshtein.txt) |
| [fastdom](https://www.npmjs.com/package/fastdom/v/1.0.12) | 1.0.12 | 2016 Wilson Page | [MIT](license/npm/fastdom.txt) |
| [fdir](https://www.npmjs.com/package/fdir/v/6.5.0) | 6.5.0 | 2023 Abdullah Atta | [MIT](license/npm/fdir.txt) |
| [file-entry-cache](https://www.npmjs.com/package/file-entry-cache/v/8.0.0) | 8.0.0 | Roy Riojas & Jared Wray | [MIT](license/npm/file-entry-cache.txt) |
| [find-up](https://www.npmjs.com/package/find-up/v/5.0.0) | 5.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [flat-cache](https://www.npmjs.com/package/flat-cache/v/4.0.1) | 4.0.1 | Roy Riojas and Jared Wray | [MIT](license/npm/flat-cache.txt) |
| [flatted](https://www.npmjs.com/package/flatted/v/3.6.1) | 3.6.1 | 2018-2020, Andrea Giammarchi, @WebReflection | [ISC](license/npm/flatted.txt) |
| [follow-redirects](https://www.npmjs.com/package/follow-redirects/v/1.16.3) | 1.16.3 | 2014–present Olivier Lalonde , James Talmage , Ruben Verborgh | [MIT](license/npm/follow-redirects.txt) |
| [form-data](https://www.npmjs.com/package/form-data/v/4.0.7) | 4.0.7 | 2012 Felix Geisendörfer and contributors | [MIT](license/npm/form-data.txt) |
| [fsevents](https://www.npmjs.com/package/fsevents/v/2.3.3) | 2.3.3 | 2010-2020 by Philipp Dunkel, Ben Noordhuis, Elan Shankar, Paul Miller | [MIT](license/npm/fsevents.txt) |
| [function-bind](https://www.npmjs.com/package/function-bind/v/1.1.2) | 1.1.2 | 2013 Raynos | [MIT](license/npm/function-bind.txt) |
| [get-intrinsic](https://www.npmjs.com/package/get-intrinsic/v/1.3.0) | 1.3.0 | 2020 Jordan Harband | [MIT](license/npm/get-intrinsic.txt) |
| [get-proto](https://www.npmjs.com/package/get-proto/v/1.0.1) | 1.0.1 | 2025 Jordan Harband | [MIT](license/npm/get-proto.txt) |
| [glob-parent](https://www.npmjs.com/package/glob-parent/v/6.0.2) | 6.0.2 | 2015, 2019 Elan Shanker, 2021 Blaine Bublitz , Eric Schoffstall and other contributors | [ISC](license/npm/glob-parent.txt) |
| [glob](https://www.npmjs.com/package/glob/v/13.0.7) | 13.0.7 | 作者 Isaac Z. Schlueter | [BlueOak-1.0.0](license/npm/glob.txt) |
| [globals](https://www.npmjs.com/package/globals/v/13.24.0) | 13.24.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [globals](https://www.npmjs.com/package/globals/v/14.0.0) | 14.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [gopd](https://www.npmjs.com/package/gopd/v/1.2.0) | 1.2.0 | 2022 Jordan Harband | [MIT](license/npm/gopd.txt) |
| [graceful-fs](https://www.npmjs.com/package/graceful-fs/v/4.2.12) | 4.2.12 | 未单列 | [BlueOak-1.0.0](license/shared/BlueOak-1.0.0-8a1af140fd.txt) |
| [hachure-fill](https://www.npmjs.com/package/hachure-fill/v/0.5.2) | 0.5.2 | 2023 Preet Shihn | [MIT](license/npm/hachure-fill.txt) |
| [has-flag](https://www.npmjs.com/package/has-flag/v/4.0.0) | 4.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [has-symbols](https://www.npmjs.com/package/has-symbols/v/1.1.0) | 1.1.0 | 2016 Jordan Harband | [MIT](license/npm/has-symbols.txt) |
| [has-tostringtag](https://www.npmjs.com/package/has-tostringtag/v/1.0.2) | 1.0.2 | 2021 Inspect JS | [MIT](license/npm/has-tostringtag.txt) |
| [hasown](https://www.npmjs.com/package/hasown/v/2.0.4) | 2.0.4 | Jordan Harband and contributors | [MIT](license/npm/hasown.txt) |
| [hast-util-to-html](https://www.npmjs.com/package/hast-util-to-html/v/9.0.7) | 9.0.7 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [hast-util-whitespace](https://www.npmjs.com/package/hast-util-whitespace/v/3.0.0) | 3.0.0 | 2016 Titus Wormer | [MIT](license/shared/MIT-ca4662cb5d.txt) |
| [he](https://www.npmjs.com/package/he/v/1.2.0) | 1.2.0 | Mathias Bynens | [MIT](license/shared/MIT-483acb265f.txt) |
| [hookable](https://www.npmjs.com/package/hookable/v/5.5.3) | 5.5.3 | Pooya Parsa | [MIT](license/npm/hookable.txt) |
| [html-encoding-sniffer](https://www.npmjs.com/package/html-encoding-sniffer/v/4.0.0) | 4.0.0 | Domenic Denicola | [MIT](license/shared/MIT-528eec83cb.txt) |
| [html-void-elements](https://www.npmjs.com/package/html-void-elements/v/3.0.0) | 3.0.0 | 2016 Titus Wormer | [MIT](license/shared/MIT-ca4662cb5d.txt) |
| [http-proxy-agent](https://www.npmjs.com/package/http-proxy-agent/v/7.0.2) | 7.0.2 | 2013 Nathan Rajlich | [MIT](license/shared/MIT-71368fd0f5.txt) |
| [https-proxy-agent](https://www.npmjs.com/package/https-proxy-agent/v/5.0.1) | 5.0.1 | 2013 Nathan Rajlich | [MIT](license/shared/MIT-a5f6715b87.txt) |
| [https-proxy-agent](https://www.npmjs.com/package/https-proxy-agent/v/7.0.6) | 7.0.6 | 2013 Nathan Rajlich | [MIT](license/shared/MIT-71368fd0f5.txt) |
| [iconv-lite](https://www.npmjs.com/package/iconv-lite/v/0.6.3) | 0.6.3 | 2011 Alexander Shtuchkin | [MIT](license/npm/iconv-lite.txt) |
| [ignore](https://www.npmjs.com/package/ignore/v/5.3.2) | 5.3.2 | 2013 Kael Zhang , contributors | [MIT](license/npm/ignore.txt) |
| [ignore](https://www.npmjs.com/package/ignore/v/7.0.17) | 7.0.17 | 2013 Kael Zhang , contributors | [MIT](license/npm/ignore.txt) |
| [import-fresh](https://www.npmjs.com/package/import-fresh/v/3.3.1) | 3.3.1 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [import-meta-resolve](https://www.npmjs.com/package/import-meta-resolve/v/4.2.0) | 4.2.0 | Titus Wormer | [MIT](license/npm/import-meta-resolve.txt) |
| [imurmurhash](https://www.npmjs.com/package/imurmurhash/v/0.1.4) | 0.1.4 | 2013 Gary Court, Jens Taylor | [MIT](license/npm/imurmurhash.txt) |
| [ini](https://www.npmjs.com/package/ini/v/1.3.8) | 1.3.8 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [internmap](https://www.npmjs.com/package/internmap/v/1.0.1) | 1.0.1 | 2021 Mike Bostock | [ISC](license/npm/internmap.txt) |
| [internmap](https://www.npmjs.com/package/internmap/v/2.0.3) | 2.0.3 | 2021 Mike Bostock | [ISC](license/npm/internmap.txt) |
| [is-extglob](https://www.npmjs.com/package/is-extglob/v/2.1.1) | 2.1.1 | 2014-2016, Jon Schlinkert | [MIT](license/shared/MIT-73b5283588.txt) |
| [is-glob](https://www.npmjs.com/package/is-glob/v/4.0.3) | 4.0.3 | 2014-2017, Jon Schlinkert | [MIT](license/npm/is-glob.txt) |
| [is-potential-custom-element-name](https://www.npmjs.com/package/is-potential-custom-element-name/v/1.0.1) | 1.0.1 | Mathias Bynens | [MIT](license/shared/MIT-483acb265f.txt) |
| [isexe](https://www.npmjs.com/package/isexe/v/2.0.0) | 2.0.0 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [jiti](https://www.npmjs.com/package/jiti/v/2.7.0) | 2.7.0 | Pooya Parsa | [MIT](license/shared/MIT-46231df5a7.txt) |
| [js-beautify](https://www.npmjs.com/package/js-beautify/v/2.0.3) | 2.0.3 | 2007-2018 Einar Lielmanis, Liam Newman, and contributors | [MIT](license/npm/js-beautify.txt) |
| [js-cookie](https://www.npmjs.com/package/js-cookie/v/3.0.8) | 3.0.8 | 2018 2018 Klaus Hartl, Fagner Brack, GitHub Contributors | [MIT](license/npm/js-cookie.txt) |
| [js-tokens](https://www.npmjs.com/package/js-tokens/v/9.0.1) | 9.0.1 | 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024 Simon Lydell | [MIT](license/npm/js-tokens.txt) |
| [js-yaml](https://www.npmjs.com/package/js-yaml/v/4.3.3) | 4.3.3 | 2011-2015 by Vitaly Puzrin | [MIT](license/npm/js-yaml.txt) |
| [json-buffer](https://www.npmjs.com/package/json-buffer/v/3.0.1) | 3.0.1 | 2013 Dominic Tarr | [MIT](license/npm/json-buffer.txt) |
| [json-schema-traverse](https://www.npmjs.com/package/json-schema-traverse/v/0.4.1) | 0.4.1 | 2017 Evgeny Poberezkin | [MIT](license/shared/MIT-7bf9b2de73.txt) |
| [json-stable-stringify-without-jsonify](https://www.npmjs.com/package/json-stable-stringify-without-jsonify/v/1.0.1) | 1.0.1 | 作者 James Halliday | [MIT](license/shared/MIT-435a6722c7.txt) |
| [keyv](https://www.npmjs.com/package/keyv/v/4.5.4) | 4.5.4 | Jared Wray | [MIT](license/npm/keyv.txt) |
| [khroma](https://www.npmjs.com/package/khroma/v/2.1.0) | 2.1.0 | 2019-present Fabio Spampinato, Andrew Maney | [MIT](license/npm/khroma.txt) |
| [layout-base](https://www.npmjs.com/package/layout-base/v/1.0.2) | 1.0.2 | 2019 iVis@Bilkent | [MIT](license/npm/layout-base.txt) |
| [layout-base](https://www.npmjs.com/package/layout-base/v/2.0.1) | 2.0.1 | 2019 iVis@Bilkent | [MIT](license/npm/layout-base.txt) |
| [levn](https://www.npmjs.com/package/levn/v/0.4.1) | 0.4.1 | George Zahariev | [MIT](license/shared/MIT-b9eb082c39.txt) |
| [lightningcss-android-arm64](https://www.npmjs.com/package/lightningcss-android-arm64/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-darwin-arm64](https://www.npmjs.com/package/lightningcss-darwin-arm64/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-darwin-x64](https://www.npmjs.com/package/lightningcss-darwin-x64/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-freebsd-x64](https://www.npmjs.com/package/lightningcss-freebsd-x64/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-linux-arm-gnueabihf](https://www.npmjs.com/package/lightningcss-linux-arm-gnueabihf/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-linux-arm64-gnu](https://www.npmjs.com/package/lightningcss-linux-arm64-gnu/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-linux-arm64-musl](https://www.npmjs.com/package/lightningcss-linux-arm64-musl/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-linux-x64-gnu](https://www.npmjs.com/package/lightningcss-linux-x64-gnu/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-linux-x64-musl](https://www.npmjs.com/package/lightningcss-linux-x64-musl/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-win32-arm64-msvc](https://www.npmjs.com/package/lightningcss-win32-arm64-msvc/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss-win32-x64-msvc](https://www.npmjs.com/package/lightningcss-win32-x64-msvc/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [lightningcss](https://www.npmjs.com/package/lightningcss/v/1.33.0) | 1.33.0 | 未单列 | [MPL-2.0](license/npm/lightningcss.txt) |
| [linkify-it](https://www.npmjs.com/package/linkify-it/v/5.0.2) | 5.0.2 | 2015 Vitaly Puzrin | [MIT](license/npm/linkify-it.txt) |
| [locate-path](https://www.npmjs.com/package/locate-path/v/6.0.0) | 6.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [lodash-es](https://www.npmjs.com/package/lodash-es/v/4.18.1) | 4.18.1 | OpenJS Foundation and other contributors | [MIT](license/shared/MIT-f71e8ed126.txt) |
| [lodash.merge](https://www.npmjs.com/package/lodash.merge/v/4.6.2) | 4.6.2 | OpenJS Foundation and other contributors | [MIT](license/shared/MIT-f71e8ed126.txt) |
| [lodash](https://www.npmjs.com/package/lodash/v/4.18.1) | 4.18.1 | OpenJS Foundation and other contributors | [MIT](license/shared/MIT-f71e8ed126.txt) |
| [loupe](https://www.npmjs.com/package/loupe/v/3.2.1) | 3.2.1 | 2011-2013 Jake Luer | [MIT](license/npm/loupe.txt) |
| [lru-cache](https://www.npmjs.com/package/lru-cache/v/10.4.3) | 10.4.3 | 2010-2023 Isaac Z. Schlueter and Contributors | [ISC](license/npm/lru-cache-10.4.3.txt) |
| [lru-cache](https://www.npmjs.com/package/lru-cache/v/11.6.0) | 11.6.0 | 作者 Isaac Z. Schlueter | [BlueOak-1.0.0](license/shared/BlueOak-1.0.0-8a1af140fd.txt) |
| [magic-string](https://www.npmjs.com/package/magic-string/v/0.30.21) | 0.30.21 | 2018 Rich Harris | [MIT](license/npm/magic-string.txt) |
| [magic-string](https://www.npmjs.com/package/magic-string/v/1.4.5) | 1.4.5 | 2018 Rich Harris | [MIT](license/npm/magic-string.txt) |
| [marked](https://www.npmjs.com/package/marked/v/16.4.2) | 16.4.2 | 2018+, MarkedJS / 2011-2018, Christopher Jeffrey | [MIT](license/npm/marked.txt) |
| [math-intrinsics](https://www.npmjs.com/package/math-intrinsics/v/1.1.0) | 1.1.0 | 2024 ECMAScript Shims | [MIT](license/shared/MIT-2b770a704c.txt) |
| [mdast-util-to-hast](https://www.npmjs.com/package/mdast-util-to-hast/v/13.2.2) | 13.2.2 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [mdurl](https://www.npmjs.com/package/mdurl/v/2.1.0) | 2.1.0 | 2015 Vitaly Puzrin, Alex Kocharin | [MIT](license/npm/mdurl-2.1.0.txt) |
| [micromark-util-character](https://www.npmjs.com/package/micromark-util-character/v/2.1.1) | 2.1.1 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [micromark-util-encode](https://www.npmjs.com/package/micromark-util-encode/v/2.0.1) | 2.0.1 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [micromark-util-sanitize-uri](https://www.npmjs.com/package/micromark-util-sanitize-uri/v/2.0.1) | 2.0.1 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [micromark-util-symbol](https://www.npmjs.com/package/micromark-util-symbol/v/2.0.1) | 2.0.1 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [micromark-util-types](https://www.npmjs.com/package/micromark-util-types/v/2.0.3) | 2.0.3 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [mime-db](https://www.npmjs.com/package/mime-db/v/1.52.0) | 1.52.0 | 2014 Jonathan Ong / 2015-2022 Douglas Christopher Wilson | [MIT](license/npm/mime-db.txt) |
| [mime-types](https://www.npmjs.com/package/mime-types/v/2.1.35) | 2.1.35 | 2014 Jonathan Ong / 2015 Douglas Christopher Wilson | [MIT](license/npm/mime-types.txt) |
| [minimatch](https://www.npmjs.com/package/minimatch/v/10.2.6) | 10.2.6 | 作者 Isaac Z. Schlueter | [BlueOak-1.0.0](license/npm/minimatch-10.2.6.txt) |
| [minimatch](https://www.npmjs.com/package/minimatch/v/11.0.13) | 11.0.13 | 作者 Isaac Z. Schlueter | [BlueOak-1.0.0](license/npm/minimatch-10.2.6.txt) |
| [minimatch](https://www.npmjs.com/package/minimatch/v/3.1.5) | 3.1.5 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [minimatch](https://www.npmjs.com/package/minimatch/v/9.0.9) | 9.0.9 | 2011-2023 Isaac Z. Schlueter and Contributors | [ISC](license/npm/minimatch-9.0.9.txt) |
| [minipass](https://www.npmjs.com/package/minipass/v/7.1.3) | 7.1.3 | 作者 Isaac Z. Schlueter | [BlueOak-1.0.0](license/shared/BlueOak-1.0.0-8a1af140fd.txt) |
| [mitt](https://www.npmjs.com/package/mitt/v/3.0.1) | 3.0.1 | 2021 Jason Miller | [MIT](license/npm/mitt.txt) |
| [ms](https://www.npmjs.com/package/ms/v/2.1.3) | 2.1.3 | 2020 Vercel, Inc | [MIT](license/npm/ms.txt) |
| [muggle-string](https://www.npmjs.com/package/muggle-string/v/0.4.1) | 0.4.1 | 2022-present Johnson Chu | [MIT](license/npm/muggle-string.txt) |
| [nanoid](https://www.npmjs.com/package/nanoid/v/3.3.20) | 3.3.20 | 2017 Andrey Sitnik | [MIT](license/npm/nanoid.txt) |
| [natural-compare](https://www.npmjs.com/package/natural-compare/v/1.4.0) | 1.4.0 | 2012-2015 Lauri Rooden | [MIT](license/npm/natural-compare.txt) |
| [nopt](https://www.npmjs.com/package/nopt/v/10.0.1) | 10.0.1 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [nth-check](https://www.npmjs.com/package/nth-check/v/2.1.1) | 2.1.1 | Felix Böhm | [BSD-2-Clause](license/shared/BSD-2-Clause-cb99234594.txt) |
| [nwsapi](https://www.npmjs.com/package/nwsapi/v/2.2.28) | 2.2.28 | 2007-2026 Diego Perini | [MIT](license/npm/nwsapi.txt) |
| [ohash](https://www.npmjs.com/package/ohash/v/2.0.12) | 2.0.12 | Pooya Parsa | [MIT](license/shared/MIT-46231df5a7.txt) |
| [oniguruma-parser](https://www.npmjs.com/package/oniguruma-parser/v/0.12.2) | 0.12.2 | 2025-2026 Steven Levithan | [MIT](license/npm/oniguruma-parser.txt) |
| [oniguruma-to-es](https://www.npmjs.com/package/oniguruma-to-es/v/4.3.6) | 4.3.6 | 2024-2026 Steven Levithan | [MIT](license/npm/oniguruma-to-es.txt) |
| [optionator](https://www.npmjs.com/package/optionator/v/0.9.4) | 0.9.4 | George Zahariev | [MIT](license/shared/MIT-b9eb082c39.txt) |
| [p-limit](https://www.npmjs.com/package/p-limit/v/3.1.0) | 3.1.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [p-locate](https://www.npmjs.com/package/p-locate/v/5.0.0) | 5.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [package-manager-detector](https://www.npmjs.com/package/package-manager-detector/v/1.10.0) | 1.10.0 | 2020-PRESENT Anthony Fu | [MIT](license/npm/package-manager-detector.txt) |
| [parent-module](https://www.npmjs.com/package/parent-module/v/1.0.1) | 1.0.1 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [parse5](https://www.npmjs.com/package/parse5/v/7.3.0) | 7.3.0 | 2013-2019 Ivan Nikulin | [MIT](license/npm/parse5.txt) |
| [path-browserify](https://www.npmjs.com/package/path-browserify/v/1.0.1) | 1.0.1 | 2013 James Halliday | [MIT](license/npm/path-browserify.txt) |
| [path-data-parser](https://www.npmjs.com/package/path-data-parser/v/0.1.0) | 0.1.0 | 2020 Preet Shihn | [MIT](license/shared/MIT-e9754a00ae.txt) |
| [path-exists](https://www.npmjs.com/package/path-exists/v/4.0.0) | 4.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [path-key](https://www.npmjs.com/package/path-key/v/3.1.1) | 3.1.1 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [path-scurry](https://www.npmjs.com/package/path-scurry/v/2.0.2) | 2.0.2 | 作者 Isaac Z. Schlueter | [BlueOak-1.0.0](license/shared/BlueOak-1.0.0-8a1af140fd.txt) |
| [pathe](https://www.npmjs.com/package/pathe/v/2.0.3) | 2.0.3 | Pooya Parsa - Daniel Roe | [MIT](license/npm/pathe.txt) |
| [pathval](https://www.npmjs.com/package/pathval/v/2.0.1) | 2.0.1 | 2011-2013 Jake Luer | [MIT](license/npm/pathval.txt) |
| [perfect-debounce](https://www.npmjs.com/package/perfect-debounce/v/1.0.0) | 1.0.0 | Pooya Parsa | [MIT](license/shared/MIT-46231df5a7.txt) |
| [picocolors](https://www.npmjs.com/package/picocolors/v/1.1.1) | 1.1.1 | 2021-2024 Oleksii Raspopov, Kostiantyn Denysov, Anton Verinov | [ISC](license/npm/picocolors.txt) |
| [picomatch](https://www.npmjs.com/package/picomatch/v/4.0.7) | 4.0.7 | 2017-present, Jon Schlinkert | [MIT](license/npm/picomatch.txt) |
| [points-on-curve](https://www.npmjs.com/package/points-on-curve/v/0.2.0) | 0.2.0 | 2020 Preet Shihn | [MIT](license/shared/MIT-e9754a00ae.txt) |
| [points-on-path](https://www.npmjs.com/package/points-on-path/v/0.2.1) | 0.2.1 | 2020 Preet | [MIT](license/npm/points-on-path.txt) |
| [postcss-selector-parser](https://www.npmjs.com/package/postcss-selector-parser/v/6.1.6) | 6.1.6 | Ben Briggs | [MIT](license/npm/postcss-selector-parser.txt) |
| [postcss](https://www.npmjs.com/package/postcss/v/8.5.35) | 8.5.35 | 2013 Andrey Sitnik | [MIT](license/npm/postcss.txt) |
| [prelude-ls](https://www.npmjs.com/package/prelude-ls/v/1.2.1) | 1.2.1 | George Zahariev | [MIT](license/shared/MIT-b9eb082c39.txt) |
| [property-information](https://www.npmjs.com/package/property-information/v/7.2.0) | 7.2.0 | Titus Wormer | [MIT](license/shared/MIT-5d06982660.txt) |
| [proto-list](https://www.npmjs.com/package/proto-list/v/1.2.4) | 1.2.4 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [punycode.js](https://www.npmjs.com/package/punycode.js/v/2.3.1) | 2.3.1 | Mathias Bynens | [MIT](license/shared/MIT-483acb265f.txt) |
| [punycode](https://www.npmjs.com/package/punycode/v/2.3.1) | 2.3.1 | Mathias Bynens | [MIT](license/shared/MIT-483acb265f.txt) |
| [regex-recursion](https://www.npmjs.com/package/regex-recursion/v/6.0.2) | 6.0.2 | 2025 Steven Levithan | [MIT](license/shared/MIT-3d19c2b624.txt) |
| [regex-utilities](https://www.npmjs.com/package/regex-utilities/v/2.3.0) | 2.3.0 | 2024 Steven Levithan | [MIT](license/npm/regex-utilities.txt) |
| [regex](https://www.npmjs.com/package/regex/v/6.1.0) | 6.1.0 | 2025 Steven Levithan | [MIT](license/shared/MIT-3d19c2b624.txt) |
| [resolve-from](https://www.npmjs.com/package/resolve-from/v/4.0.0) | 4.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [rfdc](https://www.npmjs.com/package/rfdc/v/1.4.1) | 1.4.1 | 2019 "David Mark Clements " | [MIT](license/npm/rfdc.txt) |
| [robust-predicates](https://www.npmjs.com/package/robust-predicates/v/3.0.3) | 3.0.3 | Unlicense 公共领域声明 | [Unlicense](license/npm/robust-predicates.txt) |
| [rollup](https://www.npmjs.com/package/rollup/v/4.71.0) | 4.71.0 | 2017 Rollup contributors | [MIT](license/npm/rollup.txt) |
| [roughjs](https://www.npmjs.com/package/roughjs/v/4.6.6) | 4.6.6 | 2019 Preet Shihn | [MIT](license/npm/roughjs.txt) |
| [rrweb-cssom](https://www.npmjs.com/package/rrweb-cssom/v/0.8.0) | 0.8.0 | Nikita Vasilyev | [MIT](license/npm/rrweb-cssom.txt) |
| [rw](https://www.npmjs.com/package/rw/v/1.3.3) | 1.3.3 | 2014-2016, Michael Bostock | [BSD-3-Clause](license/npm/rw.txt) |
| [safer-buffer](https://www.npmjs.com/package/safer-buffer/v/2.1.2) | 2.1.2 | 2018 Nikita Skovoroda | [MIT](license/npm/safer-buffer.txt) |
| [saxes](https://www.npmjs.com/package/saxes/v/6.0.0) | 6.0.0 | Contributors | [ISC](license/npm/saxes.txt) |
| [semver](https://www.npmjs.com/package/semver/v/7.8.6) | 7.8.6 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [shebang-command](https://www.npmjs.com/package/shebang-command/v/2.0.0) | 2.0.0 | Kevin Mårtensson (github.com/kevva) | [MIT](license/npm/shebang-command.txt) |
| [shebang-regex](https://www.npmjs.com/package/shebang-regex/v/3.0.0) | 3.0.0 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [siginfo](https://www.npmjs.com/package/siginfo/v/2.0.0) | 2.0.0 | 2017, Emil Bay | [ISC](license/npm/siginfo.txt) |
| [source-map-js](https://www.npmjs.com/package/source-map-js/v/1.3.0) | 1.3.0 | 2009-2011, Mozilla Foundation and contributors | [BSD-3-Clause](license/npm/source-map-js.txt) |
| [space-separated-tokens](https://www.npmjs.com/package/space-separated-tokens/v/2.0.2) | 2.0.2 | 2016 Titus Wormer | [MIT](license/shared/MIT-ca4662cb5d.txt) |
| [speakingurl](https://www.npmjs.com/package/speakingurl/v/14.0.1) | 14.0.1 | 2013-2017 Sascha Droste | [BSD-3-Clause](license/npm/speakingurl.txt) |
| [stackback](https://www.npmjs.com/package/stackback/v/0.0.2) | 0.0.2 | 作者 Roman Shtylman · 含 2012 V8 project authors | [MIT / BSD-3-Clause](license/npm/stackback.txt) |
| [std-env](https://www.npmjs.com/package/std-env/v/3.10.0) | 3.10.0 | Pooya Parsa | [MIT](license/shared/MIT-46231df5a7.txt) |
| [strictdom](https://www.npmjs.com/package/strictdom/v/1.0.1) | 1.0.1 | 2013 Wilson Page | [MIT](license/npm/strictdom.txt) |
| [stringify-entities](https://www.npmjs.com/package/stringify-entities/v/4.0.5) | 4.0.5 | Titus Wormer | [MIT](license/shared/MIT-5d06982660.txt) |
| [strip-json-comments](https://www.npmjs.com/package/strip-json-comments/v/3.1.1) | 3.1.1 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [strip-literal](https://www.npmjs.com/package/strip-literal/v/3.1.0) | 3.1.0 | 2022 Anthony Fu | [MIT](license/npm/strip-literal.txt) |
| [stylis](https://www.npmjs.com/package/stylis/v/4.4.0) | 4.4.0 | 2016-present Sultan Tarimo | [MIT](license/npm/stylis.txt) |
| [superjson](https://www.npmjs.com/package/superjson/v/2.2.7) | 2.2.7 | 2020 Simon Knott and superjson contributors | [MIT](license/npm/superjson.txt) |
| [supports-color](https://www.npmjs.com/package/supports-color/v/7.2.0) | 7.2.0 | Sindre Sorhus | [MIT](license/shared/MIT-48da2f39e1.txt) |
| [symbol-tree](https://www.npmjs.com/package/symbol-tree/v/3.2.4) | 3.2.4 | 2015 Joris van der Wel | [MIT](license/npm/symbol-tree.txt) |
| [tapable](https://www.npmjs.com/package/tapable/v/2.3.6) | 2.3.6 | JS Foundation and other contributors | [MIT](license/npm/tapable.txt) |
| [tinybench](https://www.npmjs.com/package/tinybench/v/2.9.0) | 2.9.0 | 2022 Tinylibs | [MIT](license/shared/MIT-cebc084d54.txt) |
| [tinyexec](https://www.npmjs.com/package/tinyexec/v/0.3.2) | 0.3.2 | 2024 Tinylibs | [MIT](license/npm/tinyexec.txt) |
| [tinyexec](https://www.npmjs.com/package/tinyexec/v/1.5.1) | 1.5.1 | 2024 Tinylibs | [MIT](license/npm/tinyexec.txt) |
| [tinyglobby](https://www.npmjs.com/package/tinyglobby/v/0.2.17) | 0.2.17 | 2024 Madeline Gurriarán | [MIT](license/npm/tinyglobby.txt) |
| [tinypool](https://www.npmjs.com/package/tinypool/v/1.1.1) | 1.1.1 | 2020 James M Snell and the Piscina contributors | [MIT](license/npm/tinypool.txt) |
| [tinyrainbow](https://www.npmjs.com/package/tinyrainbow/v/2.0.0) | 2.0.0 | 2022 Tinylibs | [MIT](license/shared/MIT-cebc084d54.txt) |
| [tinyspy](https://www.npmjs.com/package/tinyspy/v/4.0.6) | 4.0.6 | 2022 Tinylibs | [MIT](license/shared/MIT-cebc084d54.txt) |
| [tldts-core](https://www.npmjs.com/package/tldts-core/v/6.1.86) | 6.1.86 | 2017 Thomas Parisot, 2018 Rémi Berson | [MIT](license/shared/MIT-c64182d481.txt) |
| [tldts](https://www.npmjs.com/package/tldts/v/6.1.86) | 6.1.86 | 2017 Thomas Parisot, 2018 Rémi Berson | [MIT](license/shared/MIT-c64182d481.txt) |
| [tough-cookie](https://www.npmjs.com/package/tough-cookie/v/5.1.2) | 5.1.2 | 2015, Salesforce.com, Inc | [BSD-3-Clause](license/npm/tough-cookie.txt) |
| [tr46](https://www.npmjs.com/package/tr46/v/5.1.1) | 5.1.1 | Sebastian Mayr | [MIT](license/npm/tr46.txt) |
| [trim-lines](https://www.npmjs.com/package/trim-lines/v/3.0.1) | 3.0.1 | 2015 Titus Wormer | [MIT](license/npm/trim-lines.txt) |
| [ts-api-utils](https://www.npmjs.com/package/ts-api-utils/v/2.5.0) | 2.5.0 | 作者 JoshuaKGoldberg | [MIT](license/npm/ts-api-utils.txt) |
| [ts-dedent](https://www.npmjs.com/package/ts-dedent/v/2.3.0) | 2.3.0 | 2018 Tamino Martinius | [MIT](license/npm/ts-dedent.txt) |
| [tslib](https://www.npmjs.com/package/tslib/v/2.9.1) | 2.9.1 | Microsoft Corporation | [0BSD](license/npm/tslib.txt) |
| [type-check](https://www.npmjs.com/package/type-check/v/0.4.0) | 0.4.0 | George Zahariev | [MIT](license/shared/MIT-b9eb082c39.txt) |
| [type-fest](https://www.npmjs.com/package/type-fest/v/0.20.2) | 0.20.2 | Sindre Sorhus | [MIT OR CC0-1.0](license/npm/type-fest.txt) |
| [uc.micro](https://www.npmjs.com/package/uc.micro/v/2.1.0) | 2.1.0 | Mathias Bynens | [MIT](license/shared/MIT-483acb265f.txt) |
| [undici-types](https://www.npmjs.com/package/undici-types/v/6.21.0) | 6.21.0 | Matteo Collina and Undici contributors | [MIT](license/npm/undici-types.txt) |
| [unist-util-is](https://www.npmjs.com/package/unist-util-is/v/6.0.1) | 6.0.1 | 2015 Titus Wormer | [MIT](license/npm/unist-util-is.txt) |
| [unist-util-position](https://www.npmjs.com/package/unist-util-position/v/5.0.0) | 5.0.0 | 2015 Titus Wormer | [MIT](license/shared/MIT-63cb98b3f6.txt) |
| [unist-util-stringify-position](https://www.npmjs.com/package/unist-util-stringify-position/v/4.0.0) | 4.0.0 | 2016 Titus Wormer | [MIT](license/shared/MIT-ca4662cb5d.txt) |
| [unist-util-visit-parents](https://www.npmjs.com/package/unist-util-visit-parents/v/6.1.0) | 6.1.0 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [unist-util-visit](https://www.npmjs.com/package/unist-util-visit/v/5.2.0) | 5.2.0 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [uri-js](https://www.npmjs.com/package/uri-js/v/4.4.1) | 4.4.1 | 2011 Gary Court | [BSD-2-Clause](license/npm/uri-js.txt) |
| [util-deprecate](https://www.npmjs.com/package/util-deprecate/v/1.0.2) | 1.0.2 | 2014 Nathan Rajlich | [MIT](license/npm/util-deprecate.txt) |
| [uuid](https://www.npmjs.com/package/uuid/v/14.0.3) | 14.0.3 | 2010-2020 Robert Kieffer and other contributors | [MIT](license/npm/uuid.txt) |
| [vfile-message](https://www.npmjs.com/package/vfile-message/v/4.0.4) | 4.0.4 | Titus Wormer | [MIT](license/shared/MIT-dd1081884a.txt) |
| [vfile](https://www.npmjs.com/package/vfile/v/6.0.3) | 6.0.3 | 2015 Titus Wormer | [MIT](license/npm/vfile.txt) |
| [vite-node](https://www.npmjs.com/package/vite-node/v/3.2.4) | 3.2.4 | 2021-Present Vitest Team | [MIT](license/shared/MIT-ddc110f3b8.txt) |
| [vscode-uri](https://www.npmjs.com/package/vscode-uri/v/3.2.0) | 3.2.0 | Microsoft | [MIT](license/npm/vscode-uri.txt) |
| [vue-component-type-helpers](https://www.npmjs.com/package/vue-component-type-helpers/v/3.4.1) | 3.4.1 | 2023-present Johnson Chu | [MIT](license/npm/vue-component-type-helpers.txt) |
| [vue-eslint-parser](https://www.npmjs.com/package/vue-eslint-parser/v/9.4.3) | 9.4.3 | 2016 Toru Nagashima | [MIT](license/npm/vue-eslint-parser.txt) |
| [w3c-xmlserializer](https://www.npmjs.com/package/w3c-xmlserializer/v/5.0.0) | 5.0.0 | Sebastian Mayr | [MIT](license/npm/w3c-xmlserializer.txt) |
| [webidl-conversions](https://www.npmjs.com/package/webidl-conversions/v/7.0.0) | 7.0.0 | 2014, Domenic Denicola | [BSD-2-Clause](license/npm/webidl-conversions.txt) |
| [whatwg-encoding](https://www.npmjs.com/package/whatwg-encoding/v/3.1.1) | 3.1.1 | Domenic Denicola | [MIT](license/shared/MIT-528eec83cb.txt) |
| [whatwg-mimetype](https://www.npmjs.com/package/whatwg-mimetype/v/4.0.0) | 4.0.0 | Domenic Denicola | [MIT](license/shared/MIT-528eec83cb.txt) |
| [whatwg-url](https://www.npmjs.com/package/whatwg-url/v/14.2.0) | 14.2.0 | Sebastian Mayr | [MIT](license/npm/whatwg-url.txt) |
| [which](https://www.npmjs.com/package/which/v/2.0.2) | 2.0.2 | Isaac Z. Schlueter and Contributors | [ISC](license/shared/ISC-4ec3d4c66c.txt) |
| [why-is-node-running](https://www.npmjs.com/package/why-is-node-running/v/2.3.0) | 2.3.0 | 2016 Mathias Buus | [MIT](license/npm/why-is-node-running.txt) |
| [word-wrap](https://www.npmjs.com/package/word-wrap/v/1.2.5) | 1.2.5 | 2014-2016, Jon Schlinkert | [MIT](license/shared/MIT-73b5283588.txt) |
| [ws](https://www.npmjs.com/package/ws/v/8.23.2) | 8.23.2 | 2011 Einar Otto Stangvik / 2013 Arnout Kazemier and contributors / 2016 Luigi Pinca and contributors | [MIT](license/npm/ws.txt) |
| [xml-name-validator](https://www.npmjs.com/package/xml-name-validator/v/4.0.0) | 4.0.0 | 作者 Domenic Denicola | [Apache-2.0](license/npm/xml-name-validator.txt) |
| [xml-name-validator](https://www.npmjs.com/package/xml-name-validator/v/5.0.0) | 5.0.0 | 作者 Domenic Denicola | [Apache-2.0](license/npm/xml-name-validator.txt) |
| [xmlchars](https://www.npmjs.com/package/xmlchars/v/2.2.0) | 2.2.0 | Louis-Dominique Dubeau and contributors to xmlchars | [MIT](license/npm/xmlchars.txt) |
| [yocto-queue](https://www.npmjs.com/package/yocto-queue/v/0.1.0) | 0.1.0 | Sindre Sorhus | [MIT](license/shared/MIT-5c932d8825.txt) |
| [zwitch](https://www.npmjs.com/package/zwitch/v/2.0.4) | 2.0.4 | 2016 Titus Wormer | [MIT](license/shared/MIT-ca4662cb5d.txt) |

</details>

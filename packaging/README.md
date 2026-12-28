# Curio 统一组包

在目标机器的仓库根目录运行：

```sh
uv run --python 3.12 packaging/build.py
```

需要 `uv`、Go 1.23+。Windows 和 macOS 需要支持 `--require-build-hashes` 的 `uv`，用于构建只发布源码包的桌面依赖。没有预构建前端时，先在 `app/frontend` 执行 `pnpm install --frozen-lockfile`；组包入口会构建生产前端。已有构建可传 `--frontend-dist <目录>`；其中的版本、生产模式及每个资产摘要都会重新校验。

| 目标 | 默认格式 | 额外工具 |
| --- | --- | --- |
| Windows x64 | `inno,portable-zip` | `inno` 需要 Inno Setup 6（完整品牌样式使用 6.7.1 或更新的 6.x 版，6.3 起可用基础样式，`iscc`）及 Windows PowerShell |
| Linux x86_64 | `appimage,deb,tar-gz` | `appimage` 需要 `appimagetool`，`deb` 需要 `nfpm`；发行基线 Ubuntu 22.04 |
| macOS ARM64（预览） | `dmg` | Xcode 命令行工具（含 `SetFile`）、`codesign`、`hdiutil`、`tiffutil`。应用包使用 ad-hoc 签名 |

`--formats` 可选逗号分隔的子集，例如 `--formats tar-gz` 或 `--formats portable-zip`。`--target` 默认按本机检测，原生模块不支持跨平台组包。`--cn` 优先镜像，失败回退官方源。`--cache-dir` 默认 `.local/packaging-cache`，归档每次按锁定 SHA-256 复验；Windows Bootstrapper 由系统校验 Microsoft Authenticode 签名。产物和本次构建的 `SHA256SUMS.txt` 默认写入 `dist/packaging/<target>`，可用 `--out` 覆盖。

六项冒烟门禁在带空格与中文的临时目录验证真实包；POSIX 环境把安装树设为只读。`--skip-smoke` 仅用于本地调试，CI 拒绝使用。验证不会安装 Curio、修改系统启动项或使用当前实例数据。Windows 交互安装完成后，点击「完成并打开」即可启动 Curio。静默安装和需要重启系统时不启动。Windows 安装器在升级与卸载前尝试停止原服务；卸载保留用户数据。便携包可由 `Curio --stop` 停服。

## 桌面安装界面

- Windows 首次安装可连续点「下一步」，仅更改路径时点「手动选择」。覆盖安装沿用已装位置。默认自动选择语言，`/LANG=zhcn` 和 `/LANG=english` 可覆盖。
- 许可页读取 `licenses/LICENSE.txt`。已有 WebView2 时标题为「AGPL-3.0」。缺少时可点「查看 WebView2 协议」离线阅读，点「同意并安装」授权安装桌面组件，或选「仅安装 Curio」使用浏览器。静默部署默认不安装缺失的 WebView2，已获授权时可显式传 `/INSTALLWEBVIEW2=1`。只有缺少 WebView2 时才在许可页底部显示 SmartScreen 和隐私声明链接。安装目录中的 `licenses/THIRD_PARTY_NOTICES.md` 和第三方许可文件始终保留。
- macOS 直接拖动 Curio 到 Applications。打包时 `uv` 根据 [dmg.py.lock](macos/dmg.py.lock) 隔离运行 [DMG 构建脚本](macos/dmg.py)，首次构建需要下载工具。应用无需安装这些工具。使用 `hdiutil verify` 校验压缩卷。
- 两端沿用介绍页的 [星空与波纹](../app/frontend/src/components/intro/IntroSky.vue) 和 [品牌配色](../app/frontend/src/brand.css)。[DMG 背景源](macos/install.html) 复用 [Windows 背景](windows/intro-sky.png)。调整后按 680 × 440 CSS 像素分别以 1×、2× 渲染为 `install.png` 和 `install@2x.png`。保持两处图标位为空，Finder 按 `layout()` 放置可拖动的真实应用和替身。

定向单测：`uv run --python 3.12 python -B -m unittest discover -s packaging/tests -v`。验收口径见[三端打包方案](../docs/系统设计/专题设计/三端打包发布方案.md#5-m3-统一打包脚本三端封装与冒烟门禁规格)。

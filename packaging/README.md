# Curio 统一组包

在目标机器的仓库根目录运行：

```sh
uv run --python 3.12 packaging/build.py
```

需要 `uv`、Go 1.23+。Windows 和 macOS 需要支持 `--require-build-hashes` 的 `uv`，用于构建只发布源码包的桌面依赖。没有预构建前端时，先在 `app/frontend` 执行 `pnpm install --frozen-lockfile`；组包入口会构建生产前端。已有构建可传 `--frontend-dist <目录>`；其中的版本、生产模式及每个资产摘要都会重新校验。

| 目标 | 默认格式 | 额外工具 |
| --- | --- | --- |
| Windows x64 | `inno,portable-zip` | `inno` 需要 Inno Setup 6（6.3 或以上的 6.x 版，`iscc`）及 Windows PowerShell |
| Linux x86_64 | `appimage,deb,tar-gz` | `appimage` 需要 `appimagetool`，`deb` 需要 `nfpm`；发行基线 Ubuntu 22.04 |
| macOS ARM64（预览） | `dmg` | `codesign`、`hdiutil`；应用包使用 ad-hoc 签名 |

`--formats` 可选逗号分隔的子集，例如 `--formats tar-gz` 或 `--formats portable-zip`。`--target` 默认按本机检测，原生模块不支持跨平台组包。`--cn` 优先镜像，失败回退官方源。`--cache-dir` 默认 `.local/packaging-cache`，归档每次按锁定 SHA-256 复验；Windows Bootstrapper 由系统校验 Microsoft Authenticode 签名。产物和本次构建的 `SHA256SUMS.txt` 默认写入 `dist/packaging/<target>`，可用 `--out` 覆盖。

六项冒烟门禁在带空格与中文的临时目录验证真实包；POSIX 环境把安装树设为只读。`--skip-smoke` 仅用于本地调试，CI 拒绝使用。验证不会安装 Curio、修改系统启动项或使用当前实例数据。Windows 交互安装完成后，点击「完成并打开」即可启动 Curio。静默安装和需要重启系统时不启动。Windows 安装器在升级与卸载前尝试停止原服务；卸载保留用户数据。便携包可由 `Curio --stop` 停服。

定向单测：`uv run --python 3.12 python -B -m unittest discover -s packaging/tests -v`。验收口径见[三端打包方案](../docs/系统设计/专题设计/三端打包发布方案.md#5-m3-统一打包脚本三端封装与冒烟门禁规格)。

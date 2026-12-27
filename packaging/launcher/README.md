# Curio 安装包启动壳

Windows x64、Linux x86_64 和 macOS ARM64（预览）共用入口。参见[安装目录布局、平台数据目录与验收矩阵](../../docs/系统设计/专题设计/三端打包发布方案.md)。

从本目录编译，使用 Go 1.23 或更高版本：

```sh
CGO_ENABLED=0 GOOS=windows GOARCH=amd64 go build -trimpath -ldflags="-s -w -H=windowsgui" -o /tmp/Curio.exe .
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o /tmp/Curio .
CGO_ENABLED=0 GOOS=darwin GOARCH=arm64 go build -trimpath -ldflags="-s -w" -o /tmp/Curio-macos .
```

把二进制放入包含 `curio-package.json`、内置 Python、应用代码和预构建前端的安装目录。`Curio --help` 查看参数，`Curio --version` 输出包版本，`Curio --stop` 停止本机实例。通过 `--data` 选择实例的用户，停服时应选择同一目录。无桌面通知模式使用 `CURIO_NO_DIALOG=1`。诊断日志位于实例的 `.launcher/launcher.log`，最多保留一份轮转副本；日志包含后端原始标准流。

定向验证：

- 通用与本平台自动化：`go test ./...`。
- Linux SNI 与 DBusMenu：`CURIO_TEST_PRIVATE_DBUS=1 dbus-run-session -- go test -run TestTrayOnPrivateSessionBus -v`，使用隔离总线及模拟面板。
- Windows 互斥锁：将 `CURIO_TEST_PYTHON` 设为本机 Python 3.12 的路径，再运行 `go test -run TestWindowsOneByteLockMatchesPython -v`。
- 真实后端：在 `app/backend` 以 `CURIO_TEST_GO_LAUNCHER` 指定本机编译的 Go 二进制，运行 `uv run --frozen pytest -q tests/test_package_runtime.py::test_go_launcher_manages_real_service`。测试使用临时包、受控浏览器入口和隔离实例；Windows 从本机 PowerShell 运行。

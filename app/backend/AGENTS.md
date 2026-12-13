# 后端目录结构

```text
app/backend/
├── src/             # FastAPI 应用源码
├── tests/           # 后端单元测试与模块集成测试
├── migrations/      # 数据库迁移脚本
├── pyproject.toml   # 项目依赖与开发工具配置
├── alembic.ini      # Alembic 迁移配置
├── .env.example     # 环境变量示例
├── README.md        # 后端开发与测试说明
└── AGENTS.md        # 后端目录指引
```

## 环境与依赖约束

- 默认使用 `uv` 托管 Python 3.12（`uv sync --python 3.12`），将虚拟环境限定在项目目录 `app/backend/.venv/`（已被 `.gitignore` 忽略），禁止向本机系统 Python 或全局 conda 环境安装依赖。
- 依赖变更后必须同步更新 `pyproject.toml` 与 `uv.lock`，所有运行与检查命令统一使用 `uv run`。

## 联调入口

- 保持从仓库根目录执行 `./dev.sh` 即可一行启动前后端。调整启动命令、端口或代理时，同步更新启动器和后端 README，验证 HTTP、WebSocket 代理及退出清理。
- Codex 模式在启动和重新检测时必须自动定位已安装的 codex-acp，遵循手动绝对路径、系统 PATH、后端本地安装、ACP 验证目录的优先级。禁止将自动发现的机器路径写回设置。

## 流式显示

- 普通提问、重生成和重试必须在任务结束前逐步显示收到的正文分片。修改任务快照或版本选择时，验证 `RunSnapshot.message_id` 对应问题消息，`answer_version_id` 对应正在展示的回答版本，并检查重连和终态正文一致。

## 划词定位

- 以浏览器渲染后的可选文本为准。修改 Markdown 解析或锚点校验时，覆盖表格内外的 Unicode 码点偏移、跨不可选区域拒绝和旧回答兼容性。禁止靠搜索选文猜测偏移。

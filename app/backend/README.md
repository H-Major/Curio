# CurioTree 后端

使用 Python 3.12 和 uv。以下命令在 `app/backend/` 下执行。

- `src/` 存放 FastAPI 应用源码。
- `tests/` 存放后端单元测试和模块集成测试。
- `migrations/` 存放 Alembic 数据库迁移脚本。

## 开发环境

运行 `uv sync` 安装依赖并生成 `uv.lock`。可按需将 `.env.example` 复制为 `.env`，在启动前将其中的变量导出到当前终端。请勿提交本地配置。

## 启动与验证

当前仅有目录骨架，尚无应用入口、测试用例或 Alembic 迁移环境。待添加源码和测试后，可运行以下命令检查后端。

```bash
uv run ruff check
uv run pyright
uv run pytest
```

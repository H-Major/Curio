# CurioTree 后端

使用 Python 3.12 和 uv。以下命令在 `app/backend/` 下执行。

- `src/` 存放 FastAPI 应用源码。
- `tests/` 存放后端单元测试和模块集成测试。
- `migrations/` 存放 Alembic 数据库迁移脚本。

## 开发环境

默认使用 `uv` 托管 Python 3.12，并将虚拟环境创建在项目目录 `app/backend/.venv/` 中，**不依赖也不污染本机系统 Python 或全局 conda 环境**，便于开源复现与跨机协作：

```bash
uv sync --python 3.12
```

- `uv` 会自动安装/选用 Python 3.12、在当前目录生成 `.venv/`（已由根目录 `.gitignore` 忽略）并锁定 `uv.lock`（需纳入 Git 跟踪）。
- 禁止使用系统 `pip` 向宿主机全局环境安装依赖；所有运行、迁移、检查与测试均通过 `uv run` 执行。
- 可按需将 `.env.example` 复制为 `.env`，在启动前将其中的变量导出到当前终端。请勿提交本地配置。

## 启动与验证

当前仅有目录骨架，尚无应用入口、测试用例或 Alembic 迁移环境。待添加源码和测试后，可运行以下命令检查后端。

```bash
uv run ruff check
uv run pyright
uv run pytest
```

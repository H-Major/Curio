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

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

## 开发与交接

从[根规范](../../AGENTS.md)和[任务导航](../../docs/AGENTS.md)进入，按任务选读。服务边界查[后端架构](../../docs/系统设计/后端架构设计.md)，持久化变更核对[数据库设计](../../docs/系统设计/数据库设计.md)与迁移链。HTTP/WS 变更同步核对路由、Schema 与前端类型。 接口字段以[接口设计](../../docs/系统设计/接口设计.md)为准。

实现与需求冲突时按[冲突规则](../../docs/AGENTS.md#冲突与维护)记录。修复或新增功能后同步相关文档，按[接续机制](../../docs/Agent协作/开发记录与任务接续机制.md)独立维护本任务日志和共享进度条目，保留并行修改。

## 环境与依赖约束

- 按[仓库选测规则](../../AGENTS.md#按改动验证)先推断，能确定的部分免测。仍需验证局部逻辑时可用 `uv run --frozen pytest -q tests/test_模块.py::test_场景`。纯计算优先用小样本，涉及权限、事务、并发和恢复的专项保留独立数据目录、真实边界与失败路径。
- 默认使用 `uv` 托管 Python 3.12（`uv sync --python 3.12`），将虚拟环境限定在项目目录 `app/backend/.venv/`（已被 `.gitignore` 忽略），禁止向本机系统 Python 或全局 conda 环境安装依赖。
- 依赖变更后必须同步更新 `pyproject.toml` 与 `uv.lock`，所有运行与检查命令统一使用 `uv run`。

## 联调入口

- 保持从仓库根目录执行 `./scripts/linux/dev.sh`（及 macOS `./scripts/macos/dev.sh`、Windows `.\scripts\windows\dev.ps1`）即可一行启动前后端。调整启动命令、端口或代理时，同步更新启动器和后端 README，核对请求、WebSocket 代理及退出清理，仅实测无法推断的关键差异。
- Codex 模式在启动和重新检测时必须自动定位已安装的 codex-acp，遵循手动绝对路径、系统 PATH、后端本地安装、ACP 验证目录的优先级。禁止将自动发现的机器路径写回设置。

## 流式显示

- 普通提问、重生成和重试必须在任务结束前逐步显示收到的正文分片。修改任务快照或版本选择时，验证 `RunSnapshot.message_id` 对应问题消息，`answer_version_id` 对应正在展示的回答版本，并检查重连和终态正文一致。

## 划词定位

- 以浏览器渲染后的可选文本为准。修改 Markdown 解析或锚点校验时，覆盖表格内外的 Unicode 码点偏移、跨不可选区域拒绝和旧回答兼容性。禁止靠搜索选文猜测偏移。

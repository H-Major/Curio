# CurioTree 后端

在 `app/backend/` 执行。默认使用 Fake，不发送远程请求。数据保存在 platformdirs 的 CurioTree 用户数据目录，可用 `CURIOTREE_DATA` 指定独立本地目录。切勿让多个进程共享同一个数据目录。

```bash
uv sync --python 3.12
uv run python src/main.py
```

单 Worker 监听 `http://127.0.0.1:8000`，启动时自动迁移。SQLite 需为 3.51.3 以上或已验证的 3.44.6、3.50.7。若存在 `../frontend/dist/` 会同源托管。开发时另开终端在 `app/frontend/` 运行 `VITE_USE_MOCK=false pnpm dev`，访问 `http://127.0.0.1:5173`，保留默认代理。正式构建需用 `VITE_USE_MOCK=false pnpm build`。

## 接入 Codex

先安装并登录本地 Codex CLI。可在后端目录单独安装 P0 验证过的适配器。下列命令只为当前终端扩展 PATH。

```bash
npm install --no-save --no-package-lock @agentclientprotocol/codex-acp@2.14.1
export PATH="$PATH:$PWD/node_modules/.bin"
CURIOTREE_PROVIDER=codex uv run python src/main.py
```

也可以在设置中填写可信程序的绝对路径后重新检测。程序仅从用户的 Codex 目录复制认证文件到临时隔离目录，不修改全局配置。重启、恢复或切换搜索策略时如无可复用的会话，按本地版本路径重建。不同 Provider 共用数据目录时，已保存的模型若不可用，需重新选择并确认。

## 入口和约定

- `src/api.py` 和 `contracts.py` 定义 REST、WS、本机会话和静态资源。API 前缀为 `/api/v1`。首次 GET 首页、settings、trees 或 capabilities 获取 HttpOnly SameSite=Strict Cookie。写入、详情与 WS 均需同一 Cookie。WS 必须携带本地 Origin。首次发送前通过 PATCH settings 确认模型和强度。
- `db.py`、`migrations/` 管理 SQLite。手动迁移用 `uv run alembic upgrade head`。`records.py` 管理树、锚点和版本，`context.py` 负责规范化和输入预算。
- `commands.py` 定义事务，`scheduler.py` 调度准备、生成和推送，`sessions.py` 管理会话与用量。`providers.py` 定义接口和 Fake，`codex.py` 封装 SDK 1.1.0、专用搜索与额度协议。
- `maintenance.py` 管理设置、导出、在线备份和恢复。备份包含私人学习记录与程序路径，仅恢复受管备份。恢复前需结束运行和准备中的任务，恢复成功需重新订阅并获取快照。
- 配置项见 `.env.example`，变量需导出到终端。输入预算按 UTF-8 字节保守估算，取配置上限与已知窗口 80% 的较小值。摘要仅用于新建分支，超长时仅缩短摘要。

## 验证

```bash
uv run ruff check
uv run pyright
uv run pytest
uv run python src/schema.py
```

Schema 脚本在当前目录生成 openapi.json、ws-client.json 和 ws-server.json。pytest 使用临时库和 Fake。真实冒烟会消耗一次模型调用，在适配器可用时执行 `CURIOTREE_PROVIDER=codex uv run python src/smoke.py`，仅输出状态、分片计数与余量。

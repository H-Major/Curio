# DeepSeek Harness 接入验证

2026-12-18 初验 · 2026-12-21 补验账号版 v0.3.1 · WSL2 x86_64 · [产品验收](../产品设计/DeepSeekHarness接入与设置PRD.md#7-验收场景) · [实现设计](../系统设计/专题设计/DeepSeekHarness接入与设置.md) · [接入前的独立实验](DeepSeekHarness接入可行性分析.md)

管理员在「设置 → Harness 设置 → DeepSeek Harness → 全局管理」选择「一键安装」或在服务电脑上确认检测通过的已有程序。用户在「连接」添加自己的连接，在「模型」中选择或验证模型。只有明确验证过的连接与模型才会显示相应工具。改用自定义服务时，不借用其他账号搜索。

初验使用真实 npm CLI `0.3.0-rc.3`、临时工作区和隔离网络。[托管包](#3-包与发布条件)单独验证。两轮均按用户决定使用模拟服务，没有向真实模型、搜索或账号接口提交请求，没有使用用户凭据。**真实服务同轮读搜和其余平台的包审核仍待完成。**

## 1. 核对范围

| 场景 | 本轮证据 | 保留验收 |
| --- | --- | --- |
| DSH-01～03 程序和首问 | 编程接口实际选用 WSL2 的 npm 入口。临时目录模拟桌面应用结构、已注册命令和指纹变化。浏览器使用模拟后端选择程序。输入框单测保留原草稿 | 早期 Windows 桌面命令已独立实测。仍需在原生 Windows、macOS、Linux 桌面联调完整工作台，验证更新、卸载和同名入口 |
| DSH-04 安装 | [测试清单](../../app/backend/tests/test_dsh_versions.py)用临时签名密钥覆盖独立审核、归档路径、防混用、同任务复用、升级、重启、换回与停用。[WSL2 实包](#3-包与发布条件)已完成隔离验收 | 有第二个合格版本后补真实升级与换回。其他平台分别验收、送审 |
| DSH-05 认证 | 在断网环境替换官方 HTTP 响应，由真实 dsh 生成 PKCE 请求、处理临时回环回调、转换身份与余额。确认前不产生模型。另测取消、过期、换号、换 Key、重复导入和断开 | 个人账号真实浏览器授权、失效与余额，官方 Key 的实际计费与错误 |
| DSH-06 自定义服务 | 两类协议分别带 Key 和免 Key，核对实际路径、请求头、模型与调用次数。模拟 307 跳转，两个接口都只收到一次请求。静态配置用项目测试文件验证逐条导入、失效与不复制授权 | 更多网关和不同版本配置的兼容性 |
| DSH-07～09 模型与问答 | 真实 CLI 流式首问、续问和重启恢复。单测检查隐藏模型、标题与摘要选项冲突、撤回、最终更正及迟到事件。前端确认组合后原草稿仍可发送 | 实机长历史、跨执行方分支、真实断线和取消竞争，带计费的辅助用途 |
| DSH-10 同轮工具 | 真实 dsh 接入临时读取器。模拟模型先读含随机编号的测试文件，再请求模拟搜索。断言发给搜索服务的请求不含原问题，最后核对工具完成事件、编号、文件行号和网页地址 | 真实授权连接同轮读搜，人工打开网页和附件逐句核对。模拟结果不关闭该条 |
| DSH-11～12 安全 | Bubblewrap 隔离进程，模型请求核对工具列表。测试审批单次有效、拒绝搜索、拒绝命令、[跨设备管理](../docs-for-agents/开发日志/2026-12-20-06-远端管理agy和dsh.md)、无系统沙箱时允许修改偏好并拒绝远端验证 | 两台实际设备覆盖账号、Key 和自定义服务、执行中撤权，以及 AppContainer 和 App Sandbox 联调 |

## 2. 自动化与复验

- [后端管理与权限](../../app/backend/tests/test_dsh.py)和[版本管理](../../app/backend/tests/test_dsh_versions.py)共 29 项通过。后端全量回归 456 项通过，当次跳过 42 项。条件测试单独运行，后续补测两条重定向。
- [真实 CLI 隔离联调](../../app/backend/tests/test_dsh_native.py)10 项全部通过。复验时需要显式指定入口。代码在临时目录内构造测试配置，回环网关仅绑定本机，官方路径由测试进程提供模拟响应。下列命令在 Linux 安装了 Bubblewrap 和 dsh、已准备项目依赖时运行。`DSH_BIN` 指向受支持的真实入口。
- [前端专项测试](../../app/frontend/tests/components/dsh.test.ts)覆盖导入、连接管理、身份核对和流式正文校正，调用[共用场景](../../app/frontend/tests/legacyHarness.ts)验证原草稿发送与模型可见性。设置直达和路径保留见[设置页测试](../../app/frontend/tests/components/settingsPage.test.ts)。当次全量 214 项通过。类型检查、ESLint、Vite 生产构建通过，构建提示部分资源超过 500 kB。
- Chromium 配合 Mock 在独立临时端口完成选择、导入、添加免 Key 自定义服务及进入模型验证确认页，检查了中文连接页与模型页。浏览器联调未调用实际模型。

```bash
cd app/backend
uv run --frozen pytest -q tests/test_dsh.py tests/test_dsh_versions.py
CURIOTREE_DSH_TEST_PROGRAM="$DSH_BIN" uv run --frozen bwrap --unshare-net --die-with-parent \
  --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp -- \
  .venv/bin/python -m pytest -p no:cacheprovider -q tests/test_dsh_native.py -rs
```

## 3. 包与发布条件

### 2026-12-21 · WSL2 x86_64 实包

[官方运行时说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/python/sdk-runtime/README.md) · [PyPI](https://pypi.org/project/deepseek-harness-runtime-bin/0.3.0rc2/) · [任务记录](../docs-for-agents/开发日志/2026-12-21-15-dsh官方包审核.md)

两条线路各下载 101,623,730 字节，SHA-256 与下表逐项一致。实测 CLI 为 `0.3.0-rc.2`。使用临时信任根，正式根拒绝测试清单。原有安装与协议组、[账号版七项](../../app/backend/tests/check_wheel_accounts.py)通过。真实二进制在隔离环境中运行，模型、登录、额度和搜索由合成上游响应。覆盖两条线路的分段安装和重启卸载、两人并发与撤权、双订阅、同端点带 Key 与免 Key、附件和搜索、断流防重及助手被换后的拒绝。

维护者批准后，签发工具重新核对官方源与镜像的完整归档，使用现有授权签发[格式 3 清单](../../app/backend/src/harness_versions/dsh.json)修订 1。公钥验签通过，签名内容与送审草稿一致，[首版副本](../../app/backend/src/harness_versions/dsh.first.json)与当前文件逐字节相同。适用 CurioTree `[0.3.1, 1.0.0)`，有效期至 2027-06-19 13:00:20（北京时间）。首次使用须更新到内置该清单的应用。到期前按[维护流程](../../scripts/harness/README.md#3-签发与发布)续期，保留首版原件。

签发后按[实际托管包验证](Harness版本管理验证.md#多用户版增量验证)从空实例访问官方源，强制检查执行资格。安装后为 `ready`，重启后程序和助手保持一致，卸载后均已移除。维护端再次检查同一平台返回 `unchanged`。

仅 WSL2 x86_64（glibc 2.28 及以上）登记该组合，原生 Linux 不能仅凭相同归档标签使用。该版本无真实旧包可回退，双版本切换使用测试样本。真实账号、浏览器、其他平台均需独立记录。账号版无合格清单时继续提供本机复用。

### 2026-12-18 · 静态复核

使用[前期已核对的官方文件](DeepSeekHarness接入可行性分析.md#3-一键下载的候选方案) `0.3.0rc2`，体积 101,623,730 字节。本轮再次复核整包 SHA-256，经维护端和客户端共用的解包逻辑提取受支持程序，核对原生格式、模块与辅助程序。未运行该归档中的程序，也未推断其运行版本。

| 文件 | SHA-256 |
| --- | --- |
| Linux x64 wheel | `3f51e90feff92d57b19ddc9a4efbd353c03fef077c4541cc7a6f51ae2c9d44a6` |
| 主程序 | `1bbf9f4e00f6abe8a5de820f6c8490bc334fff5ab5f923dd77e9670dd7a08afc` |
| rg 助手 | `193906679498de4d939345b937fa24e0e69a03c244bd70c859f5e41232713f21` |

后续参考[独立审核步骤](../../scripts/harness/README.md#5-单独审核-deepseek-harness)。测试机只生成审核证据。经维护者批准的签名清单随应用发布后才可下载。真实账号验收须另获明确授权，选定连接后仅发公开样例，核对记录中不得包含账号、地址凭据或授权参数。

# 如何审核 Codex、OpenCode、Antigravity 和 DeepSeek Harness 的推荐版

[产品决定](../../docs/产品设计/Harness版本管理PRD.md#6-新版怎样成为推荐版) · [验收记录](../../docs/技术验证/Harness版本管理验证.md) · [工作流](../../.github/workflows/harness-versions.yml) · [当前签名清单](../../app/backend/src/harness_versions/catalog.json)

按 [AC-33](../../docs/系统设计/专题设计/Harness平级插件架构.md#4-程序与发布) 从[注册目录](../../app/backend/src/harness_plugins/registry.py)读取目标。新插件声明来源和组件，接入受控验证后自动进入 [CI 任务](reports.py)和汇总。模拟权限与程序可用性、实机结果和真实账号验收按[契约测试](../../docs/技术验证/Harness插件契约测试方案.md#4-证据与放行)分开记录。

**维护者决定哪些版本可以推荐，用户决定什么时候安装。** 测试任务没有签名权限。包括只改最后一位版本号的小更新在内，每次都要人工审核。只发布清单和公钥，测试包、缓存、报告草稿与私钥均不入库。

## 1. 查看测试结果

默认分支上的工作流每周二、周五 03:17 UTC 检查一次，也可在 Actions 手动运行。PR 检查[前端索引](../../app/frontend/generate_harness_index.py)、[后端契约](../../app/backend/tests/harness_contract/)、离线预检、维护、[前端契约](../../app/frontend/tests/harnessContract/)以及程序和连接组件测试。跳过用例会阻止通过，PR 不查询上游。默认分支的定时和手动任务使用同一份插件与平台矩阵。Codex CLI 和 ACP 源自 npm，OpenCode 使用 GitHub Releases 及核验过的 npm 替代包，Antigravity 查询 Google 官方元数据，DeepSeek Harness 查询 PyPI。复查当前下载地址，发现新版再按平台取包、核对长度与摘要、解压、比对程序入口、测试安装与恢复。旧地址失效不会自动停用任何程序。测试恢复时可用已经获批的同版本镜像或备用归档，完整性校验失败就停止。

- 在本次运行的摘要查看各平台结果，下载 `maintainer-report` 查看 `summary.md` 和 `reports/{id}/{platform}.json`。报告保留 14 天，进入审核的测试结果最长有效 7 天。摘要返回失败也请看其他平台的独立结果。
- 核对运行来源、代码提交、平台、版本组合、归档摘要、入口摘要、镜像、警告及四类证据。`passed` 仅表示可提交审核。`unchanged` 没有新版。`failed` 和 `pending` 均保留原推荐。`unsupported` 表示当前平台没有支持的包类型。失败时先修复原因或等待镜像同步，再重新测试。
- 运行器覆盖 Linux glibc、Windows、macOS 的 x64 和 arm64。Linux musl 默认仅查地址和版本，需在对应系统独立验证。运行器不可用、缺少沙箱组件、测试跳过或无报告均不能当作通过。模拟服务结果不代表真实账号、地区或付费服务已验收。
- 同一提交下，只有基线、平台、版本和文件重新核对一致才复用有效测试，复用不会延长时限。缓存与本次上传报告分开。来源探测和元数据遇到暂时的连接错误或 502～504 时最多请求三次，明确缺包、限流或校验错误不走这段重试。每次完成新版查询、归档核验及进入实测前都会记录进度。只从自己核对过的可信运行下载报告，报告本身没有发布签名。

可在仓库根目录复查。以下为 Bash 示例，工作目录使用被 Git 忽略的 `.local/`。

```bash
mkdir -p .local/harness/reports
uv run --frozen --project app/backend python -m scripts.harness matrix
uv run --frozen --project app/backend python -m scripts.harness list --all
uv run --frozen --project app/backend python -m scripts.harness audit \
  --all --output .local/harness/reports --platform linux-x64
uv run --frozen --project app/backend python -m scripts.harness summary \
  --all .local/harness/reports --output .local/harness/summary.md
```

默认只查元数据和现有地址。`audit --all` 的输出与缓存参数为目录，内部按 ID 和平台存放。一项失败仍检查其他项。单个目标用 `--harness <id>`，输出与缓存参数为文件。为兼容旧命令，省略目标时只读原共享清单，`--antigravity`、`--dsh` 是单项别名。只查一个平台时，汇总会列出未测试平台并返回非零。要执行真实候选程序，在**无账号、无密钥的独立临时运行器**中给 `audit` 加 `--test`，平台必须和当前系统一致。准备 Python 3.12、uv、Node.js 22 和系统沙箱组件。Linux 使用 Bubblewrap 只读挂载和回环网络。单项命令可用 `--cache .local/harness/cache/antigravity/linux-x64.json` 单独保存可复用结果。不要在签名电脑执行候选程序测试。

### 单独审核 Antigravity

[Antigravity 清单](../../app/backend/src/harness_versions/antigravity.json)使用格式 2。Google 官方元数据、构建号、归档 SHA-512 和实际入口 SHA-256 单独核验，不与格式 1 的 npm 和 GitHub 组合混用。只对完整验证的平台签发。汇总见 `summary.md`，单项报告在 `reports/antigravity/`。

```bash
uv run --frozen --project app/backend python -m scripts.harness list --harness antigravity
uv run --frozen --project app/backend python -m scripts.harness audit --harness antigravity \
  --output .local/harness/reports/antigravity/linux-x64.json --platform linux-x64
uv run --frozen --project app/backend python -m scripts.harness summary --harness antigravity \
  .local/harness/reports/antigravity --output .local/harness/antigravity.md
```

需要提交新版供审核时，先在上文所述的隔离运行器中加 `--test`。测试报告合格后运行 `draft --harness antigravity --accept 报告文件 antigravity --output 草稿文件`。撤下、续期和停用也须为 `draft` 加 `--harness antigravity`，停用组件名为 `antigravity`。本机可运行的 CLI 和实际账号验收范围见[验证记录](../../docs/技术验证/Antigravity接入验证.md)。

## 2. 决定接受哪些组合

在本地检出可信运行的原提交，核对来源、基线和文件摘要，将可信报告解压到独立目录。命令逐项校验 Git 提交、测试时限和清单基线，拒绝缺失或重复的证据。逐项指定要接受的报告和程序。只审核其中一个程序时只写相应的 `--accept`。不批准就不加入，其他平台的原有条目保持不变。

```bash
uv run --frozen --project app/backend python -m scripts.harness draft --harness opencode \
  --output .local/harness/review.json \
  --accept .local/harness/reports/opencode/linux-x64.json opencode
```

每次审核用 `--harness <id>` 明确目标，`draft` 不接受 `--all`。跨清单分别生成草稿。同一共享清单中可省略目标并用多个 `--accept 报告文件 ID` 一次明确选中多个组合。命令不会覆盖已有文件。核对草稿中的基线、测试、撤下与停用项、适用范围、有效期和清单顺序，独立保存本次确认的 SHA-256。Codex 和 ACP 按组合审核。相同平台和应用范围内的原推荐依次成为备用，最多保留两个。只改镜像标记、替换同版本文件、主动降级、变更数据兼容性或扩大应用适用范围不能通过普通新版审核。涉及协议、目录或验证规则变化时，先调整客户端并补相应验证。

其他操作也用 `draft --output 新文件`，可按需组合。执行后仍须按第 3 步审核和签名。

| 操作 | 影响 |
| --- | --- |
| `--renew` | 不改变推荐，签发更高修订并续期 180 天。剩余 30 天以内会在工作流摘要提醒。提前确认签名密钥覆盖整个新周期 |
| `--withdraw 组合摘要` | 用 `list` 显示的整组 SHA-256 从推荐和备用中撤下特定平台组合。已装的程序仍可用。适用于纠正错误推荐 |
| `--revoke 组件 版本 "给用户看的停用原因"` | 仅限确认有严重问题。组件必须属于本次选定程序。对所有平台生效，移除包含该版本的组合，阻止用户用它发起新请求。已签发的停用记录不可删除 |

普通 404、断网、额度不足或登录失效无需停用。撤下全部组合前，检查是否还有已验证的恢复路径。首次审核独立程序时，实包恢复覆盖安装、重启、解除绑定和重新选择。无旧版可回退必须如实记录，后续更新另验双版本切换。

## 3. 签发与发布

签名电脑只需仓库外的日常签名目录，包含 `authorization.json` 和对应的 `catalog-代次.ed25519`。在 POSIX 上目录仅限所有者访问，私钥权限设为 `0600`。在 Windows 上以 ACL 限制访问。示例中的 `KEY_DIR` 指向这个目录，`REVIEWED_SHA256` 是人工核对过的草稿摘要。不要把私钥内容放入命令、报告、日志、项目目录或 Actions。

```bash
uv run --frozen --project app/backend python -m scripts.harness approve \
  .local/harness/review.json --sha256 "$REVIEWED_SHA256" --keys "$KEY_DIR"
git status --short -- app/backend/src/harness_versions/
```

审批时重新生成清单并复查基线与草稿，重新下载并核对拟批准文件的实际内容，不解压、不执行。草稿超过 24 小时、测试过期、基线变化、摘要不符或验证失败时，重新生成并审核。`approve` 从审核草稿判断目标，按清单加锁并再次核验，随后只写对应的本地签名文件。共享清单的其他草稿会因基线推进失效，须重审。异常退出若留下同名 `.lock`，先确认没有签发进程及未完成写入，再清理锁并复查基线。格式 2 写 `antigravity.json`，格式 3 写 `dsh.json`。首次签发的独立清单同时保留 `<id>.first.json` 签名副本，随清单一起发布并在注册声明中设 `published=True`。缺失已发布基线时，先恢复对应签名文件，禁止退回共享清单。格式 1 写 `catalog.json`，首次变更还将初始清单保存为 `legacy.json`，用于识别旧安装，两份文件一同保留。

复核变更并按项目发布流程合入公开的 `main`。客户端读取[固定地址](../../app/backend/src/harness_versions/metadata.py)所指的这份 JSON。发布后从另一份旧客户端点击「检查更新」，核对平台、修订、版本及上次成功时间，确认没有下载程序。发布地址不可达时继续用仍有效的内置或缓存清单。失败后通过更高修订纠正，勿用 Git 回退旧清单覆盖新修订。

## 4. 密钥保管与轮换

[公钥](../../app/backend/src/harness_versions/root.pub)随应用分发。将 `root.ed25519` 和受保护的备份离线保管，日常签名无需根私钥。签名授权有效期为三年，续期前核对 `signer.expires`。新授权必须覆盖新清单的整个有效期。

在离线电脑上使用与发布版本一致的仓库和仅含匹配根私钥的独立目录，执行下面的命令。

```bash
uv run --frozen --project app/backend python -m scripts.harness rotate --keys "$OFFLINE_DIR"
```

仅把新代次签名私钥与 `authorization.json` 安全转入日常签名目录。执行续期或新版审核，使用户收到新授权和更高修订。旧代次随后无法覆盖已接收新授权的用户。根密钥丢失或泄露时需通过可信的应用更新更换信任根。未联网的客户端无法得知新停用决定。

## 5. 单独审核 DeepSeek Harness

dsh 使用独立格式 3。当前还没有随应用分发的 `dsh.json`。连接页仍可选择本机 CLI 或受支持的桌面入口。只有首次审核通过并随应用发布该清单后，匹配平台才可一键安装。旧清单不为 dsh 提供安装授权。

在仓库根目录运行发现命令。它只核对 PyPI 平台包元数据和已有来源。只有专用、无签名密钥和个人账号的对应系统测试机才能执行第二条命令。

```bash
uv run --frozen --project app/backend python -m scripts.harness audit --harness dsh --platform linux-x64 --output .local/harness/dsh/discovery.json
uv run --frozen --project app/backend python -m scripts.harness audit --harness dsh --test --output .local/harness/dsh/tested.json
```

[审核程序](registry.py)从发行名和平台标记构造官方地址，核对官方和国内镜像的完整文件。只提取主程序和已知助手。核对实际 CLI 版本、ACP、隔离、两种接口回环问答、工具、重启和实包恢复。有跳过项或实际版本不匹配时保留原推荐。正式使用前还需人工核对[真实工具与平台验收](../../docs/技术验证/DeepSeekHarness接入验证.md)，单独记录实包安装和回退结果。

审核端先确认报告与平台测试记录，再生成待核对文件。

```bash
uv run --frozen --project app/backend python -m scripts.harness list --harness dsh
uv run --frozen --project app/backend python -m scripts.harness draft --harness dsh --accept .local/harness/dsh/tested.json dsh --output .local/harness/dsh/review.json
```

仅对维护者逐次批准的文件沿用上文 `approve` 步骤。签发前只重新获取元数据和核验整包摘要。不得在签名机启动候选程序。续期、移除和停用也使用 `draft --harness dsh`。首份清单绑定原有格式 1 基线，后续使用格式 3 自身的签名与修订号。

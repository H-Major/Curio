# 个人连接与主密钥

适用于 M2 以后的工作区。参见[凭据存储契约](../../../../docs/系统设计/数据库设计.md#个人工作区与凭据)、[运行隔离](../../../../docs/系统设计/专题设计/Harness接入与会话管理.md#个人登录与密钥)与[回归用例](../../tests/test_personal_credentials.py)。下列命令均在服务主机以服务账号运行，仓库、工作区、普通备份、环境变量值和命令行不得放密钥内容。

## 第一次使用

- 建议在启动服务前配置 `CURIO_VAULT_KEY_FILE` 为仓库及数据根之外、仅该实例使用的绝对文件路径。从同一环境执行维护。默认使用系统用户配置目录下的 `Curio/vault/<实例绝对路径摘要>/master.json`。迁移主机、服务账号或目录前先备份，并在新环境显式指定目标路径。
- 使用独立受限目录。POSIX 下目录 0700、文件 0600，Windows 限服务账号和受信系统管理员。拒绝符号链接、重解析点、文件硬链接与非本人文件。仅第一次写入自有凭据时自动初始化。空连接或仅用 Fake 不需要主密钥。
- 文件保存 256 位随机密钥及其 ID。数据根的 `credential-system/key.json` 保存当前及轮换目标 ID，`nonce.sqlite3` 持久保留按密钥分组的 96 位随机 nonce 分配记录。密钥标记、清单或已引用密文核对失败时禁止回退到主机授权。遇到丢失的文件切勿创建空文件、删除标记或重置账本。
- 按[整机操作手册](../site_recovery/README.md)停服备份系统库、账号目录及整个 `credential-system`。先完成本页的独立主密钥备份，再登记停服。主密钥另存于受保护的离线介质。避免用同一套密钥启动多个不同时间点的实例。旧快照、明文单用户升级来源和过期密钥副本由运维保护并按保留策略销毁。

## 停服维护

先在仓库根目录按[维护终端准备](../../README.md#维护终端准备)确认 `uv` 可用。下方 `cd` 只需从仓库根目录执行一次。

先停止服务和工具，确认工作区初始化、换库和清理均已完成，保留外部认证。命令使用已有系统库的排他锁并记录审计。以下终端示例中 `INSTANCE` 为数据根的绝对路径，`COPY`、`BOTH` 为独立受限目录中两个尚不存在的备份文件绝对路径。替换为部署环境实际变量，Windows PowerShell 使用 `$env:INSTANCE` 等变量表达式。

```sh
cd app/backend/src
uv run --frozen --project .. python -m personal_credentials init --instance "$INSTANCE"
uv run --frozen --project .. python -m personal_credentials verify --instance "$INSTANCE"
uv run --frozen --project .. python -m personal_credentials backup --instance "$INSTANCE" --backup "$COPY"
```

`init` 可在已初始化身份系统后预建主密钥。已有主密钥时只校验。备份命令核对已安装用户的所有密文，拒绝覆盖已有副本。停服维护沿用原系统库版本，不升级数据库或变更插件登记。整机备份已登记停服后禁止执行密钥维护。

```sh
uv run --frozen --project .. python -m personal_credentials rotate --instance "$INSTANCE" --backup "$BOTH"
uv run --frozen --project .. python -m personal_credentials verify --instance "$INSTANCE"
uv run --frozen --project .. python -m personal_credentials retire --instance "$INSTANCE" --backup "$BOTH"
```

1. 轮换先保存双钥并复核离线副本，然后逐条写入、回读、验证、按版本切换、删除旧密文。中断时保持停服，保全标记和双钥文件，原参数重跑 `rotate`。已切换的项不再重复改写。
2. 若双钥已写入但目标标记尚未提交，`rotate` 报 `VAULT_RETIRE_REQUIRED`。先 `verify`，再用新路径 `backup`，配合这份副本 `retire` 仅保留当前钥，重新开始轮换。目标标记非空时禁止退休旧钥。
3. `retire` 要求双钥离线副本与当前环完全一致，核对成功后仅从在线环移除未引用的密钥。请保留旧快照对应的离线密钥，完成新部署的独立备份和恢复演练后再开放服务。

主密钥丢失或放错时，先停服，把错误文件保全在受限离线位置。让目标文件保持不存在，使用与当前实例和轮换阶段匹配的 `COPY` 或 `BOTH`。命令先核对密钥 ID 和已安装用户的密文，成功后才发布文件。轮换中恢复时另需按上节接续。损坏的不止主密钥时，使用同一时间点的整套服务副本恢复，避免只还原某一用户的密文。

```sh
uv run --frozen --project .. python -m personal_credentials recover --instance "$INSTANCE" --backup "$COPY"
uv run --frozen --project .. python -m personal_credentials verify --instance "$INSTANCE"
```

## 给工作区和适配器调用方

- 账号目录中的 `.connection-manifests.json` 记录已建立清单的插件 ID，旧账号首次升级从原安装清单 `.provision.json` 核对。冷启动仅为新增插件建立停用的空清单，已登记但缺失的清单禁止自动重建。移出注册表后，原清单和凭据仍参加整机备份校验及主密钥轮换，运行期禁止调用。
- [初始化与校验](setup.py)只接受服务端任务选择的暂存目录和账号 UUID。新建用户传入注册时启用的 Harness 集合。
- [Vault](vault.py) 为同步接口。已认证主体或受限任务取得工作区租约后创建 `Vault(instance, owner_id)`。只解析服务端 UUID，不接受请求路径。系统身份、程序策略、端点许可及用户代次仍由调用方在统一授权保护内核对。不得把磁盘清单或 `reveal` 结果用作 HTTP 响应、日志、缓存或普通备份。
- `list` 读取[个人清单](models.py)。`set_enabled` 与 `create` 使用页 revision，`edit`、`replace`、`refresh`、`disconnect` 使用连接 revision。新建或替换自动产生新 ID。先中止旧连接的任务、客户端及缓存，再断开。更新只接受明确的可编辑字段，改变端点、身份或重新授权使用新连接。
- 直接填写或从本机导入的公网地址使用 `direct_endpoint=true` 和独立的 `endpoint_id`。密文绑定包含地址、协议、标识和直填标记。旧清单缺省为 false，保持原绑定及共享端点撤销规则。
- `reveal` 与 `refresh` 还需冻结的 identity_version、同步 authorize 回调。回调须核对同一用户、任务、全局程序政策及精确服务目标，仅返回真值 `True` 才可继续。OAuth 刷新须先由适配器验证外部身份并传入匹配的身份摘要和 endpoint_id，按用户与连接串行执行。缺少可靠身份信息时需重新登录。准备外部登录、访问网络或等待进程时不持有系统写事务。
- 旧 dsh 独立订阅只保存与原环境绑定的身份摘要，官方票据不含可用来核对新版身份的用户 ID。升级时仍完整加密保存票据、连接 ID 和个人配置，暂停该连接。个人设置会提示本人在运行服务的本机重新登录。登录成功产生新连接，旧任务不得改用新连接。旧独立 API Key 不受此限制，仍按全局程序、个人权限和目标策略核对。
- 替换时对新旧两份凭据分别检查，避免旧密钥随别名、模型名或档位写入清单、发送给适配器。出站前检查本人输入，正式发布前再核对程序返回的目录。旧密文无法读取时停止替换，HTTP 仅返回通用不可用提示。先在主机上核实主密钥与备份。仅在本人确认旧连接无法恢复后，用近期认证和最新修订号显式断开该连接，再由本人重新添加。缺失的密文文件可在断开时按已清除处理，禁止自动丢弃连接或重建遗失的主密钥。
- 旧 OpenCode 的 `key`、`api` 对象均原样加密。自定义连接保留原模型列表并等待管理员批准目标及本人重新绑定。Console 仅接受同时可确定账号和组织的官方设备授权。读取顶层 `accountId/orgID` 或 `metadata.accountID/metadata.orgID`，两处同时存在时必须相同。身份摘要为 `sha256(encode([账号,组织]))`，编码见 [safe.py](safe.py)。身份不确定时密文仍保留，禁止调用和重新启用，提示本人重新登录。不从可用组织列表挑选替代项。
- [运行期续签](../personal_connections/rotation.py)占用当前任务名额，最长等待外部操作 25 秒。主动复检和续签不能同时兑换同一授权。拒绝迟到的凭据及身份变化，密文或审计写入失败时保留本地原件。提供方可能已撤销旧令牌，此时需要本人重新登录。

Windows 的[管理员原生引用](../personal_connections/windows_codex.py)仅对默认 Codex 配置和登录文件检查标准沙箱组的继承只读权限。[实例文件校验](../identity/storage.py)仍拒绝一切额外授权。Codex 原生发现允许经过相同文件检查的空 `config.toml` 表示默认配置，登录文件和凭据库仍须非空。本机续订由原 CLI 完成，Curio 下次使用时重新核对同一账号的授权。管理员开启原生复用后，由 agy 自行核验系统登录，Curio 不复制系统凭据。

[本机连接](../personal_connections/native_sources.py)以固定来源键区分授权位置，账号身份另行绑定。展示别名不参与 ID 和目录修订。变更来源键前检查[已停用来源与升级规则](../../../../docs/系统设计/专题设计/管理员本机原生复用.md)。

## 管理员使用本机连接

本机管理员从设置中打开已启用的 Harness，点击「使用本机连接」。仅在点击时读取运行 Curio 的系统账号的[受支持来源](../personal_connections/local_sources.py)。应用不回写原文件。导入后以个人加密副本调用，本人登录任一设备均可直接使用。更换密钥或访问授权失效时重新选择。普通用户和公网会话没有此入口。

- Codex 读取 `CODEX_HOME` 下的 `auth.json`（默认 `~/.codex`）或服务进程的 `OPENAI_API_KEY`。Antigravity 支持 `GEMINI_API_KEY`、Google 文件登录和经 agy 确认的本机系统登录。DeepSeek Harness 读取 `DSH_HOME`（默认 `~/.dsh`）的官方授权、Key、配置档和自定义模型，也支持 `DEEPSEEK_API_KEY`。
- OpenCode 使用[用户级读取器](../opencode/local_providers.py)，支持凭据库、旧版授权文件、JSON 和 JSONC 的静态配置。兼容 OpenAI 的自定义服务需明确地址、可用模型和 Key。未批准时先单独批准目标地址。不会解析任意环境或文件引用、执行配置脚本或载入项目配置。
- [OpenCode 内网连接](../isolation/README.md#opencode-本机内网连接)由本机管理员导入，随后本人可跨设备管理和执行。地址批准与凭据一同绑定到个人连接，断开或替换后失效。旧清单中的设备限制自动失效，无需重新导入。
- 以下自动续签规则适用于在应用内独立登录的订阅。Codex、OpenCode 本机导入只使用当前访问授权，不复制刷新令牌。

## 个人连接与原生登录

[个人接口](../../../../docs/系统设计/接口设计.md#93-现有路由收口)统一使用本人工作区。先读取个人页及 revision，通过当前会话复核后开始授权，保留返回的 login_id 直至结束。设备切换、程序变更或授权过期后重新开始。登录与复检只提交到本人的清单。后台执行依据[任务授权](../workspaces/tasks.py)重新申请私有凭据，不使用登录事务缓存。

- [Codex](../isolation/codex/) 独立登录支持浏览器与设备码，由 app-server 续签。执行与目录中的 ACP 快照不含 refresh token。问答前若上次刷新已满一天、时间缺失、无法解析或位于将来，先续签。目录复检沿用此判断，唯有刷新时间因系统校时领先当前时间不超过 10 秒时，先用当前凭据在线核验，避免刚登录就重复兑换。此差异仅影响复检顺序，不延长凭据、会话或检查期限。
- 复检先用当前凭据时，只有目录明确返回 401，才在本次复检内提前续签一次并以新凭据读取目录。403、网络异常、账号路由拒绝和目录格式错误均不触发续签。目录与账号核验都须成功。API Key 与仅有访问凭据的本机连接不得续签。不得重放令牌兑换、问答或工具请求。
- 本人可提交 OpenAI API Key ，仅在固定官方出口使用。替换和删除后重建均不得复用旧连接修订号，避免迟到的断开误删新凭据。工作区要求重定位到未验证域名时不跟随。订阅额度由当前连接的 ACP 数据与同次授权的官方用量响应核对。独立查询不创建对话、不触发登录，禁止依据模型名、其他用户或上次程序的读数补全。
- [Antigravity](../isolation/antigravity/) 的 Gemini Key 只在固定官方出口由服务端注入。[Google 订阅](../isolation/antigravity/google.py)在私有 HOME 运行官方登录，只处理单一已有方案。个人文件授权和对应状态检查要求非空授权文件与会话标记。旧标记或新版空标记统一映射到原有两字段，经身份复核后存入本人加密凭据库。续签只发布同一身份的变更。个人连接不读取宿主登录。管理员另行开启[本机原生复用](../personal_connections/native_sources.py)时，由服务端只读检查官方两份文件，在独立临时环境中核对身份，允许空的会话标记。原生授权和临时续签不写入凭据库或原程序。生成进程不能写回凭据，也不切换到 Key。工具证据按连接、模型和程序指纹分开。
- 实际组合见[程序资格](../account_programs/README.md#隔离资格与升级)。限已验证组合。可在隔离环境中以已校验的本机二进制绝对路径设置 `CURIO_TEST_CODEX`、`CURIO_TEST_CODEX_ACP`、`CURIO_TEST_NODE`、`CURIO_ISOLATED_AGY`，在后端目录使用临时 HOME 运行 `uv run --frozen pytest tests/check_isolated_codex.py tests/test_isolated_antigravity.py tests/check_isolated_accounts.py`。这些用例运行真实程序，模拟上游，禁止使用真实授权。另见[凭据测试](../../tests/test_personal_credentials.py)、[个人接口测试](../../tests/test_personal_connections.py)和 [Codex 协议测试](../../tests/test_isolated_codex.py)。

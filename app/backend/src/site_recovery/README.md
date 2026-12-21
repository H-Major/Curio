# 账号实例整机备份与恢复

仅由持有实例文件权限的运维人员在服务电脑离线操作。无 HTTP、WS、设置页或管理员代取接口。此操作可接触所有用户的数据，须按整机秘密保管。个人备份仍按[本人备份与恢复](../../../../docs/系统设计/数据库设计.md#本人备份与恢复)处理。0012 及更早的单用户目录走[迁入前冻结](../../README.md#从单用户版迁入)。

## 适用范围

[命令](__main__.py)针对已认领、系统库 s0003、所有个人库 0014 的一致停服时点，也接受整套 s0002 配 0013 的旧实例。离线核验按原版本检查归属与标记，遇到混合版本或未完成的换库就停止。旧实例先按原版本恢复，首次普通启动时再[升级偏好](../../README.md#账号版-harness-偏好升级)。如需回退应用，须先保全升级后的新增数据，并使用匹配旧程序的完整副本。

恢复前先验证[独立登记簿](register.py)中最新未使用的停服记录。先登记会锁住原实例。选择原机复服或恢复到新目录会消耗这次资格。两者不能同时生效。只做 `verify` 不消耗资格。

- 适用于受控停机切换、迁机和已登记停服副本的恢复。原机复服后，旧归档只能作为保全资料。后续写入必须重新停服、重新归档和登记。没有持续复制，也不会用上次停机的状态推断后来发生的删除、禁用、改密或连接撤销。
- 突发事故后缺少最新有效登记、原机是否重新写入不清楚、保管人不能证明登记簿完整，均保持封闭。保全镜像、外置密钥与最新撤权资料，在隔离环境修复并重新取得一致证据。不得用旧库或旧登记簿覆盖当前数据，不得手删标记或改表放行。
- 登记簿由独立保管人交接，按实例保存唯一、有顺序的原本，每次操作核对最新序号和结果，另行留存交接记录。登记簿需要支持原子排他建文件、硬链接和持久同步。不能同时使用两份可写副本。程序可拒绝错实例、缺条、已使用、错序和不匹配的归档。若有权限的人连同全部外部证据一起回滚，应用无法独立识别。

## 操作前

1. 保留外层认证，停用生产转发，验证独立的本机管理路径。先排空问答、工具、登录、下载、上传、换库与用户清理，再停服。保全升级来源和旧版本的独立副本。用同版本的受信任代码及锁文件，在维护窗口前准备好 Python 3.12 和 `recovery` 依赖组。先按[维护终端准备](../../README.md#维护终端准备)确认 `uv` 可用。各组命令均在 `app/backend/src` 运行，已进入该目录时跳过 `cd`。
2. 确认 `INSTANCE` 为已安装数据根。若存在 `credential-system/key.json`，显式设置 `CURIOTREE_VAULT_KEY_FILE` 指向该实例现用的独立文件，包括以前按目录派生的默认路径。先运行[主密钥核验与备份](../personal_credentials/README.md#停服维护)，确认能核验所有活动密文。备份命令会写审计，应在登记之前完成。密钥备份单独离线保管。只有从未初始化过凭据密钥且没有密文的实例可以省略。
3. 下表变量均为操作人自行指定的仓库外绝对路径。使用互不嵌套的独立受限目录，文件和目录均归服务账号。POSIX 使用目录 0700、文件 0600，Windows 须限制 DACL。禁止软链接、重解析点、硬链接别名和目录树中的其他挂载。原机、归档、解密文件、凭据主密钥和登记簿分别保护。命令只接受路径，不传入任何密钥内容。

| 变量 | 要求 |
| --- | --- |
| `ARCHIVE` | 加密归档新文件。预留完整数据及程序占用、tar 和加密开销，不能覆盖旧文件 |
| `KEY` | 该归档独立的 age 解密文件，新建。遗失无法解密 |
| `LEDGER` | 保管人提供的该实例登记簿目录。初次使用空目录，后续使用同一原本，包含隐藏文件 |
| `GENERATION` | 本次 `witness` 返回且保管人确认的最新序号。不可从归档自行推导 |
| `TARGET` | 不存在的新目录。其父目录须私有，预留解密数据、校验与 SQLite 日志空间。核验和恢复过程中会在该盘产生私有明文暂存目录，应使用受保护的加密卷 |

## 停服、登记与核验

以下为 POSIX 终端命令，PowerShell 使用相应的环境变量表达式。每步核对退出码和结果，出现非零立即停止。先创建归档，再独立读取原机登记。登记后按上表设置 `GENERATION`。交接时分别核对受保护的归档、解密文件、凭据主密钥及登记簿。换机核验时将凭据主密钥的受限工作副本放到新环境独立目录，显式指定路径。

```sh
cd app/backend/src
uv run --frozen --group recovery --project .. python -m site_recovery capture --instance "$INSTANCE" --archive "$ARCHIVE" --key "$KEY"
uv run --frozen --group recovery --project .. python -m site_recovery witness --instance "$INSTANCE" --ledger "$LEDGER"
```

```sh
uv run --frozen --group recovery --project .. python -m site_recovery verify --archive "$ARCHIVE" --key "$KEY" --ledger "$LEDGER" --generation "$GENERATION" --target "$TARGET"
```

`capture` 不改变开放策略。只生成归档无法恢复。成功登记后原目录含 `.curio-source-frozen`，服务与常规离线维护拒绝启动。登记不会信任归档提交的身份或摘要。核验须能读取独立登记簿、验证全部字节、复核数据库、所有者、个人备份、现用凭据、附件和目录并完成一次隔离处理，结果不发布。若归档与停服点不一致，在仍封存的原机重新 `capture` 到两个新文件并重新核验。

## 二选一

**原机继续使用**。在原机运行下列命令。先追加本次恢复资格已使用的记录，再解除原目录的停服标记。原机保留停服时的策略和设备授权。确认入口仍受保护后按原配置重启。

```sh
uv run --frozen --group recovery --project .. python -m site_recovery resume --instance "$INSTANCE" --ledger "$LEDGER" --generation "$GENERATION"
```

**切换到新目录**。原机继续封存。仅在核对最新撤权、墓碑、登记与保管记录后运行。命令先复核原始内容，再清除会话、撤销未用码、换代、封闭入口并登记唯一的新副本。成功后数据根为 `$TARGET/instance`，不能把上一级目录当成数据根。

```sh
uv run --frozen --group recovery --project .. python -m site_recovery restore --archive "$ARCHIVE" --key "$KEY" --ledger "$LEDGER" --generation "$GENERATION" --target "$TARGET"
```

1. 保持原机离线，交接只允许一个实例写入。检查 `site.offline_restore` 审计，核对禁用、待删及其期限、已清除墓碑、同邮箱重注册后的 UUID 和最近授权变更。记录不含问题、邮箱、域名、用户路径或秘密。
2. 先将维护目标和服务目录都切到新实例。Bash 执行 `export INSTANCE="$TARGET/instance"` 和 `export CURIOTREE_DATA="$INSTANCE"`。PowerShell 执行 `$env:INSTANCE = Join-Path $env:TARGET 'instance'` 和 `$env:CURIOTREE_DATA = $env:INSTANCE`。确认 `CURIOTREE_VAULT_KEY_FILE` 指向新环境独立的主密钥工作副本，使用新的备份文件路径执行[主密钥核验、轮换与旧钥退休](../personal_credentials/README.md#停服维护)，保留与各时点匹配的独立密钥备份。从未初始化过主密钥且无密文的实例可跳过密钥维护。核对本机服务账号、构建、凭据密钥路径、密码字典、证书、主机程序及运行时。不得重启原机复用同一密钥。
3. 保持外部保护，先仅本机管理员重新登录。确认旧设备、未用码和旧库代次均不能操作。逐项复核程序资格、个人授权、端点和沙箱配置，按需重新授权。确认禁用状态和墓碑仍然有效。公网、普通用户、程序与端点未核清前均保持关闭。实际切换遵守[取消 Basic Auth 前的检查](../../../../docs/技术验证/多用户管理与身份认证系统验证方案.md#取消-basic-auth-前的检查)。

## 故障处理

| 状况 | 处理 |
| --- | --- |
| 服务占用、工作区正在准备、上传预留、未完清理或换库 | 若尚未登记，保留外部认证，让原版本在独立保护下完成冷启动回收，排空后重新停服。只在已停服务上等待无法清理预留 |
| 密钥不符、轮换未完、旧版或损坏数据库、归属或附件不符 | 保持封闭，核对同一时点的独立资料。不能用空密钥、旧令牌或手动删除数据修复 |
| 登记、原机复服中断 | 确认登记簿与源目录是原本，重试同一 `witness` 或 `resume`，核对原序号。登记簿破损或有未知条目时停止并保全现场 |
| 恢复中断，保管人确认仍是未使用的停服记录 | 保留原目录及失败目录，重新核验后换新 `TARGET`。未完成目录含 `.curio-recovery-pending`，不能启动 |
| 已登记恢复选择，新副本尚未解除保护 | 仅对同一份仍带保护标记的新副本运行下方 `finish`。它核对登记时已隔离副本的完整摘要，拒绝其他时点或已启动副本。失败时不得手动移除标记 |
| 切换后发现问题 | 先恢复外层保护并终止既有长连接，或关闭转发。停写并保全新数据，按[升级与回退演练](../../tests/CUTOVER.md)决定是否只允许前滚。不得用旧库覆盖新增内容 |

```sh
uv run --frozen --group recovery --project .. python -m site_recovery finish --ledger "$LEDGER" --generation "$GENERATION" --target "$TARGET"
```

[归档层](archive.py)通过 [pyrage](https://pypi.org/project/pyrage/1.4.0/) 使用 [age](https://age-encryption.org/) 的 X25519 收件人加密。未压缩的 tar 流以固定次序和规范化元数据生成，归档期间不另落明文 tar。恢复时先验证外层大小与摘要、解密内容与独立记录，再逐项解包到受限暂存区，拒绝链接、越界路径、设备、稀疏项和重复项，复核展开后的完整摘要。参见 [Python tarfile 解包安全说明](https://docs.python.org/3.12/library/tarfile.html#extraction-filters)。[状态核验](state.py)在独占锁内执行 SQLite [完整性、外键及 WAL 检查点](https://www.sqlite.org/pragma.html#pragma_wal_checkpoint)。回归见[整机测试](../../tests/test_site_recovery.py)。

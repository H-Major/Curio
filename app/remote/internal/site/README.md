# Curio 中转站账号与运维

AC-51 站点模块。构建、部署和第一次启动见[部署说明](../../deploy/README.md)。站点只管理本站账号、登录、准入和统计。目标主机负责最终业务授权。

## 用户注册与升级

- 站点首次 `serve` 升级至 r0007。r0003～r0006 站点保留已有账号和进行中的名额。r0003、r0004 直接升级会保留旧版免码注册重试兼容；已运行 r0005 的站点无法可靠区分新旧记录，旧版带码请求重试可能冲突，账号若已创建可直接登录。**更早版本经过 r0003 时会清空旧普通账号、旧凭据、登录、用量及账号专属套餐**，不迁移匿名账号。保留站点身份、管理员、管理审计、共享套餐、邀请码和已兑换次数。旧匿名用户按站点当前要求重新注册，已耗尽的邀请码不能复用。升级前停服并完整备份，回退时恢复对应版本的数据。旧套餐的月额度、超额带宽和当月用量保留，日用量从升级时起累计。仅 `check` 不执行此升级。
- Web 管理后台「注册与邀请 → 生成邀请码」默认随机生成，也可选择「自定义」创建一个码，去除首尾空白后限 1～128 个 Unicode 码点，区分大小写。已创建的码永久占用。简短的码容易被猜到，建议设置较短有效期和有限次数。
- 安装端可注册和登录，网页门户仅支持登录。`invite_code` 模式默认需邀请码，管理员可在「注册与邀请」选择限额或不限人数和免码套餐。填码按码分配套餐，错码拒绝。空码注册成功才扣限额名额。用户名限 3～32 位英文字母和下划线，至少一个字母，忽略大小写并保留原拼写。密码为 8～128 个 Unicode 码点，保留空格。服务器以随机盐和 Argon2id 保存校验值，管理页可按用户名搜索账号，不能查看密码。
- `GET /relay/v1/meta` 返回 `password_login: true`。先由安装端代理 `POST /accounts` 注册，再 `POST /sessions` 登录，二者均以 `/relay/v1` 为前缀。账号凭据不再使用通行证、恢复码或手动网页码。仅从安装端切至指定电脑的兼容网页时签发一次性跳转凭据，一分钟内有效。
- 普通账号密码登录按用户名和源 IP 分别累计失败并退避，超限返回 429 和 `Retry-After`。详见[限流与可观测性](../../../../docs/系统设计/专题设计/中转服务器.md#限流与可观测性)。

## 在线连接

[公网直连与 STUN](../../deploy/README.md#公网直连与-stun)按站点选择启用。管理页「在线设备与连接」可按用户名、账号和路径查看。直连仅展示双方当前控制连接一致上报的路径和站点临时编号。控制断线或上报过期后隐藏，不能据此判断两台电脑已经断开。中转和候位仍按站点实际路由统计。只有中转和候位提供断开操作。

## 管理入口

站点 `/admin` 与 `/connect` 身份独立。首次注册和恢复见[部署步骤](../../deploy/README.md#首次登录管理后台)。每站一个管理员。管理页刷新、关闭、服务重启、空闲 30 分钟或登录满 12 小时需重新登录。修改密码或本机重设使全部管理登录失效。

Web 与 CLI 共享运维状态和审计。网页分别编辑站点令牌模式、不限人数注册及其 `open_plan`、默认配额会按结构重新写入 `site.toml` 并热加载，原有注释和排版不保留。配置目录需允许服务用户替换文件。已手改配置请先 reload。页面不提供证书私钥、站点令牌或配置路径编辑。

管理命令默认读当前目录的 `site.toml`。可在子命令后指定 `--config /绝对路径/site.toml`。init、check、serve 在启动前或启动时使用，其余命令连接正在运行的服务。Unix 使用私有目录中的套接字，Windows 使用限定用户的命名管道。多条指令用同一个服务账号执行。

```sh
curio-relay invite issue --count 3 --max-uses 2 --ttl 7d --batch pilot
curio-relay invite list --batch pilot
curio-relay plan set --id trial --slots 2 --normal-bytes-per-second 1250000 --daily-bytes 1000000000 --monthly-bytes 5000000000 --overage-bytes-per-second 524288
curio-relay invite issue --plan trial --ttl 24h
curio-relay account usage --id "$ACCOUNT_ID"
curio-relay account plan --id "$ACCOUNT_ID" --slots 4 --monthly-bytes 20000000000
curio-relay stats
curio-relay reload
```

- `plan set` 完整设置套餐，日常带宽（B/s）与日额度（字节）省略或填 0 表示不限。`account plan` 只改指定项，用 0 解除日常限速或日额度。月额度和日月共用超额带宽须为正。
- 签发时返回仅展示一次的 JSON 数组，每项含邀请码 ID 和原码。列表只含管理字段。单个邀请码每次注册成功都创建独立账号。账户 ID 取本站登录结果的 `relay_account_id`。可用 `invite revoke --id "$INVITE_ID"` 或 `invite revoke --batch pilot` 停止继续兑换。加 `--suspend-issued` 才暂停关联账号的中转和清退网页会话，保留有效 LAN 身份。
- `account ban --id "$ACCOUNT_ID"` 撤销该账号的全部登录。解封用 `account unban --id "$ACCOUNT_ID"`，原登录保持失效。默认档由配置管理，共享档名称为小写字母开头的 1～32 位字母、数字、短横或下划线。单账号调整使用独立档位。stats 输出聚合值。
- init 默认 `--auth-mode invite_code`。选择 `static_token` 时，可用 `--token-file` 指定已有私密文件，否则生成 `data/site.token`。令牌不经命令行传入。使用 `none` 仍须按个人账号登录。修改准入模式、权重、默认档位或本地证书后 reload。调整监听、存储位置、区域或 TLS 模式需重启，origin 变更必须显式迁移。
- 自签 HTTPS 使用 ECDSA P-256。直连 CA、Ed25519 证明和站点 HTTPS 证书独立。离线端只能核对已知撤销和证明期限。恢复联网后从账号撤销修订补齐。转发、流量和选路规则详见[中转服务器设计](../../../../docs/系统设计/专题设计/中转服务器.md)。

## 维护入口

| 入口 | 职责 |
| --- | --- |
| [site.go](site.go)、[http.go](http.go) | 认证后向网关交付会话上下文。清除外层 Cookie 和 bearer。网页 WS 首帧仍由网关核对 |
| [store.go](store.go)、[schema.sql](schema.sql)、[login.go](login.go)、[password.go](password.go)、[r0003](password_schema.sql) | SQLite 单连接、原子兑换、会话与撤销。回调在数据库事务之外执行 |
| [usage.go](usage.go)、[r0007](quota_schema.sql) | 逐帧累加日月用量，按 1 秒或 1 MiB 结算。批次号和游标同事务，结算故障阻止新准入 |
| [config.go](config.go)、[certs.go](certs.go) | 配置与站点身份、TLS 证书、节点证明和站点私密目录检查 |
| [cli.go](cli.go)、[admin.go](admin.go) | 生命周期、管理命令、邀请、封禁和档位调整 |
| [管理员](administrator.go)、[迁移](admin_schema.sql)、[管理接口](admin_http.go) | 本机领取、管理员身份、会话及静态资源路由 |
| [操作](admin_operations.go)、[查询](admin_snapshot.go)、[Hub](../relay/admin.go)、[管理页](console/) | 版本检查、审计、分页、实时连接、[AC-55 系统设计](../../../../docs/系统设计/专题设计/中转站Web管理后台.md) |

## 验收记录

[AC-55 分项记录](../../../../docs/docs-for-agents/开发日志/2026-12-30-12-中转站Web管理后台.md#系统设计与实施)覆盖首次建号和恢复、Web 与 CLI、真实回环 HTTPS 和多端布局。

2026-12-30，WSL2 Linux amd64，Go 1.27.5。证据仅适用于本次隔离临时目录、合成账号和回环网络，未使用日常工作区。

- RC-06～08、09、16 分项。运行 [站点用例](site_test.go) 及受影响的 race 检查。覆盖多用码三次并发只有两次成功、丢回执核实、限频、准入模式、双站隔离、撤销快照、封禁和解封、热重载失败保留原档、用量重提和停服恢复。真实回环 HTTPS 验证 Cookie、CSRF、一次码交接至其他账号、直连证书用途和站点生成的 URI。可在 `app/remote` 选择对应的 `go test -race ./internal/site -run 用例名` 复查。
- RC-03、06、09、16 分项。使用 Ubuntu Nginx 1.18.0，在临时目录将[代理示例](../../deploy/nginx.example.conf)的地址、端口、证书文件替换为隔离回环参数。验证 HTTPS/WSS 前置终止后回源至真实站点。门户 WSS 正确 Origin 与首帧收到 snapshot，错误 Origin 返回 403。模拟主机通过数据 WS 按帧确认一次 100 MiB 合成 PUT，载荷内容与双向计量一致。复用六节点队列场景，验证同 view 去重、队首取消、超过 10 秒重新签发数据票、单侧超时让位。Linux inotify 监听请求体及代理等五个临时目录，期间未见文件创建、移动或修改。这些操作未覆盖真实主机落盘、300 秒以上长传或公网隧道。
- [服务单元](../../deploy/curio-relay.service)替换为临时可执行文件路径后通过 systemd-analyze verify。使用 systemd 用户级临时单元实测自签 HTTPS 就绪、reload、stats、SIGTERM 和退出后 check。项目 Python 3.12 与 curl 指定测试证书可验证连接，系统 Python 3.8 的 OpenSSL 1.1.1 只指定自签叶证书时未通过。浏览器仍需单独处理信任。
- Windows amd64 完成站点包交叉编译。Docker Compose 2.35.1 通过 config 校验。Docker 守护进程不可用，未实测镜像构建、容器启动和卷恢复。尚未验证真实公网域名、ACME、外部隧道、特权端口下的系统级服务和 Windows 命名管道。

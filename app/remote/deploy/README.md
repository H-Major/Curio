# 部署 Curio 中转站

**升级已有站点**　先停服并备份配置和整个私有数据目录。新版首次 `serve` 自动升级至 r0007。r0003～r0006 站点保留现有账号和会话，在途名额沿用原套餐。r0003、r0004 直接升级时保留旧版免码注册重试兼容；已运行 r0005 的站点无法可靠区分新旧记录，旧版带码请求重试可能冲突，账号若已创建可直接登录。站点和安装端按同版更新。更早版本经过 r0003 时会**清空旧匿名普通账号、登录、凭据、用量和个人套餐**。保留站点身份、管理员、审计、共享套餐、邀请码和已用次数。旧匿名用户需升级客户端后重新注册，已耗尽的邀请码需另发。旧套餐的月额度、超额带宽和当月用量保留，日用量从升级时起累计。仅 `check` 不执行迁移。切勿重新 init。旧二进制无法打开新库，回退须恢复匹配备份。

站点是独立的 `curio-relay`。它内嵌正式门户，用自己的 SQLite 和直连签发密钥。每个数据目录只运行一个写进程。部署时保留 [AGPL 许可](../../../LICENSE.txt)、[第三方声明](../../../THIRD_PARTY_NOTICES.md)及对应材料。站点日常操作见[账号与运维](../internal/site/README.md)。

<a id="quick-deploy"></a>
## 一键部署与更新

在自己的电脑上打开 **Curio 源码根目录**。仅远端中转站需要公网地址，客户端可直接使用安装包。

| 运行位置 | 准备 |
| --- | --- |
| 本机 Linux、WSL 或 macOS | uv 或 Python 3.12、Node 22、项目指定的 pnpm、Go 1.26+、OpenSSH。使用私人交互终端 |
| 远端 Linux x86_64 / ARM64 | 推荐 Ubuntu 24.04 或 Debian 12。需要 SSH、root 或 sudo、Bash、systemd、Python 3.11+、tar、OpenSSL、iproute2、util-linux 和 diffutils。不需要 Docker 或 Nginx |
| 网络 | 域名先解析至服务器。放行 SSH 管理来源、对外 HTTPS 端口（默认 TCP 443）。自动 IP 证书还需要 TCP 80。确保能访问证书服务。脚本不改 DNS、防火墙、安全组或 SSH 配置 |

### 首次部署

```bash
uv run --no-project --python 3.12 python app/remote/deploy/deploy.py
```

有 Python 3.12 时也可直接用 `python3 app/remote/deploy/deploy.py`。按提示填写四项。

1. SSH 地址，如 `ubuntu@server.example.org:2222`，也可用 SSH 配置别名。首次连接在可信的主机控制台核对指纹。
2. 用户访问的中转站域名或公网 IP，例如 `relay.example.org`。不填路径，IPv6 用方括号。
3. 登录方式选密码或密钥。密码、密钥口令由 OpenSSH 提示。使用自定义密钥时填写本机文件路径，回车可沿用 SSH 默认配置。私钥不上传。
4. HTTPS 默认自动申请，先确认 [Let's Encrypt 条款](https://letsencrypt.org/repository/)。也可使用服务器已有的证书和密钥，或自签。

| 证书 | 行为 |
| --- | --- |
| 域名自动 | 内置 ACME 在首次 HTTPS 握手时申请并续期，须让公网 TCP 443 直达中转进程，勿开启 CDN 代理 |
| 公网 IP 自动 | [Certbot 短期证书](https://letsencrypt.org/2026/03/11/shorter-certs-certbot)，需让 TCP 80 可用于 HTTP-01。在 `/opt/curio-relay-acme` 创建独立环境，从 PyPI 安装 Certbot 5.4 以上的 5.x，缺少 venv 时用 APT 安装。每日两次检查续期并按需重载服务 |
| 已有证书 | 输入远端 PEM 证书链和未加密私钥的绝对路径。复制到服务私有目录，更新后同步替换副本并 reload。客户端需信任签发机构 |
| 自签 | 适合裸 IP。终端从 SSH 获取指纹并核对实际 HTTPS 证书。客户端先填写指纹，浏览器需独立信任该证书 |

[本机脚本](deploy.py)自动识别架构、构建、上传程序与许可材料。[安装程序](install.sh)检查冲突并以独立用户初始化，安装 systemd 服务和开机启动。检查通过后按提示领取首次密钥，在 `/admin` 设置管理员密码并生成邀请码。普通用户在客户端「设置 → 远程连接」注册后可在 `/connect` 登录。已有目录、账号或端口冲突会停止。若已启动但外部核对失败，先查网络和 `systemctl status curio-relay`，按[首次登录](#首次登录管理后台)继续，勿删除数据重装。

### 更新中转程序

```bash
uv run --no-project --python 3.12 python app/remote/deploy/deploy.py --update
# 已保存 SSH 别名和密钥时可直接指定
uv run --no-project --python 3.12 python app/remote/deploy/deploy.py --update --ssh my-relay --auth key
```

只更新选定服务器，用当前工作区源码，不自动拉取 Git、不重新 init、不更换站点或证书。只改客户端时无需更新中转站。只更新已支持外置介绍页的站点首页可用 [update_intro.py](../../../scripts/update_intro.py)。

- [更新程序](update.sh)要求正在运行的标准 systemd 单元，配置为 `/var/lib/curio-relay/site.toml`，数据为该目录下的 `data`。支持直连和已有反代。发现旧匿名账号库、定制单元或其他数据目录时停止，请按本文开头的升级说明处理。
- 程序内容相同时只核对健康状态。变更时会短暂断连。停服后在 `/var/backups/curio.*` 备份程序和完整私有目录，离线检查通过才替换。启动后从服务器本地[验证](verify.py)站点身份、用户、管理页和连接入口。验证失败自动恢复旧版，原始失败目录保留在备份中。备份含敏感数据，仅限站点维护者访问。
- 更新不验证外部 DNS 或入口代理。升级期间避免注册和管理写入。主机断电等中断无法保证自动回退，人工恢复时先停服，成对恢复备份中的 `state` 和 `curio-relay`，保留属主和权限。

## 构建与首次启动

从仓库根目录执行。需要 Go 1.26 或更高版本、Node 22、项目指定的 pnpm、Python 3.12。只需站点时不必构建桌面代理。

```sh
pnpm --dir app/frontend install --frozen-lockfile
python app/remote/build_remote.py site
```

生成的 `app/remote/bin/curio-relay` 包含本次构建的前端。以下命令假设该程序已放到 PATH。将站点存储放在仓库外，使用专用非特权账号。配置文件、私钥及数据库由服务账号独占，Unix 文件权限为 0600，数据目录为 0700。Windows 须预先在专用账号下配置等效目录 ACL。

### 方案一　公网域名或 IP

将示例地址换成实际地址。域名先指向服务器，对外提供 TCP 443，由站点使用 ACME 的 TLS-ALPN 验证与续期。[公网配置](public.example.toml)供核对生成结果，首次使用必须执行 init 生成站点身份。默认要求邀请码注册。管理员可在「注册与邀请」开启免邀请码注册，选套餐并指定人数或不限人数。持码者优先兑换码绑定的套餐，不占免码名额。更换免码套餐只影响后续注册。要改数量请先关闭再重新填写，名额用完自动恢复邀请码注册。

在「套餐与配额」编辑默认档或共享档，也可在用户详情调整独立档。日常带宽（Mbps）和每日流量（GB）填 0 表示不限。每月流量（GB）与超额后带宽（Mbps）必须大于 0。每账号上下行合计，按 UTC 自然日和自然月统计，任一额度用完即执行超额带宽，且不超过日常上限。改档不清零，直连免计量。

```sh
curio-relay init --config /var/lib/curio-relay/site.toml --origin https://relay.example.org
curio-relay check --config /var/lib/curio-relay/site.toml
curio-relay serve --config /var/lib/curio-relay/site.toml
```

- 使用现成证书时给 init 加 `--tls-mode files --cert-file /绝对路径/fullchain.pem --key-file /绝对路径/privkey.pem`。更新证书后运行 reload。私钥应为服务账号在受限目录中的普通文件。
- 裸 IP 使用 `--origin https://实际IP:9443`。服务默认在该端口生成并使用 IP SAN 自签证书。安装端配置 init 输出的指纹，运行中可用 `cert fingerprint` 复查。浏览器需自行信任证书或改用已受信任的站点。只给安装端配置指纹无法让浏览器直接访问。
- 系统禁止普通用户绑定低端口时，使用下方 systemd 配置，或让前置设备将公网 TCP 443 原样转到 `--listen :8443`。保持 origin 为用户实际访问的 HTTPS 地址，默认 443 不写端口。

### 方案二　同机反代或自建隧道

本机仅监听回环端口。前置服务负责公网 HTTPS/WSS 并保留 Host、Origin 和 Upgrade。[反代站点配置](proxy.example.toml)和 [Nginx 示例](nginx.example.conf)配套使用。按实际情况替换域名及证书路径。

```sh
curio-relay init --config /var/lib/curio-relay/site.toml --origin https://relay.example.org \
  --tls-mode proxy --listen 127.0.0.1:9080 --trusted-proxy 127.0.0.1
curio-relay check --config /var/lib/curio-relay/site.toml
curio-relay serve --config /var/lib/curio-relay/site.toml
```

只有受信的同机前置程序会**覆盖** X-Real-IP 时才填写 trusted-proxy。隧道代理在其他机器时使用加密回源，不将明文回环端口映射到公网。禁用业务路径的请求和响应缓冲、缓存、请求正文采样及 URI 日志。测试双向 WSS 和大文件慢传，核对上游的体积与空闲限制。第一阶段无需暴露 UDP 端口。

## 公网直连与 STUN

先备份并更新站点，再更新两台电脑。新协议不保留旧安装端的中转回退。默认 `stun = []` 且无 UDP 监听，HTTPS/WSS 仍能协调可路由的 IPv6、IPv4 地址。需要查询 NAT 映射时，在 `site.toml` 顶层替换原 `stun` 项。例如站点有可直接到达的 UDP 3478 时使用以下设置。

```toml
stun = ["stun:link.example.org:3478"]
stun_listen = ":3478"
```

将示例域名换为实际 UDP 地址，按需放行 UDP 3478，重启站点。HTTP 反代不能代转 Binding。只公布外部服务时省略 `stun_listen`，最多配置四个服务。外部服务能看到请求来源。绑定地址变更需重启，单独变更公布列表可 reload，安装端下次建立控制连接时读取。内置服务仅处理限频的 Binding，不提供 TURN。客户端「测试连接」以实际 Binding 回包显示 STUN 可用性，最终能否直连以选机后路径为准。

## 首次登录管理后台

1. `serve` 首次启动时生成 24 小时有效的一次性密钥。前台启动且输入输出均为交互终端时直接显示管理地址、密钥和 UTC 截止时间。妥善保管，避免共享屏幕、录屏和终端记录。托管或重定向启动只显示领取指引。
2. 托管部署等服务启动后，在服务器交互终端任选**对应的一条**命令。普通部署在配置目录运行 `curio-relay admin claim`。使用下方 systemd 示例或 Docker Compose 示例时分别执行对应行。

```sh
sudo -u curio-relay /usr/local/bin/curio-relay admin claim --config /var/lib/curio-relay/site.toml
docker compose -f app/remote/deploy/compose.yaml exec relay /usr/local/bin/curio-relay admin claim
```

3. 在浏览器打开站点的 `/admin`（例如 `https://relay.example.org/admin`），确认地址和证书，粘贴密钥，设置用户名与密码。创建后直接进入概览，点「生成邀请码」并复制给用户。日后用管理员用户名和密码登录。普通用户在安装端凭邀请码设置独立用户名和密码，注册成功后再登录。反代需转发 `/admin` 及其子路径并保留 Origin、Host 和自定义管理请求头，不记录请求头与正文。
4. 密钥只能领取一次，重启不续期。未注册时遗失或过期，将上述命令的 `claim` 换为 `reissue`，直接获得新密钥。注册后如忘记密码，换为 `reset` 在终端按提示重设，会注销所有管理会话。不要把密钥或密码放在命令参数或 URL。以上操作均需运行中的服务及其系统账号，不支持输出重定向。

## 用 systemd 托管

先创建非特权系统用户和同名组 `curio-relay`，将二进制安装为 `/usr/local/bin/curio-relay`。由系统管理员准备目录，然后选择前述任一方案，以该用户执行一次 init。直接绑定 TCP 443 时仅给服务单元绑定低端口的能力，交互式 check 可改在有相同能力的环境执行。以服务单元代替手动 serve。以下安装命令在仓库根目录执行。

```sh
sudo install -d -o curio-relay -g curio-relay -m 0700 /var/lib/curio-relay
sudo -u curio-relay /usr/local/bin/curio-relay init --config /var/lib/curio-relay/site.toml --origin https://relay.example.org
sudo install -m 0644 app/remote/deploy/curio-relay.service /etc/systemd/system/curio-relay.service
sudo systemctl daemon-reload
sudo systemctl enable --now curio-relay.service
sudo -u curio-relay /usr/local/bin/curio-relay stats --config /var/lib/curio-relay/site.toml
```

已有实例跳过 init。服务通过 [curio-relay.service](curio-relay.service) 限定可写路径。可用 `systemctl reload curio-relay` 重新加载配置，使用 `systemctl stop curio-relay` 排空并停服。

## 用 Docker Compose 托管

在仓库根目录以 [Compose 配置](compose.yaml) 构建 [Dockerfile](Dockerfile)。容器以 UID 65532 运行，配置与数据均在具名卷的 `/state/relay` 中。下面示例对外使用 443，容器内部使用 8443。Compose 的临时 run 默认不发布端口。

```sh
docker compose -f app/remote/deploy/compose.yaml build
docker compose -f app/remote/deploy/compose.yaml run --rm relay init --origin https://relay.example.org --listen :8443
docker compose -f app/remote/deploy/compose.yaml run --rm relay check
docker compose -f app/remote/deploy/compose.yaml up -d
docker compose -f app/remote/deploy/compose.yaml exec relay /usr/local/bin/curio-relay invite issue --max-uses 1 --ttl 7d
```

裸 IP 自定义对外端口时同时设置 `CURIO_RELAY_PORT` 和 origin 的端口。不要把容器内的回环 HTTP 地址作为跨容器回源地址。升级时保留卷和配置，禁止重新 init 或删除卷。备份和回退按[中转站迁移与恢复](../../../docs/系统设计/数据库设计.md#中转站迁移与恢复)执行。

## 上线核对

访问 `/relay/v1/meta` 检查 ready、`password_login: true`、准入模式和配置的 STUN 列表。核对 `/connect` 仅提供登录和客户端注册指引。在安装端注册，确认成功后回到登录页并保留用户名。用用户名和密码在已安装电脑上登录并开启接入。用同账号的另一个客户端或门户连接，核对列表、任务与上传，确认关接入会清理原连接。不同环境的证据见[站点验收记录](../internal/site/README.md#验收记录)。

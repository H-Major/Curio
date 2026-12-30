# 部署 Curio 中转站

**升级已有站点**　先停服并备份配置和整个私有数据目录。新版首次 `serve` 自动升级至 r0003，**清空旧匿名普通账号、登录、凭据、用量和个人套餐**。保留站点身份、管理员、审计、共享套餐、邀请码和已用次数。用户需升级客户端后重新注册，已耗尽的邀请码需另发。仅 `check` 不执行迁移。切勿重新 init。旧二进制无法打开新库，回退须恢复匹配备份。

站点是独立的 `curio-relay`。它内嵌正式门户，用自己的 SQLite 和直连签发密钥。每个数据目录只运行一个写进程。部署时保留 [AGPL 许可](../../../LICENSE.txt)、[第三方声明](../../../THIRD_PARTY_NOTICES.md)及对应材料。站点日常操作见[账号与运维](../internal/site/README.md)。

## 构建与首次启动

从仓库根目录执行。需要 Go 1.26 或更高版本、Node 22、项目指定的 pnpm、Python 3.12。只需站点时不必构建桌面代理。

```sh
pnpm --dir app/frontend install --frozen-lockfile
python app/remote/build_remote.py site
```

生成的 `app/remote/bin/curio-relay` 包含本次构建的前端。以下命令假设该程序已放到 PATH。将站点存储放在仓库外，使用专用非特权账号。配置文件、私钥及数据库由服务账号独占，Unix 文件权限为 0600，数据目录为 0700。Windows 须预先在专用账号下配置等效目录 ACL。

### 方案一　公网域名或 IP

将示例地址换成实际地址。域名先指向服务器，对外提供 TCP 443，由站点使用 ACME 的 TLS-ALPN 验证与续期。[公网配置](public.example.toml)供核对生成结果，首次使用必须执行 init 生成站点身份。默认要求邀请码注册。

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

## 首次登录管理后台

1. `serve` 首次启动时生成 24 小时有效的一次性密钥。前台启动且输入输出均为交互终端时直接显示管理地址、密钥和 UTC 截止时间。妥善保管，避免共享屏幕、录屏和终端记录。托管或重定向启动只显示领取指引。
2. 托管部署等服务启动后，在服务器交互终端任选**对应的一条**命令。普通部署在配置目录运行 `curio-relay admin claim`。使用下方 systemd 示例或 Docker Compose 示例时分别执行对应行。

```sh
sudo -u curio-relay /usr/local/bin/curio-relay admin claim --config /var/lib/curio-relay/site.toml
docker compose -f app/remote/deploy/compose.yaml exec relay /usr/local/bin/curio-relay admin claim
```

3. 在浏览器打开站点的 `/admin`（例如 `https://relay.example.org/admin`），确认地址和证书，粘贴密钥，设置用户名与密码。创建后直接进入概览，点「生成邀请码」并复制给用户。日后用管理员用户名和密码登录。普通用户在安装端或 `/connect` 凭邀请码设置独立用户名和密码，注册成功后再登录。反代需转发 `/admin` 及其子路径并保留 Origin、Host 和自定义管理请求头，不记录请求头与正文。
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

访问 `/relay/v1/meta` 检查 ready、`password_login: true`、准入模式和空 STUN 列表。在 `/connect` 或安装端注册，确认成功后回到登录页并保留用户名。用用户名和密码在已安装电脑上登录并开启接入。用同账号的另一个客户端或门户连接，核对列表、任务与上传，确认关接入会清理原连接。不同环境的证据见[站点验收记录](../internal/site/README.md#验收记录)。

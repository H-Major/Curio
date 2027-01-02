# Curio 远程连接

[一期计划](../../docs/docs-for-agents/远程连接一期实施计划.md) · [验收记录](../../docs/技术验证/远程连接与中转服务验证方案.md) · [部署](deploy/README.md) · [站点运维](internal/site/README.md) · [多机前端](../frontend/REMOTE.md)

## [一键部署与更新独立中转站](deploy/README.md#quick-deploy)

运行 `python3 app/remote/deploy/deploy.py`，加 `--update` 更新现有标准站点。

## 本地构建

以下命令从仓库根目录执行。需要 Go 1.26 以上、Node 22、项目指定的 pnpm 和 uv。安装包自行携带代理，使用安装包无需另装 Go。源码模式下，三个平台的 dev 脚本启动时自动检查 curio-link，停止时跳过。首次缺少代理或构建记录、代理源码、嵌入协议、Go 依赖清单、构建脚本、平台架构或应用版本变化时重新编译，未变则复用。自动检查不构建前端兼容包。

开发联调时，[监护进程](../backend/src/development_supervisor.py)在每次后端重载前执行同样的增量检查。单改 `cmd/curio-link`、`internal/node`、`internal/direct`、`internal/wire`、`protocol` 内的非测试 Go 文件、`protocol/projection.json`、`go.mod`、`go.sum`、构建脚本或应用版本也会触发检查。普通 Python 修改可复用已有代理。新代理先在独立目录编译，旧服务空闲退出后再替换。检查或编译失败时查看开发终端，修正后保存即可重试。中转站单独部署，跨设备连接还需站点和对端支持相应协议。

未安装 Go 且没有代理时可继续使用本地功能。已有代理需要更新却缺 Go 时会提示安装并停止启动。设置 `CURIO_LINK_PATH` 自管代理或 `CURIO_BUILD_REMOTE=0` 可跳过启动和重载时的代理检查。

```sh
pnpm --dir app/frontend install --frozen-lockfile
uv run --project app/backend --frozen python app/remote/build_remote.py all
```

修改远程接口或新增自动注册的接口后，从仓库根目录执行 `uv run --project app/backend --frozen python app/remote/build_remote.py sync-projection`，复核 [清单](protocol/projection.json) 中的方法、路径、参数、请求头和权限范围，与接口改动一同提交。标准开发启动和重载在复用代理前、客户端构建及三端组包在生成代理前，都会比较后端导出结果和清单。若不一致，构建停止并给出同步命令。仅建站不依赖后端环境。

仅准备安装端将 ``all`` 改为 ``client``，仅建站改为 ``site``。也可在平台 dev 脚本执行前设置 ``CURIO_BUILD_REMOTE=1`` 重新生成代理和兼容包。源码模式的开发与生产入口使用相同的 ``app/remote/bin/curio-link[.exe]``。代理由 FastAPI 拉起和回收，不手工运行。``curio-relay[.exe]`` 在独立目录嵌入门户，单独交付。直接 go build 未准备门户时只适合协议测试。

**旧站升级**　r0003、r0004、r0005 迁移到 r0006 保留账号及有效名额。更早版本升级会清空原匿名普通账号及关联用量。先按[部署说明](deploy/README.md)停服备份，同步升级站点与客户端，仅旧匿名用户需重新注册。

## 第一次连接

1. 默认站点 `https://link.curio.net.cn` 默认需邀请码，免码开放时可选填邀请码，填写后使用码绑定的套餐。自建时按[部署示例](deploy/README.md)在站点初始化、启动服务并签发邀请码。只信任自己认可的站点。通过中转的业务内容在站点内存中可见。裸 IP 使用管理员提供的指纹，浏览器仍需独立信任 HTTPS 证书。
2. 电脑打开「设置 → 远程连接」，使用默认站点无需展开「服务器选项」。使用自建站点时展开填写根网址和可选证书指纹。直接填写账号表单，提交时自动启用并识别站点准入方式。首次使用点「注册」，填写用户名、密码、确认密码及所需邀请码。注册后回到登录页，输入密码登录。每次主动登录成功后默认启用远程连接并允许同账号设备连入。仅注册不会开放本机。用户名为 3～32 位英文字母或下划线，至少一个字母，不区分大小写。密码为 8～128 个字符。
3. 另一台电脑登录同一站点同一账号，点侧栏电脑图标选机，选中电脑直接打开或切换标签。「添加连接」直接打开远程连接设置，其下方可复制站点登录网址。已登录且允许中转入站时用手机扫码即可登录并连接本机，每个码 60 秒内限用一次，弹窗打开期间自动刷新。浏览器可打开站点首页进入门户，直接用同一用户名和密码登录，注册请在客户端「设置 → 远程连接」完成，Linux 和 WSL 可使用本机网页。多个网页窗口独立计入实际中转连接数。只关标签不会取消主机已受理的任务。
4. 安装端依次优先采用局域网、站点协调的公网 P2P 和加密中转。打开「设置 → 远程连接 → 连接策略」可切换自动或仅直连。自动模式下直连较慢时中转可先打开工作区，直连接管后释放中转名额。仅直连仍用站点信令，禁用中转会阻止免安装网页接入。可在选机菜单与连接详情查看当前路径和延迟。桌面菜单还按列显示设备名与操作系统。站点管理后台可查看两端在线确认的直连。若无外网，双方必须事先取得仍有效的证明，且网络允许组播和 UDP。离线无法获知站点新撤销，联网核实或证书到期后旧授权停止。
5. 仅停止入站时关闭允许连入。关闭总开关会暂停远程连接、停止代理并关闭入站，加密登录保留。重启保持暂停，重新启用可复用有效登录，需另行开启入站。暂停时仍可退出账号。退出或切站清除旧登录。原单机域名和穿透设置在兼容区独立管理。恢复或换机不复制远程身份。

## 公网直连

站点和两台电脑需同步更新。仅支持 HTTPS 的站点也能协调公网 IPv6 或 IPv4 候选。两台电脑均位于 NAT 后时，通常还需站点[配置 STUN](deploy/README.md#公网直连与-stun)。网络不允许 UDP 时仍需中转。直连不占中转名额，站点登录、撤销同步和路径状态仍产生少量信令。

[数据报与 STUN](internal/direct/) · [站点协调](internal/relay/ice.go) · [选路](internal/node/path.go) · [切换](internal/node/switch.go) · [未确认帧](internal/node/journal.go) · [双端状态](internal/relay/reports.go)

Linux 上先准备站点与代理二进制和后端依赖，再运行 `bash app/remote/tests/path_resume_linux.sh ipv6` 或 `bash app/remote/tests/path_resume_linux.sh nat`。脚本使用独立用户、挂载与网络命名空间，需要系统支持非特权命名空间、veth 与 iproute2，IPv4 场景还需 iptables NAT。脚本不接入真实公网。

## 开发入口

| 模块 | 修改时同步检查 |
| --- | --- |
| [wire](internal/wire)、[protocol](protocol) | Go 与 Python 共享二进制帧样例，三端共享版本正反例。控制信封见 [Schema](protocol/control.schema.json)，关键先后顺序见[时序样例](protocol/sequences.json) |
| [主机投影](../backend/src/remote/projection.py) | 先在 [route_access.py](../backend/src/route_access.py) 明确方法及访问范围，更新 [projection.json](protocol/projection.json)，重建代理、门户和兼容包。仅通过投影的业务请求才能交给主机 |
| [node](internal/node)、[Python 私有入口](../backend/src/remote) | 站点登录与控制连接、LAN、授权代次、IPC、撤销与断线恢复。协议常量、分片和头字段见[接口](../../docs/系统设计/接口设计.md#远程连接与中转服务) |
| [relay](internal/relay)、[quota](internal/quota) | 浏览器、控制和数据通道共享按账号调度。保留位和预备通道不计费，已转发载荷仅在发送成功后累计 |
| [site](internal/site) | 站点登录、准入、授权、用量、TLS、[Web 管理后台](deploy/README.md#首次登录管理后台)、CLI 和数据恢复。站点私有目录放在仓库外 |

按改动选择验证。Go 在此目录执行 ``go test ./internal/wire``、``go test ./internal/quota`` 或对应站点用例。构建后从仓库根目录运行 ``uv run --project app/backend --frozen python app/remote/tests/relay_queue.py`` 可单独复核真实站点六节点候位和计量。其他联调入口见 [后端](../backend/README.md) 和 [前端](../frontend/REMOTE.md)。[兼容样例](protocol/compat_fixture.py)生成独立测试代理和清单，仅供隔离的第二套页面和主机适配器联调，不能替换正式产物。

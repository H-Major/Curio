# 我的代码学习笔记

直接打开 [首页](public/index.html) 阅读。文章编辑其中的 details。按 [本地约定](AGENTS.md) 独立维护，文档和记录仅在此目录，其他地方不提及。见 [开发记录](开发记录.md)。

## 单命令部署

在本机项目根目录的 Linux 或 WSL 终端运行。需要 Node 22、项目指定的 pnpm、Go 1.26+、uv 或 Python 3.12+、OpenSSH、curl 和 tar。首次连接按提示核对服务器 SSH 指纹。若使用私钥或非默认 SSH 端口，可先在 ~/.ssh/config 配置别名。

```bash
bash app/notes/deploy.sh
```

按提示输入 SSH 地址（用户名@公网地址或别名）和完整的苏ICP备网站号（含末尾序号）。在本机终端处理 SSH、sudo 和首次证书申请提示。无需提供云账号或 API 密钥。仅打包可运行 bash app/notes/deploy.sh --pack amd64，产物 out/bundle.tar.gz 不进 Git。arm64 同理。

### 阿里云准备

使用独立的 Ubuntu 22.04/24.04 或 Debian 12/13，x86_64 或 arm64，有 systemd、iproute2、SSH 和 root 或 sudo 权限。首次安装会检查端口和已有配置，已有 Nginx、其他网站或独立部署的中转站需先人工合并配置。不要删除已有配置来通过检查。

在权威 DNS 为 curio.net.cn 添加下列四条 A 记录，都指向这台机器公网 IPv4。检查同名旧记录和指向别处的 AAAA，保持直连。ECS 安全组或轻量防火墙及系统防火墙允许公网 TCP 80、443，SSH 只允许管理来源。保持 80 可用供自动续期。无需对外开放 9080。服务器需能访问系统软件源和证书服务。

| 主机记录 | HTTPS 行为 |
| --- | --- |
| @ | 静态笔记 |
| www | 301 到根域，保留路径和查询 |
| chat | 中转程序提供介绍页和自动更新的下载版本，保留本地静态回退，中央「远程连接」直达 https://link.curio.net.cn/connect |
| link | 根路径跳到 /connect，管理入口 /admin，其他路径按中转协议转发 |

### 安装与使用

[部署脚本](deploy.sh) 按服务器架构[构建](build.py)独立门户及中转程序。构建副本需带上前端 TypeScript 配置，以解析演示组件的类型别名。介绍页只改 [共享内容](../frontend/src/components/intro/shared/IntroContent.vue) 的临时副本，跨域连接复用 [官网分域规则](../frontend/src/lib/projectLinks.ts)，去掉作者资料，和笔记页都挂上输入的网站号。升级共享介绍页时核对适配位置。只传运行包和许可材料。

[安装脚本](install.sh) 用 Nginx 和 Certbot webroot 申请四域名证书，启用 certbot.timer 和续期重载。HTTP 验证路径见 [http.conf](http.conf)，HTTPS 由 [prepare.py](prepare.py) 合并 [站点配置](nginx.conf) 和 [中转模板](../remote/deploy/nginx.example.conf)。中转仅监听 127.0.0.1:9080，使用邀请码，systemd 自启。脚本末尾从本机检查公网入口。

首次上线后在私人交互终端运行脚本输出的 admin claim 命令。按[首次建号说明](../remote/deploy/README.md#首次登录管理后台)在 https://link.curio.net.cn/admin 设置管理员，生成自用单次邀请码。不要分享密钥。两端在远程连接设置中展开「服务器选项」可确认 https://link.curio.net.cn 。首次用邀请码注册用户名和密码，两端登录同一中转账号，目标电脑允许连入。另一个网络用 /connect 选机验证双向操作。

再次执行会重启中转并短暂断开连接。**从旧匿名账号版本升级到 r0003 将清空旧普通用户、用量和会话**。站点身份、管理员和邀请码已用次数保留。旧用户需重新注册，已用完的邀请码需另发。停服后才执行独占检查。替换不同二进制前，在 /var/backups 的私有备份目录中用 curio-relay 保存旧程序，用 state 保存数据目录。备份含私密数据。证书申请失败先核对四条 DNS 和外网 80 可达性，修复后重跑。服务异常检查 sudo nginx -t 和 sudo systemctl status curio-relay，升级恢复须停服并成对恢复旧程序和数据。

更新本实例时用本目录的构建适配保留备案号和跨域连接按钮。chat 只代理介绍页及其资源，根域笔记和 link 登录路径各自独立。旧静态资源用于已打开页面。

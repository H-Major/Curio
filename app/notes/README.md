# 我的代码学习笔记

打开 [首页](public/index.html) 即可阅读。文章直接编辑其中的 details。无脚本、统计、外部字体或数据库。按 [本地约定](AGENTS.md) 独立维护，文档和记录只留在此目录，其他地方不提及。见 [开发记录](开发记录.md)。

## 同机部署

从本目录执行，假定新 Linux 主机已有 Nginx、systemd 和 Python 3。根域、www 和 relay 指向这台主机。站点仅需公网 TCP 80、443。将覆盖三个名称的证书链和私钥放入 /etc/curio-relay/fullchain.pem 和 /etc/curio-relay/privkey.pem，私钥仅 root 可读。续期后重载 Nginx。

### 中转程序

按[构建说明](../remote/deploy/README.md#构建与首次启动)在匹配服务器架构的 Linux 环境构建，连同许可材料部署。确认帮助中包含 admin 命令。已有站点先备份并按原文档升级，跳过建用户和 init，保留原配置、数据和身份。

```sh
pnpm --dir ../frontend install --frozen-lockfile
python3 ../remote/build_remote.py site
../remote/bin/curio-relay --help
sudo install -m 755 ../remote/bin/curio-relay /usr/local/bin/
sudo useradd --system --user-group --home-dir /var/lib/curio-relay --shell /usr/sbin/nologin curio-relay
sudo install -d -m 700 -o curio-relay -g curio-relay /var/lib/curio-relay
sudo -u curio-relay /usr/local/bin/curio-relay init \
  --config /var/lib/curio-relay/site.toml --data-dir /var/lib/curio-relay/data \
  --origin https://relay.curio.net.cn --auth-mode invite_code \
  --tls-mode proxy --listen 127.0.0.1:9080 --trusted-proxy 127.0.0.1
sudo -u curio-relay /usr/local/bin/curio-relay check --config /var/lib/curio-relay/site.toml
sudo install -m 644 ../remote/deploy/curio-relay.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now curio-relay
```

### 静态页和入口

生成器从[中转模板](../remote/deploy/nginx.example.conf)合并 HTTPS/WSS 配置。只安装下列三个公开文件。不要把仓库、配置或私有数据放进站点根目录。确认 Nginx 在 http 块中加载 conf.d/*.conf，且没有重复域名配置。

```bash
read -r -p '网站备案号（含序号） ' filing
python3 prepare.py "$filing" &&
sudo install -d -m 755 /srv/curio-notes &&
sudo install -m 644 out/public/index.html out/public/notes.css out/public/desk.svg /srv/curio-notes/ &&
sudo install -m 644 out/curio.conf /etc/nginx/conf.d/curio.conf &&
sudo nginx -t && sudo systemctl reload nginx
```

打开 https://curio.net.cn 核对页脚。首次启动后在服务器交互终端按[管理后台说明](../remote/deploy/README.md#首次登录管理后台)领取一次性密钥，在 https://relay.curio.net.cn/admin 建管理员，生成自用单次邀请码。中转站能读取转发内容，妥善保管服务器和账号。两端在 Curio 设置的远程连接中填 https://relay.curio.net.cn ，登录同一账号，目标电脑允许连入。在另一网络通过 /connect 选机验证双向操作。

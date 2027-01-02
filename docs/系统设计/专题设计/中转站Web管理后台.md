# 中转站 Web 管理后台

[AC-55 与 RA-01～13](../../产品设计/中转站Web管理后台PRD.md) · [站点](中转服务器.md) · [实现](../../../app/remote/internal/site/README.md)

## 边界与交付

单进程、单 SQLite 写者。站点 Handler 通过原有 Host、TLS、Origin 检查后优先处理精确的管理路径，不把请求交给工作区、兼容包或本机控制通道。Go embed 单独交付 HTML、样式和 ES 模块，共用站点品牌图标。页面不加载远程脚本，无第三方资源，禁止嵌入，使用同源窗口策略。普通门户可加载目标机兼容代码，路径和 Cookie 无法隔离同源脚本。管理页仅在内存持有随机会话令牌，用专有请求头提交，刷新、关闭或服务重启需重新登录。普通 Cookie 和 bearer 均不能管理站点。

## 启动与数据

1. init 创建 r0001，check 只读核对。serve 取得实例锁、通过完整性和身份检查、绑定监听后，事务将 r0001 升至 r0002，插入唯一管理员状态行和迁移记录。随后对 r0002 站点执行 [r0003 普通账号迁移](../../../app/remote/internal/site/password_schema.sql)，单事务清空匿名普通账号、相关登录与用量、个人套餐，保留站点、管理员、审计、共享套餐与邀请码及已用次数。r0004 仅给站点增加本轮名额字段。r0005 新增本轮套餐并保留剩余名额。r0006 标记旧版免码注册记录，见[重试兼容](中转站注册与邀请重构.md#重试兼容)。[r0007](../../../app/remote/internal/site/quota_schema.sql) 新增套餐日常带宽、日额度和每日用量表，保留账号、套餐和历史月用量。版本、状态或表缺失不自动补建。升级前停服备份整个私有目录，降级恢复原备份，禁止改版本号。
2. 待注册状态保存 32 字节随机密钥的用途隔离摘要、截止时间和领取标志。明文仅在受限目录待领取文件中暂存。交互启动直接交付，托管启动仅显示指引。本机 admin claim 领取，admin reissue 轮换并直接交付。成功领取先持久化标志再输出。过期、领取、补发、建号清理文件。丢失时可本机补发。已建号不再生成，保留旧站身份与现有管理员状态。
3. 管理员注册以条件更新同时消耗密钥和保存用户名、bcrypt 密码摘要。密码至少 12 个字符，最多 72 字节。登录与注册单独限频。管理会话仅服务端内存保存令牌摘要和两个时间点，空闲 30 分钟或满 12 小时失效，轮询不续期。改密或本机 admin reset 清空所有管理会话。CLI 交互无回显输入，不接收明文参数。
4. 独立审计表按时间、来源、动作、对象、结果及非敏感数值摘要记录。只接受枚举操作，拒绝把请求、备注、用户输入的账号名、令牌、网络地址或业务内容写入日志。管理操作先登记意图再写结果，中断的记录保留待核对状态。

## 管理协议

默认配额与注册设置独立提交，见[注册与邀请重构](中转站注册与邀请重构.md#实施边界)。

全部使用同源 JSON POST，禁止查询串，响应 no-store。/admin/api/state 匿名只返回是否待建号。register、login 成功返回短期令牌。以下操作需 X-Curio-Admin，拒绝以普通站点认证替代。

| /admin/api/ 后缀 | 数据及约束 |
| --- | --- |
| logout、password、touch | 注销当前令牌、验证原密码并改密、显式交互续期 |
| snapshot | 返回当前版本、时间、月用量、进程累计字节、在线快照及指定栏目的管理数据。前端按两次采样差显示速率，首次无样本。只读轮询不写审计 |
| apply | 版本和白名单动作，字段按现有 command 模型。签发仅本次返回原码。版本冲突 409，失效 401，限频 429 携带等待时间，拒绝未知字段和 CLI 专用操作 |

Web 和 CLI 共用站点操作及管理互斥锁，普通用户注册与管理变更串行核对影响范围。管理修订随普通用户注册、配置重载和写操作推进。编辑固定打开时的修订，冲突后重新查看。在线节点和连接在 Hub 锁内仅复制临时标识、类型、账号、状态和时间，释放锁后读取用量。[双端在线报告](../../../app/remote/internal/relay/reports.go)在内存中按账号、对端登录、方向、主机授权和路径代次匹配。概览、用户列表与详情、在线列表区分局域网、公网 P2P、加密中转、候位。在线列表可筛选用户名和类型，来源与目标仅使用在线期间的管理编号。直连报告过期、缺少一端或同 link 已有活动中转时不另计直连。直连不参与配额，不提供断开操作。断开中转按服务端生成的单次连接标识复核，禁止按可重用的客户端 ID 操作。统计用量与结算共享锁顺序，不在数据库事务中调用 Hub。

配置分别接收注册方式、不限人数套餐和默认配额变更。比较磁盘配置与运行快照，拒绝覆盖未 reload 的修改。验证完整配置，私有临时文件同步后改名替换，运行态更新失败还原原文件。进程中断后以磁盘配置重新加载并同步默认档。

## 页面与验证

沿用 Curio 设置页布局、品牌、深浅主题与强调色。七个栏目共用列表筛选、分页、详情对话框和写入反馈。移动端折叠导航，键盘可操作。切栏、后台轮询和写操作隔离过期读取，保留筛选与阅读位置。离开页面清除凭据，重新登录不重放提交。按 PRD 验收矩阵分别核对站点、真实 HTTPS 和浏览器，部署环境分开记录。

## 接口字段与一致性

- `state` 返回 `register`。注册提交 `Name / Password / Key`，登录提交 `Name / Password`，改密提交 `Password / NewPassword`。提交使用 `application/json`，上限 16 KiB，前端禁用 Cookie。令牌随成功的注册或登录响应返回，每次生成独立值，最多同时保留 64 个管理会话，超出淘汰最久未活动者。
- `snapshot` 使用 `Section` 选择 overview、users、invites、plans、live、settings、audit。用户和邀请码按 `Q / Status` 筛选，用户列表及详情显示用户名，支持按用户名忽略大小写查询，返回结果不含密码校验值。可按 `Invite` 精确筛关联账号。审计按 `Source / Action / Target / Result / From / Until` 筛选，时间为 UTC 秒，左闭右开。三类查询从第 0 页开始，每次至多取 21 行，第 21 行只用于判断下一页。共享套餐和在线端在前端分页。批次影响数在站点对完整批次计算。
- `apply` 使用 `Revision` 和 `Command`。命令的 `Op` 允许 registration open/update/close、token enable/disable、default plan、invite issue/revoke、account plan/assign/restore/ban/unban、plan set、disconnect。账号和连接用 ID 寻址，批次作废只传 Batch。Slots 为并发数，Daily、Monthly 为日、月字节数，NormalRate、Rate 为日常及超额字节每秒，TTL 沿用 Go duration 纳秒数。Plan 表示共享套餐 ID。详细字段见 [command](../../../app/remote/internal/site/admin.go) 和[白名单](../../../app/remote/internal/site/admin_operations.go)。
- overview、invites、plans 返回 registrationTotal、registrationLeft、registrationPlan。invites 附带 hasToken。registration open 必须选 Plan，限额传正整数 Count，不限人数传 Unlimited=true。update 只改后续套餐。close 接受本轮开启以来的修订，防止持续注册阻塞关闭，不能跨轮关闭。token enable 仅在关闭免码且令牌文件有效时可用。token disable 恢复仅邀请码。default plan 只提交 Slots、NormalRate、Daily、Monthly、Rate。套餐快照返回 slots、normalRate、daily、monthly、rate，账号另含 today、used，分别为当日、当月已用字节。
- Web 的 `invite issue` 省略 `CustomCode` 时随机生成，指定时要求 `Count=1`，按[发码规则](../../产品设计/中转站Web管理后台PRD.md)校验。摘要唯一约束冲突返回 422 `INVITE_TAKEN`，允许直接改码再提交。审计不写原码。
- 一次批量发码或作废共用一个事务。失败不提交部分结果。发码审计以首个邀请码 ID 和数量标识本次签发，原码无法再次下载。配置使用规范化 TOML 写回，保留配置值，不保留注释。外部文件编辑需与 Web 保存错开，先完成本机 reload。
- 管理后台在界面换算单位，1 GB = 10 亿字节，1 Mbps = 125000 字节/秒。编辑时保留完整精度，保存时校验可精确换算为整数（日常带宽与日额度允许 0，其余须为正），接口和存储继续使用字节及字节/秒。
- 页面刷新间隔为 6 秒，仅当前可见栏目更新，两次采样之间的转发量包含双向载荷。首个样本无速率。管理修订按站点统一维护，其他管理写入和新普通用户注册也会让打开的编辑过期。客户端不得自动重放写操作。

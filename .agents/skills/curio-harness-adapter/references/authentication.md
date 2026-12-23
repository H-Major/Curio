# 认证与账号

## 选对登录事务

沿[个人路由](../../../../app/backend/src/personal_connections/routes.py) → [登录事务](../../../../app/backend/src/personal_connections/login.py) → [隔离驱动](../../../../app/backend/src/isolation/driver.py)追踪登录。先判断用户在哪台设备发起、提供方如何确认、连接按什么身份计费。现有 `routes` 只适用于匹配的协议。

| 模式 | 可复用入口 | 边界 |
| --- | --- | --- |
| `device` | [Codex 设备授权](../../../../app/backend/src/isolation/codex/authorization.py)及[本机浏览器](../../../../app/backend/src/isolation/codex/browser.py) | 区分用户设备与服务电脑。回环受限时提供适用的设备码入口，不能对公网开放回调端口 |
| `provider` | [OpenCode](../../../../app/backend/src/isolation/opencode/device.py) | Console 要能确认账号和组织。匿名、工作区、供应商与自定义服务各自检查身份和目标 |
| `key` | [授权码共用层](../../../../app/backend/src/isolation/authorization_code.py)和 [Google 策略](../../../../app/backend/src/isolation/antigravity/google.py) | 在声明中固定授权主机、路径和 HTTPS 回调。`check_request` 限客户端、字段与范围，`check_extra` 约束额外响应。一次事务内用 `complete` 校验完整链接和 state，在令牌出口用 `consume` 核对授权码、客户端、回调和 S256 PKCE |
| `oauth_key` | [dsh 账号](../../../../app/backend/src/isolation/dsh/account.py) | 本机回环授权后由用户确认身份。v1 无刷新接口，不能由登录事务的到期时间推测令牌期限 |

## 接入后逐项核查

- **写入**　用[类型化请求与身份复核](../../../../app/backend/src/personal_connections/profiles.py)创建 `Profile`，凭据单独传给[本人凭据库](../../../../app/backend/src/personal_credentials/README.md)。`login_id`、发起设备、账号与程序不能串用。取消、撤权、过期或身份改变后丢弃迟到结果。禁止把授权链接、令牌和未脱敏响应放入日志、测试样本或任务记录。
- **轮转**　走[同身份轮转](../../../../app/backend/src/personal_connections/rotation.py)，仅有变更时返回新凭据。区分已撤销与临时故障，未能确认时暂停该次外发。检查并发复检与问答不能重复兑换。留意宿主目前对 `oauth_key` 的跳过逻辑，新协议需要刷新时不能照搬。
- **本机来源**　区分一次[导入副本](../../../../app/backend/src/personal_connections/local_sources.py)和经管理员明确授权的[原生来源](../../../../app/backend/src/personal_connections/native_sources.py)。`local_sources` 不自动接通原生扫描。核对[授权范围](../../../../docs/系统设计/专题设计/管理员本机原生复用.md)、文件归属、只读快照、换号和退出。禁止把宿主登录隐式交给其他用户或把私有续签写回宿主。
- **计费**　订阅、Key 和第三方端点独立选择。`features.subscription` 启用[额度读取](../../../../app/backend/src/workspaces/usage_watch.py)的 `report`，登录能力另由 `methods`、驱动与连接状态决定。无可靠数据时保留未知。额度查询不能自动登录、发送测试问题、启用额外点数或换 Key。

## 体验账号借用指定模型

[AC-39](../../../../docs/系统设计/专题设计/体验模式.md#任务和凭据) 仅为体验任务开放按来源勾选的模型。通过 [DemoAccess.execution](../../../../app/backend/src/workspaces/demo.py) 先验证体验身份、冻结目标、授权版本和连接。只有取密和同身份续签使用凭据所有者，沿用该来源的互斥键。交给驱动时恢复体验 owner，进程、文件代理和任务仍归体验工作区。不得给体验者管理员身份，禁止向体验库写入来源连接、密钥或会话信息。

遇到「体验可以选模型但发不出问题」，分别核对[目录绑定](models.md#体验模型与来源)、[Provider.generate](../../../../app/backend/src/workspaces/provider.py) 重建的运行选择值和 [check_turn](../../../../app/backend/src/isolation/decisions.py)。[四款插件用例](../../../../app/backend/tests/test_demo.py)用真实凭据库、受控驱动检查取密、归属和在线撤权，真实订阅及并发续签仍需单独验收。

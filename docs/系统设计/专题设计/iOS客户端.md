# Curio iOS 客户端架构方案

2026-12-30 · AC-51 二期 · **设计稿，尚未实施** · [开发计划](../../docs-for-agents/开发计划.md#远程连接与中转服务) · [实施顺序](#实施顺序) · [验收矩阵](#验收矩阵)

**采用 SwiftUI + WKWebView + Go。** iPhone 和 iPad 运行随包交付的 Curio 工作区。用户登录中转站、选中自己的电脑，就能继续原来的对话、开分支、上传文件和处理审批。锁屏期间，电脑继续执行已受理的任务。回到 App 后，先恢复当前会话，再同步其他电脑的活动。

[AC-51 的产品边界](../../产品设计/远程连接与中转服务PRD.md#21-三类使用形态对照)和[远程连接二期](远程连接与中转服务.md#第二阶段)已确定只做出站客户端、内置前端、复用 Go 与三级选路。下文的模块名、进程内接口和里程碑是实施建议。当前 [app/ios](../../../app/ios/) 仅预留目录。

## 架构取舍

| 路线 | 对 Curio 的影响 |
| --- | --- |
| **SwiftUI + 内置 Vue + Go** | 复用对话树、选区锚点、长回答滚动、Markdown、终端、多机隔离及写入恢复。原生层直接管理系统生命周期和设备能力。主要新增成本是消息桥、传输适配和 WebKit 实机验证 |
| 全 SwiftUI 工作区 | 适合整体重做交互。现阶段会同时维护两套分支定位、富文本、流式订阅和异常恢复。若键盘或长列表实测存在瓶颈，先替换具体交互组件 |
| [Capacitor](https://capacitorjs.com/docs/ios) + Vue | 可复用前端和部分系统插件，仍需定制 Go 连接、授权、流控和挂起恢复。若 Android 同期立项，再按两端可共用的插件评估 |
| 直接打开中转网页 | 继续作为免安装入口。依赖站点交付页面，走门户身份和中转通道，无法满足安装端内置资源与离线局域网直连目标 |

### 数据经过哪里

```mermaid
flowchart TB
  subgraph Phone["iPhone / iPad"]
    UI["SwiftUI · 站点、登录、系统交互"] --> Session["Swift · 会话与生命周期"]
    Web["WKWebView · 内置 Vue 工作区"] <-->|"限定操作与事件"| Bridge["Swift · 消息桥"]
    Bridge <--> Session
    Session <--> Keys["Keychain · 本机凭据"]
    Session <-->|"进程内调用"| Core["Go · 仅出站客户端"]
  end
  subgraph Site["中转站"]
    Signal["账号与信令"]
    Relay["业务转发"]
  end
  Core <-->|"HTTPS / WSS"| Signal
  Signal <-->|"WSS"| Host["目标电脑 · Go 主机代理"]
  Core <-->|"L3 · WSS"| Relay
  Relay <-->|"WSS"| Host
  Core <-->|"L1 局域网 / L2 公网直连 · QUIC"| Host
  Host <--> API["目标电脑 · FastAPI、工作区、任务与文件"]
```

图示为目标架构。**先用 L3 验证单机对话，再接 L1，最后接共享的 L2 和热切换。** L3 的两段链路分别加密，受信任的中转站可以读到转发内容，按[现行约定](../../产品设计/远程连接与中转服务PRD.md#41-中转站与登录凭据)仅在内存处理。手机不开 HTTP 监听、不启动 Python 或代理子进程，不持有主机业务库，不在本机执行终端命令或安装 Harness。

### 模块与状态归属

| 建议落点 | 唯一职责 | 可复用入口和必要改动 |
| --- | --- | --- |
| `app/ios/CurioApp/` | SwiftUI 管站点、凭据输入、登录及系统弹层。一个场景持有一个稳定的 WKWebView，切机、转屏和 SwiftUI 重绘不重建 | 首次先选机，选机和工作区内切换由同一个 [MachineShell](../../../app/frontend/src/remote/MachineShell.vue) 负责。原生登录沿用[中转账号契约](../接口设计.md#中转账号接口)，与[已有表单](../../../app/frontend/src/remote/RelayAccountForm.vue)共用准入与校验样例 |
| `app/ios/Session/` 与 `WebBridge/` | Swift 会话对象串行管理身份代次、凭据提交、页面绑定、请求取消及系统事件。主线程仅更新 UI 和调用 WebKit | 用 actor 管会话，Go 回调切到有序队列。跨 await 回来重验代次。原生层不再维护一份对话树、当前分支或机器标签顺序 |
| `app/frontend/src/remote/` 与 `src/api/` | Vue 持有选机意图、激活项、草稿、阅读位置、业务订阅和受理回查 | 复用 [useMachines](../../../app/frontend/src/remote/connection.ts)、[mount](../../../app/frontend/src/remote/mount.ts) 和 [Workspace](../../../app/frontend/src/Workspace.vue)。同一运行时，每台电脑独立 Pinia、内存路由、弹层和传输对象 |
| `app/remote/mobile/` | Go 移动绑定，向 Swift 提供小型异步接口 | 从 [node](../../../app/remote/internal/node/) 提取出站会话，复用 [wire](../../../app/remote/internal/wire/) 和[业务投影](../../../app/remote/protocol/projection.json)。桌面继续使用原私有管道 |
| 目标电脑 | 用户、权限、库、业务状态和执行结果的权威来源 | 沿用[主机授权与分派](../../../app/backend/src/remote/host.py)，手机不获得本机管理员入口。站点账号只用于发现和连接 |

## 从现有代码接入

### 内置工作区

1. 在 [remoteBuild.mjs](../../../app/frontend/remoteBuild.mjs) 增加独立 `ios` 目标。与现有入口共用 Vue 源码、版本、图标和样式，输出相对路径、指纹资源和清单。入口只装配远端工作区及系统适配，不进入本机认证、介绍页或门户的跨版脚本加载流程。开发真机同样加载打包产物。
2. 建议由 [WKURLSchemeHandler](https://developer.apple.com/documentation/webkit/wkurlschemehandler) 提供只读的 `curio-app://bundle/`。仅允许固定入口和清单内资源，核对规范路径、MIME 和取消状态。禁止目录遍历、任意文件、外部跳转、远程脚本及把用户附件当成可执行资源。样机先验证动态 import、字体、懒加载 CSS、图表、代码高亮和终端，特别检查自定义来源下的模块加载与 Web API 可用性。
3. 使用[非持久化 Web 数据存储](https://developer.apple.com/documentation/webkit/wkwebsitedatastore/nonpersistent%28%29)。入口在本地立即绘制，原生恢复身份和静态资源准备并行。只在身份确认后恢复对应机器列表。已有页面静默复核，保留控件、阅读位置和输入。没有有效身份才进入登录页。

若目标系统无法按自定义来源加载某类模块，先调整 iOS 构建的分包与资源引用，再用同一份样例复核。不得通过放宽来源校验或改载在线脚本解决。用户主动点击允许的外链时交给系统浏览器，外部页面不注册原生桥。

### 前端传输适配

[PortalBridgeV1](../../../app/frontend/src/remote/bridge.ts) 可参考其固定目标和事件语义。它服务于门户兼容包，内部仍直接用同源 fetch 和 WebSocket。[内置工作区](../../../app/frontend/REMOTE.md)还通过端点对象发请求，单独替换桥无法覆盖以下路径。

先拆开 `MachineShell` 里由 `portal` 同时决定的三个行为。按入口注入下表策略，屏宽只负责布局。

| 入口 | 本机工作区 | 机器控制 | 业务大版本不符 |
| --- | --- | --- | --- |
| 安装端电脑 | 有 | 本机同源网关 | 交接系统浏览器 |
| 中转网页 | 无 | 站点同源网关 | 单机加载主机兼容包 |
| iOS | 无 | 原生消息桥 | 交接系统浏览器 |

| 调用面 | 改造点 |
| --- | --- |
| 选机与控制 | 在 [Gateway](../../../app/frontend/src/remote/protocol.ts) 提取快照、事件、开关连接、工作区摘要与管理方法。把 [connection.ts](../../../app/frontend/src/remote/connection.ts) 中的页面卸载、偏好存取、版本回退也交给入口适配。iOS 既无本机标签，也不加载主机页面包 |
| 身份与业务读取 | 在 [scope.ts](../../../app/frontend/src/remote/scope.ts) 区分同源端点和移动端点。在 [auth.ts](../../../app/frontend/src/api/auth.ts) 分离可展示的用户与权限、浏览器会话证明。原生授权来自受控会话，禁止填假 Cookie、CSRF 或拼接虚构的 HTTPS 地址 |
| HTTP 与二进制 | [transport.ts](../../../app/frontend/src/api/transport.ts) 按每机 Pinia 注入底层请求实现。[http.ts](../../../app/frontend/src/api/http.ts) 的 Axios、fetch、XHR、下载及独立的设置请求共用该实现。保留上层类型、错误、修订、进度、取消和幂等逻辑。浏览器同源检查保持原样 |
| 实时事件 | 在 [ws.ts](../../../app/frontend/src/api/ws.ts) 拆分浏览器握手与业务事件处理。Go 负责底层路径和连接恢复，Swift 只传递生命周期事件，Vue 在连接就绪后恢复业务订阅、增量和活动摘要 |

### Go 客户端提取

当前 [curio-link 的入口](../../../app/remote/internal/node/ipc.go)依赖私有管道。[Python 监督进程](../../../app/backend/src/remote/supervisor.py)负责持久化、连接登记与撤销，[本机网关](../../../app/backend/src/remote/routes.py)负责业务流。将这三个依赖按职责拆开。

- **身份存储**由 Swift 实现。Go 只通过受限回调申请提交登录、续期、证书、撤销快照及退出，收到确认才采用新修订。iOS 永远关闭入站，禁止发布主机、监听服务或注册入站授权，包括登录和恢复之后。
- **连接登记**由 Go 出站核心管理。用当前身份、view、所选机器、对端登录、主机与路径代次校验每条 link。先登记后开放工作区。账号撤销、关闭和换代优先于正在完成的连接。桌面适配器保留原有进程与授权检查。
- **业务流**复用 [Mux](../../../app/remote/internal/wire/mux.go) 与[已有 Go 网关的流读写](../../../app/remote/internal/relay/http.go)。现有 [node 分派](../../../app/remote/internal/node/relay.go)只把出站的首条工作区流送入 Mux，其余交给父进程。移动模式需把该 link 的后续 HTTP、WS、文件流和流控事件交给进程内消费者，确保每条流仅有一个接收者。禁止引入站点数据库和管理后台依赖。

## 消息桥与授权

### 两层接口

Swift 与 Go 使用进程内绑定。建议提供 `start / open / send / cancel / close / onEvent` 六类操作，按句柄关联客户端、view、link 与流。控制数据用版本化结构，二进制分块用字节缓冲。每个异步操作只结束一次，取消和关闭允许重复调用，回调不得在持锁期间等待主线程。

Vue 与 Swift 使用 [WKScriptMessageHandlerWithReply](https://developer.apple.com/documentation/webkit/wkscriptmessagehandlerwithreply) 处理短请求，长流返回句柄后按序交付事件。用[固定函数和独立参数](https://developer.apple.com/documentation/webkit/wkwebview/callasyncjavascript%28_%3Aarguments%3Ain%3Acontentworld%3A%29)回传数据，不将正文拼入脚本。两层接口独立演进，网页拿不到 Go 的控制管道或身份材料。

| 页面操作组（建议 v1） | 输入与返回 | 约束 |
| --- | --- | --- |
| `view.attach`、`machines.watch` | 内置构建标识和桥版本，返回本页作用域、可展示账号与机器快照，后续推送增量 | 原生为受信页面创建 view。事件 revision 有缺口就重取快照，不用旧列表覆盖新身份 |
| `preferences.read / update`、`account.show` | 读写本客户端的外观与机器列表偏好，或打开原生账号面板 | 原生按账号选分区，仅接收约定字段。账号面板管理本站登录和用量，目标电脑的设置继续走目标业务接口 |
| `link.open / workspace / close` | 选机传 machine_id。返回连接状态，ready 后取得目标句柄、用户、库、权限与活动摘要 | 同一 view 重复选机复用连接。句柄由原生绑定，换库或重建后旧句柄失效 |
| `http.request / cancel` | 方法、相对业务路径、查询项、限定头和正文或文件句柄。返回状态码、允许的响应头和数据 | 保留 204、冲突、限流、ETag、草稿修订及错误体。取消仅结束该流，停止回答须发显式业务命令 |
| `socket.open / send / close` | 每台电脑一条工作区事件流。交付真实 `auth.ok`、业务事件和关闭码 | [主机实时入口](../../../app/backend/src/workspaces/realtime.py)从远端授权取得身份。原生核实库后开流，禁止向主机重复发送浏览器认证帧 |
| `file.pick / export`、`audio.start / stop` | 用户主动操作后返回与原意图绑定的临时句柄、元数据、进度或取消结果 | 不接收任意本机路径。打开选择器后切机，结果只回原工作区。原目标失效立即释放 |
| `host.action`、`link.openBrowser` | 目标管理动作或单机版本回退，返回处理状态 | 按目标权限、修订和确认校验。只允许原生生成并打开指定站点的交接链接，页面拿不到一次码 |

**一次业务调用。** 以下为拟议桥消息，示例 ID 作了缩写。实际使用独立的请求 ID、版本和不透明句柄。

```json
{"v":1,"id":"r1","op":"http.request","target":"t1","args":{"method":"GET","path":"/projects","query":[]}}
```

1. 校验发送者是当前 WKWebView 的[主文档及受信来源](https://developer.apple.com/documentation/webkit/wkframeinfo)，同时核对已提交的文档地址与页面代次。仅接受已注册操作和规定字段。重导航、销毁或登出立即解绑。来源不可判定时拒绝调用。
2. 按 `t1` 查原生绑定的身份代次、view、machine、link、目标用户和库，校验连接及主机代次。禁止网页指定站点、代填身份头或把任意 URL 交给 Go。Go 在固定业务前缀下组装 `/api/v1/projects`，注入库头并按[投影规则](../../../app/remote/internal/wire/projection.go)核对，主机独立授权。
3. 成功返回 `{v,id,ok:true,result}`，HTTP 响应在 result 中保留原状态和允许的头。桥或传输失败返回 `{v,id,ok:false,error:{code}}`，与主机业务拒绝区分。接收时再查绑定，旧回调不能污染新工作区。请求 ID 仅用于配对，**不能代替业务幂等键**。
4. 事件携带目标、流与顺序号，按流有序消费。绑定有效时，切机只改变可见性。缺帧或消费者中断则停止该流并从业务游标补差。每流限制在途字节与未消费事件，队列满即停止上游读取，按[远程逻辑流](../接口设计.md#远程逻辑流)推进信用。不得丢弃单个增量后继续拼接，也不逐字跨桥调用。

### 登录与设备数据

- **首次使用**预填站点，可改为自建站。仅预填不外联。主动测试、进入注册或提交时按[账号流程](远程连接与中转服务.md#生命周期)核实 HTTPS 来源、准入要求和配置修订。注册成功返回登录，换站清空敏感输入。Go 使用安装端 `client=node` 登录，手机始终 `allow_inbound=false`。用户无需配对或输入主机密码。
- **凭据**由原生管理。按 `(origin,site_id,relay_account_id)` 分区，用 [Keychain](https://developer.apple.com/documentation/security/restricting-keychain-item-accessibility) 保存登录令牌与直连密钥，建议 `kSecAttrAccessibleWhenUnlockedThisDeviceOnly`，关闭同步。设备锁定时若凭据暂不可读，等待解锁，不能误判退出。证书、撤销修订和私密引用遵循[原子提交与恢复](../数据库设计.md#安装端与浏览器)。密码、邀请码、站点令牌不留存，密钥、一次码、正文均不进入日志。
- **恢复数据**仅保存账号分区的机器顺序、活动机、别名及外观等偏好。业务正文、终端和未提交输入保留在内存，已保存草稿由主机恢复。原生会话可在内存暂存[未决命令分区](../数据库设计.md#安装端与浏览器)及 `{operation,key}`，供 Web 内容进程单独重建时回查。App 进程被终止后只依赖主机可确认的状态，不能承诺找回未保存的输入或未送达的命令。
- **暂停、退出和撤权**分别处理。暂停断开连接并保留有效登录。退出或换站先使本地身份失效、关闭流并清理该账号现场和凭据，再尽力撤销原登录。仅一台被撤权或换库时，只撤销相应工作区绑定。离线时不能获知新撤销，直连须遵守已知撤销和证书有效期，恢复联网后按[撤销同步](远程连接与中转服务.md#恢复联网后的复核)处理。

## 使用与恢复

### 打开电脑和发送第一问

```mermaid
sequenceDiagram
  participant V as Vue 工作区
  participant S as Swift 会话
  participant G as Go 出站核心
  participant H as 目标电脑
  V->>S: 选机 A
  S->>G: 当前 view 打开 A
  G->>H: 经可用路径协商版本与授权
  H-->>G: workspace 返回用户、库和权限
  G-->>S: link ready
  S-->>V: 目标句柄与摘要
  par 首屏
    V->>S: 目录、设置和最近对话
    S->>G: 投影内业务请求
    G->>H: 按目标库读取
    H-->>V: 经 Go 和 Swift 返回首屏数据
  and 订阅
    V->>S: socket.open
    S->>G: 核实目标句柄并开流
    G->>H: 打开工作区事件流
    H-->>V: 经 Go 和 Swift 返回 auth.ok
    V->>H: 经原连接订阅当前分支
  end
  V->>H: 经原连接提交问题和幂等键
  H-->>V: 受理回执与流式增量
  Note over V,H: 若手机挂起，主机继续已受理任务
  V->>S: 回前台，保留阅读现场
  S->>G: 核实原身份、连接和目标库
  G-->>V: 恢复可用状态
  V->>H: 恢复订阅，按需查原键和增量
```

- **首屏**只读当前目标最近 20 轮，历史按需加载，目录和模型沿用[已有缓存与增量规则](../前端架构设计.md#切换和恢复)。已有有效模型目录时直接发送。业务协议大版本不兼容只影响该机，释放预备通道，显示双方版本与升级入口，双方允许中转时用户可按[浏览器交接](../接口设计.md#浏览器交接)打开系统浏览器。原生工作区始终执行随包代码。
- **切机**时，宿主在工作区挂载前设置根元素属性 `data-curio-ios`。iPhone、iPad 始终通过侧栏设备菜单切换，宽屏和分屏均不显示顶部机器栏。多机首项为[全部设备](../../产品设计/全部设备侧栏PRD.md)，此时添加电脑只合并目录，保留当前正文。单机模式下新机连接成功再切入，失败留在原机，菜单已关闭时迟到结果不抢焦点。关闭最后一台回选机页。非活动机在 App 前台只保留必要的连接、活动摘要、聚合侧栏所需的目录摘要和已开始的保存或上传，暂停正文订阅、终端轮询和已读确认。
- **输入与手势**沿用[移动端适配](../../产品设计/移动端适配PRD.md)。SwiftUI 和页面只由一方计入各边安全区及键盘高度。先实测 iPad 网页额外顶部留白在原生容器内的效果。系统返回、选词和横向代码滚动优先于抽屉，中文候选未确认时不得发送。首版保留共用输入框。
- **文件与语音**由 Swift 调用系统选择器、导出面板，按用户操作请求相应权限。Vue 先按原草稿预留上传 ID，再提交文件句柄。Swift 分块读给 Go，页面接收进度、取消结果与新修订，避免整份文件转成 Base64 传过桥。导出需要临时文件时放入受保护的临时目录，结束清理。未提供设备本地识别前隐藏录音入口，不向目标电脑发送音频。取消、切后台或授权迟到不得触发发送。

### 挂起与断线

iOS [可能在进入后台后挂起进程](https://developer.apple.com/forums/thread/685525)。区分 App 内切换电脑和系统挂起。后者不能依赖心跳或定时器。首版不以推送为恢复条件。后续如加任务完成或审批提醒，另行设计 APNs 投递与撤销，不能依赖[静默推送必达](https://developer.apple.com/documentation/usernotifications/pushing-background-updates-to-your-app)。

| 事件 | 执行顺序 |
| --- | --- |
| 暂时失焦、进入后台 | 暂时失焦只暂停交互相关动作，不销毁工作区。真正进入后台停止录音、暂停重型订阅与探测，尽力提交已有草稿，保留可用游标。不得把挂起处理成退出、关闭全部机器或停止任务 |
| 回前台、换网络 | 合并系统生命周期与网络变化事件。网络状态只触发复核。Go 验证原连接，必要时重建，Vue 按原机器与库重新订阅，等 `subscribed` 后按分支版本、run 和 seq 补差。恢复期间保留现场，过期读取静默丢弃 |
| 已确认离线 | 已读正文可见，保留输入并保护写入。连续不可用满 10 秒按[现有离线规则](../前端架构设计.md#切换和恢复)在该机局部提示。恢复即移除，其他机器可继续操作 |
| [Web 内容进程终止](https://developer.apple.com/documentation/webkit/wknavigationdelegate/webviewwebcontentprocessdidterminate%28_%3A%29) | 原生释放旧 view 的订阅与桥回调，重载内置资源，重新绑定 view。按有效身份先恢复活动机，再恢复其余机器。重新取主机草稿和运行状态，防止重复占用中转名额 |
| 写入结果未知 | 由 [commandRecovery](../../../app/frontend/src/lib/commandRecovery.ts) 按原机、原库、原键[回查受理](../接口设计.md#对话受理回查)。accepted 读取原回执，closed 不再提交，missing 仍须满足[同键补发条件](远程访问延迟反馈.md#受理前后分开管理)。原载荷丢失时禁止从草稿重建写请求 |
| 审批、停止、终端输入和上传中断 | 分别核对原 approval_id、run 快照、终端 cursor、上传 ID 与草稿 revision。终端只续读输出，未决输入不补发。传输 ACK、取消或超时都不能证明业务是否执行 |

### 直连演进

1. **L3 中转**先用 HTTPS/WSS 连通现有站点和主机，保留排队、取消、额度与流控。无直连候选时直接连接，不等未启用的探测。禁用中转时不擅自启用。
2. **L1 局域网**沿用 [`_curio._udp`](../../../app/remote/internal/node/lan.go)，推荐由 [NWBrowser](https://developer.apple.com/documentation/network/nwbrowser) 浏览指定 Bonjour 服务，解析接口、地址、端口和发现标记后交给 Go 完成[双向认证](远程连接与中转服务.md#直连身份与发现)。按 [TN3179](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy) 声明 `NSLocalNetworkUsageDescription`、`NSBonjourServices`。若沿用 Go 原始组播则另核对组播授权。权限拒绝、访客网络隔离或 UDP 不通时继续走允许的路径。无外网时，双方凭有效证明与已知撤销仍可直连。
3. **L2 与热切换**等共享核心和主机支持后接入 STUN、ICE 和路径代次。复用[电脑端公网直连与热切换](公网P2P直连与热切换.md)的策略、无 STUN 时的 IPv6 候选、站点协调和切换提交。仅直连时不申请中转。当前实现只支持断线重连和业务补差，不能据此宣称已实现无损热切。

## 工程与交付

- **构建**　建议一个 Xcode 应用目标覆盖 iPhone 和 iPad。固定 Go、x/mobile 与前端依赖版本，在装有 Xcode 的 macOS 上用 [gomobile bind](https://pkg.go.dev/golang.org/x/mobile/cmd/gomobile) 生成真机及模拟器用 XCFramework，通过[本地 Swift 包](https://developer.apple.com/documentation/xcode/distributing-binary-frameworks-as-swift-packages)接入。前端与 Go 库来自同一提交，比较桥版本、业务协议和投影标识后再打包。生成物、签名材料和测试数据不进 Git。
- **版本**　应用版本、桥版本、wire 版本和 API 版本分别判断。桥不兼容时只报告内置包错误，不下载替代代码。传输主版本不兼容停止该连接，业务主版本不符才走浏览器交接。未支持的特性不对外宣告。首个样机记录 Xcode、SDK、Go、设备和系统版本，据此建议最低系统版本。
- **分发**　先用开发签名验证实机。若上架 App Store，按 [App Review Guidelines](https://developer.apple.com/app-store/review/guidelines/) 复核 2.5.2、4.2 和 4.2.7 的适用性，特别是随包代码、独立使用价值及远程客户端限制。说明本地渲染结构化数据、电脑执行任务和用户可用的系统功能，准备可复现的审核路径。
- **账号与隐私**　若提供注册，上架前按 [5.1.1(v)](https://developer.apple.com/app-store/review/guidelines/#privacy) 提供应用内发起删除账号的入口。[当前站点接口](../../../app/remote/internal/site/http.go)支持退出和撤销登录，仍需另行设计删除中转账号的流程，明确对各主机数据的影响。无论在哪注册，均须按 5.1.2(i) 核对向中转站及第三方 AI 传递个人数据的说明与授权。
- **回退**　移动适配与现有门户、桌面入口独立。原生端异常时保留原站点网页入口，由用户按需打开。移动端不改变现有六包发布流程，不要求主机放宽权限、降级协议或升级数据库。

## 实施顺序

以下编号只描述 iOS 内部进度。首个里程碑可独立验证，不改变 [AC-51 二期退出条件](远程连接与中转服务.md#第二阶段)。

| 阶段 | 工作范围 | 完成标志 |
| --- | --- | --- |
| I0 验证关键依赖 | 在 Mac 上建最小工程，加载随包工作区和一份模拟数据。链接 Go 库，真机跑通一次请求、事件、取消和 Web 内容进程重建 | IOS-01。确认模块能加载、回调有序、取消可回收，再扩展业务接入 |
| I1 单机问答 | 提取 Go 出站核心，接站点登录、机器列表、L3、工作区读取、分支提问、订阅及回查。用隔离站点、测试电脑和模拟执行方 | IOS-02～04。手机完成一次真实链路问答，模拟回执丢失并锁屏恢复，主机只有一条任务 |
| I2 首个可日用候选 | 多机切换、分支、审批、文件、终端、设置、浏览器交接以及 iPhone 与 iPad 交互 | IOS-05～08。列明真实公网、设备和未决布局的覆盖范围。此阶段依赖中转，不宣称完成离线直连 |
| I3 局域网 | 接系统发现与 Go QUIC 出站，处理拒绝权限、离线证明和联网撤销 | IOS-09。在同一网络断开外网仍能连接，直连不可用且允许中转时能恢复 |
| I4 公网直连与热切换 | 跟进共享核心的 ICE、切换提交和在途数据恢复 | IOS-10。另按 RC-02、04、05、09、15 等二期场景取证 |

## 验收矩阵

**全部待验证。** 复用[远程测试环境与证据规则](../../技术验证/远程连接与中转服务验证方案.md#最小环境)。按改动选取对应项。模拟器可核对协议、布局和事件顺序，锁屏、内存回收、权限及真实网络分别记录真机结果。保留设备与版本、网络类型、耗时、错误枚举和计数，不记录凭据、正文或真实文件。

| 编号 | 操作和通过条件 | 对应场景 |
| --- | --- | --- |
| IOS-01 | 离线冷启样机，内置模块和字体完整，无远程静态请求。非主文档、未知操作、旧页面回调均无效。中止流后无悬挂请求 | RC-06、18 |
| IOS-02 | 默认站和自建测试站分别注册、登录、暂停、重启、换站及退出。手机从未作为主机出现。撤权后原句柄不能读写 | RC-06～08、16 |
| IOS-03 | 禁用 UDP，选机、开分支并发送。读到增量和终态，主机任务与原分支一致。候位可取消，释放名额后能继续 | RC-03、09 |
| IOS-04 | 分别在提交前、已受理未回执、生成中锁屏并换网。恢复后同键最多一个任务，已受理结果收敛。另测内容进程终止和 App 冷启动，两者均不自动重放 | RC-05、15 |
| IOS-05 | A、B 使用相同库和分支 ID，交错返回。切机不串草稿、选区、阅读位置或未读。A 换库不影响 B，关闭最后一台回列表 | RC-12、13、15 |
| IOS-06 | iPhone 中文输入、长文跟随和手势，iPad 横竖屏、分屏跨 960 px 和外接键盘。多机始终从侧栏切换，顶部无机器栏。输入无遮挡、不误发、连接保留。记录首个可操作画面时间和多机内存峰值 | MOB-01～09、RC-15 |
| IOS-07 | 大文件传输时继续提问并取消传输。切机后文件不误投，录音入口保持隐藏。审批丢回执只查原审批，终端输入不重复，危险动作点名目标并确认 | RC-05、09、14 |
| IOS-08 | A 同版、B 跨版。仅 B 提示升级并可交接系统浏览器，原生不加载主机脚本，原网页账号与 A 草稿保持 | RC-18 |
| IOS-09 | 两台已登录但从未互连的设备断外网直连。再验拒绝局域网权限、证书过期和联网收到撤销。直连不占中转名额 | RC-01、03、06 |
| IOS-10 | 真实跨网流式生成、文件和终端同时进行时切换路径，覆盖提交确认丢失。核对任务号、文件字节、终端游标及名额归还 | RC-02、04、05、09 |

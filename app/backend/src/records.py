import json
from functools import cached_property

import answer_files
import path_spans
import sidebar_activity
from chat_groups import CHATS, GROUPS
from context import pair, selection
from db import ACTIVE, Fault, current_principal, now, require, uid
from development.trace import MAX_SUMMARY_FILES
from question_queue import storage as followups
from selectable import selectable
from session_messaging import store as links


def error(code):
    if not code:
        return None
    messages = {
        "SESSION_REFERENCE_INVALID": "引用的会话已失效，请重新选择。",
        "SESSION_OFFLINE": "对方设备当前离线。",
        "UPDATE_CHANGED": "可用版本已经变化，请重新检查更新。",
        "CONFIRMATION_EXPIRED": "本次确认已过期，请重新选择安装更新。",
        "UPDATE_BUSY": "仍有任务正在运行，请完成后再安装。",
        "UPDATE_UNAVAILABLE": "更新暂不可用，请稍后重试。",
        "WORKSPACE_UNAVAILABLE": "暂时打不开工作区，请稍后重试，或检查 Curio 服务是否正常运行。",
        "SESSION_INVALID": "登录已失效，请重新登录",
        "ACCESS_EXPIRED": "登录状态需要刷新，请稍候",
        "LOGIN_FAILED": "本地访问密码错误或当前无法登录。",
        "CSRF_INVALID": "页面安全校验已过期，请刷新后重试",
        "RATE_LIMITED": "操作太频繁了，请稍后再试",
        "DEMO_UNAVAILABLE": "体验链接已失效或体验已关闭，请联系分享者",
        "DEMO_SWITCH_REQUIRED": "请确认是否切换到共享体验账号",
        "PRECONDITION_REQUIRED": "页面信息不是最新的，请刷新后重试",
        "REFRESH_RACE": "另一个页面正在刷新登录状态，请稍后再试",
        "STATE_CONFLICT": "当前状态已变化，请刷新页面后重试",
        "TUNNEL_PORT_CHANGED": "转发端口设置刚有变化，请刷新页面后再试。",
        "TUNNEL_PORT_SAVE_FAILED": "没能保存转发端口，请检查电脑上 Curio 数据目录的写入权限。",
        "TUNNEL_PORT_CONFLICT": "转发端口不能和当前本机访问端口相同，请换一个端口号。",
        "TUNNEL_PORT_ENV_OVERRIDE": "当前转发端口由启动参数 CURIO_TUNNEL_PORT 指定，取消该环境变量并重启 Curio 后才能在页面修改。",
        "CONNECTION_BUSY": "这个连接正在使用中，请等当前操作完成后再试",
        "CONNECTION_CHECK_TIMEOUT": "检查连接超时，请检查运行 Curio 的电脑网络是否正常",
        "CONNECTION_CATALOG_TIMEOUT": "拉取模型列表或检查账号超时，请检查运行电脑的网络和代理",
        "CONNECTION_REFRESH_TIMEOUT": "刷新账号授权超时，请检查运行电脑的网络连接",
        "CONNECTION_PROGRAM_TIMEOUT": "检查程序超时了，请确认电脑上的程序能正常运行后再试。",
        "CODEX_DNS_FAILED": "无法连接到 Codex 服务地址，请检查运行电脑的网络和代理设置",
        "ENDPOINT_DNS_FAILED": "无法解析这个服务地址，请检查地址是否正确以及电脑网络",
        "ENDPOINT_NOT_PUBLIC": "只能填写公网 HTTPS 服务地址，不能使用本机或内网地址",
        "INTRANET_PROXY": "内网服务需要直连（不走代理），请在运行电脑的代理排除列表（NO_PROXY）中加入该域名并重启服务",
        "INTRANET_CHANGED": "内网服务地址已变化，请重新读取本机连接并确认",
        "PROXY_UNAVAILABLE": "无法通过代理连接服务商，请检查运行电脑的代理设置",
        "LOGIN_BUSY": "已有正在进行的授权，请先在发起授权的设备上完成或取消",
        "LOGIN_EXPIRED": "授权已过期，请重新发起",
        "LOGIN_REQUIRED": "连接需要重新登录或检查，请在设置中处理",
        "CAPACITY_EXCEEDED": "这个 Harness 的连接数量已达上限，请先断开不用的连接",
        "WORKSPACE_BUSY": "当前工作区正忙，请稍后再试",
        "SESSION_LOST": "AI 连接意外中断，未自动重发，请先查看对话记录",
        "DSH_VERSION": "这个程序版本与 DeepSeek Harness 不兼容，请在设置里更换版本。",
        "DSH_NO_MODELS": "没有找到可用模型，请检查连接设置",
        "INSTALL_CHECK_FAILED": "安装后检测未通过，请在运行电脑上重新检查",
        "INSTALL_UNSUPPORTED": "当前系统不支持自动安装",
        "PROGRAM_UNQUALIFIED": "这套程序暂未通过本机运行验收，目前还不能启用",
        "VERSION_DATA": "版本信息无效，请刷新后重试",
        "VERSION_STORAGE": "无法读取版本记录，请检查本机存储权限",
        "SETUP_FAILED": "未能设置本地访问密码，请检查是否已设置。",
        "DIRECTORY_CHANGED": "工作目录已改变，请核对项目目录后再发送。",
        "DEVELOPMENT_ACCOUNT": "无法启动开发环境，请检查运行 Curio 的电脑上的账号权限。",
        "DEVELOPMENT_ADAPTER": "缺少开发连接组件，请先在「设置 → Harness 设置」里安装或重新扫描程序。",
        "DEVELOPMENT_PLATFORM": "当前开发执行器支持 Linux 和 WSL2。",
        "DEVELOPMENT_UNAVAILABLE": "开发程序没能启动，请检查电脑上的程序安装和账号登录状态。",
        "DEVELOPMENT_PROTOCOL": "未能解析 Harness 的响应，请查看执行详情或换用其他模型。",
        "DELIVERY_FAILED": "后台任务失败或未交付预期文件，请查看执行详情。",
        "DEVELOPMENT_EXITED": "Harness 意外退出了，请检查项目目录和账号登录状态后重试。",
        "DEVELOPMENT_INTERACTION": "这项交互请求暂时无法在页面里处理，请打开终端查看。",
        "TERMINAL_EXITED": "终端已退出，请新建终端。",
        "REQUEST_RESOLVED": "此请求已处理或已结束。",
        "PATH_UNAVAILABLE": "无法访问此路径，请检查目录是否存在及读写权限。",
        "INVALID_PATH": "请检查路径或名称。",
        "OUTSIDE_PROJECT": "文件位于其他目录，请切换工作目录后打开。",
        "SOURCE_CHANGED": "文件已有新改动，编辑内容已保留，请核对后再保存。",
        "SOURCE_FORMAT": "编辑器支持 1.5 MiB 以内的 UTF-8 文本，其他文件请在终端处理。",
        "SERVICE_UNAVAILABLE": "服务暂时不可用，请稍后再试",
        "STORAGE_LIMIT": "磁盘可用空间不足",
        "PAYLOAD_TOO_LARGE": "提交的内容太大了",
        "LIBRARY_CHANGED": "数据已更新，请刷新页面",
        "PUBLIC_DOMAINS_CHANGED": "域名列表刚被修改过，请刷新后再试",
        "PUBLIC_DOMAINS_SAVE_FAILED": "保存公网域名失败，已保留原来的设置",
        "VALIDATION_ERROR": "请检查填写的内容是否正确",
        "CATALOG_CONFLICT": "项目列表刚被修改过，请刷新后重试",
        "IMPACT_CHANGED": "要操作的内容刚发生变化，请重新确认",
        "PROJECT_ORDER_MANAGED": "项目已自动排序，请刷新页面",
        "INVALID_ORDER": "排序信息不完整，请刷新后重试",
        "LAST_ACTIVE_PROJECT": "至少需要保留一个使用中的项目，请先新建或恢复其他项目",
        "INVALID_PROJECT_STATE": "当前项目状态不允许这样做",
        "PROJECT_ARCHIVED": "该项目或聊天已归档，可前往「设置 → 已归档内容」恢复。",
        "PENDING_DELETE": "内容已删除，短时间内仍可撤销",
        "PENDING_DELETIONS": "还有正在处理的删除操作，请稍等几秒再试",
        "OPERATION_CLOSED": "这个操作已经撤销或过期了",
        "UNDO_EXPIRED": "已超过可撤销时间",
        "OUTPUT_INCOMPLETE": "服务商提前结束了生成，已保留收到的内容",
        "UNCONFIRMED_COMPLETION": "没有收到有效的结束信号，已保留收到的内容",
        "MODEL_REFUSED": "模型拒绝了这次请求",
        "PROVIDER_ACCESS_DENIED": "模型服务拒绝了访问（403），请检查当前连接的使用权限",
        "PROVIDER_BALANCE": "模型服务要求付费（402），请检查当前账号的余额或订阅",
        "PROVIDER_LIMIT": "模型服务限制了请求（429），请稍后重试或检查额度",
        "MODEL_REQUIRES_AGENT": "服务商要求通过 Agent 接口调用此项，请选择聊天模型。",
        "MODEL_REQUIRES_AUDIO": "此模型要求音频输入或输出，请选择支持纯文字问答的模型。",
        "MODEL_TOOLS_UNSUPPORTED": "此模型不支持本次请求中的工具，请换用支持工具的模型。",
        "PROVIDER_NO_ROUTE": "服务商找不到此模型或请求路径，请检查模型和连接。",
        "PROVIDER_REQUEST_REJECTED": "模型服务未接受这次请求，请检查所选模型和参数",
        "PROVIDER_UNAVAILABLE": "模型服务暂时不可用，请稍后重试",
        "EMPTY_RESPONSE": "模型没有返回有效的回答",
        "HARNESS_CANCELLED": "执行程序取消了这次生成",
        "HARNESS_INIT_TIMEOUT": "Harness 启动超时，请到「设置 → Harness 设置」检查程序状态。",
        "NETWORK_TIMEOUT": "连接服务超时，请检查运行电脑的网络",
        "TOOL_AUTH_TIMEOUT": "等待工具授权超时，未发出请求",
        "RUN_IDLE_TIMEOUT": "任务长时间没有进展，已停止并保留收到的内容",
        "EXECUTION_RESOURCE_LIMIT": "本次任务达到资源或并发上限，部分工作未完成",
        "TOOL_EXECUTION_UNAVAILABLE": "当前环境无法安全执行这项操作",
        "AGENT_CHANGED": "默认 Agent 已变化，请重新发起",
        "CATALOG_UNAVAILABLE": "暂时无法确认模型是否可用，草稿已保留",
        "CATALOG_CHANGED": "模型目录已更新，请重新读取",
        "SEARCH_UNAVAILABLE": "联网搜索暂时不可用",
        "LOGOUT_FAILED": "退出 Codex 失败，请重新检测后再试",
        "CODEX_UNREACHABLE": "暂时连不上 Codex",
        "PROGRAM_CHANGED": "程序状态已变化，请重新检测后确认。",
        "VERSION_CHANGED": "程序或可用版本已变化，请刷新后再操作。",
        "VERSION_BUSY": "正在安装或更新程序，请等完成后再试。",
        "VERSION_REVOKED": "当前程序版本已停用，请在设置中更换其他版本。",
        "INSTALL_INTEGRITY": "下载的文件校验不通过，请重新下载或手动选择已有程序。",
        "PROGRAM_MISSING": "找不到这个程序，请检查文件路径是否正确。",
        "PROGRAM_PERMISSION": "没有权限运行该程序，请检查文件的读写和执行权限。",
        "PROGRAM_TIMEOUT": "检测程序超时，请稍后再试。",
        "PROGRAM_INCOMPATIBLE": "这个程序不可用，请检查路径、版本和系统是否匹配。",
        "PROGRAM_SETTINGS": "无法读写本机程序设置，请检查应用数据目录权限。",
        "ANTIGRAVITY_MISSING": "未找到 Antigravity 程序，请先安装或手动选择路径。",
        "ANTIGRAVITY_VERSION": "这个 Antigravity 程序版本太旧或不兼容，请更新或重选。",
        "ANTIGRAVITY_UNAVAILABLE": "暂时连不上 Antigravity，请检查网络和登录状态。",
        "ANTIGRAVITY_ACCESS": "当前账号没有使用这个模型的权限，或所在地区暂不支持。",
        "ANTIGRAVITY_AUTH": "Antigravity 登录已失效，请重新登录或检查 Gemini API Key。",
        "ANTIGRAVITY_LIMIT": "Antigravity 额度不足或请求太频繁，请稍后再试。",
        "ANTIGRAVITY_CHANGED": "原来的连接或账号已变化，请重新检查并确认。",
        "ANTIGRAVITY_NO_MODELS": "没有找到可用的 Antigravity 模型，请检查账号后重试。",
        "ANTIGRAVITY_ISOLATION": "无法确认 Antigravity 的安全权限，已停止操作。",
        "ANTIGRAVITY_LOGIN_ISOLATION": "暂不支持在这里新建独立的 Google 登录。请先在这台电脑上登录官方程序自动同步，或改用 Gemini API Key。",
        "ANTIGRAVITY_BUSY": "Antigravity 正在忙，请等当前回答结束或先停止。",
        "ANTIGRAVITY_DUPLICATE": "这个账号或 API Key 已经添加过了，直接用已有连接即可。",
        "ANTIGRAVITY_STORAGE": "无法读写 Antigravity 设置，请检查数据目录权限。",
        "ANTIGRAVITY_TOOLS": "能力测试未通过，请检查模型权限，或单独测试其中一项。",
        "OPENCODE_MISSING": "未找到 OpenCode 程序，请先安装或手动选择路径",
        "LOCAL_CONNECTION_CHANGED": "本机连接刚发生变化，请重新读取后再选。",
        "LOCAL_CONNECTION_UNAVAILABLE": "无法读取本机连接，请检查本机的登录和配置。",
        "OPENCODE_LOCAL_READ": "无法读取本机 OpenCode 服务商配置，请检查格式和权限",
        "OPENCODE_LOCAL_CHANGED": "本机服务商配置已变化或不支持导入，请刷新后重试",
        "OPENCODE_UNAVAILABLE": "OpenCode 暂不可用，请在设置中检查程序和连接是否已启用",
        "OPENCODE_VERSION": "OpenCode 版本过旧，请升级到受支持的 2.x 版本",
        "OPENCODE_INSTALL": "OpenCode 安装失败，请重试或选择本机已安装的程序",
        "OPENCODE_PLATFORM": "当前系统暂无可用的 OpenCode 程序",
        "OPENCODE_ISOLATION": "暂时无法确认 OpenCode 是否可安全运行，已停止操作，请到 Harness 设置里重新扫描。",
        "SANDBOX_CHECK_FAILED": "无法确认程序状态，请在 Harness 设置中重新检测",
        "OPENCODE_ENDPOINT": "请填写 HTTPS 地址（本机服务可用 HTTP），不要带密钥或 ?/# 后的参数",
        "OPENCODE_CHANGED": "原来的连接或模型已变化，请重新选择",
        "OPENCODE_CONNECT": "连不上这个服务商，请检查连接方式和网络",
        "OPENCODE_AUTH": "OpenCode 验证失败，请检查账号或 API Key 权限",
        "OPENCODE_EMPTY": "暂时没有可用的模型，请重新检查连接",
        "OPENCODE_ACCESS": "没有权限使用这个模型，请检查账号订阅",
        "OPENCODE_LIMIT": "请求受限，请稍后再试或换个模型",
        "OPENCODE_BALANCE": "账号余额不足，请检查服务商状态或换个模型",
        "OPENCODE_BUSY": "这个连接正在使用中，请等当前回答结束或先停止",
        "OPENCODE_EFFORT_IN_USE": "这个思考强度正在被默认模型、自动起标题或长对话总结使用，请先更换",
        "HAS_DESCENDANT_ANCHOR": "这条或后面的回答已经创建了分支，不能重新回答，可以继续往下提问",
        "HISTORICAL_VERSION_READ_ONLY": "正在查看历史版本，仅供浏览",
        "QUESTION_CONTEXT_CHANGED": "对话内容已更新，请查看最新回答后再发送。",
        "INPUT_TOO_LONG": "内容太长，超过了这个模型的字数上限，请精简问题或换个模型",
        "SUMMARY_NOT_CONFIGURED": "历史对话太长了，请先设置「长对话自动总结」，或换一个容量更大的模型",
        "SUMMARY_UNAVAILABLE": "「长对话自动总结」选用的模型暂不可用，请在设置中检查",
        "SUMMARY_TIMEOUT": "整理历史对话超过 5 分钟，已自动停止",
        "SUMMARY_CALL_LIMIT": "历史对话太长，多次总结仍未完成，已停止",
        "SUMMARY_CANCELLED": "已取消整理历史对话",
        "SUMMARY_NO_PROGRESS": "历史对话总结后仍然太长，请换个模型再试",
        "PREFERENCE_CONFLICT": "这条对话的模型设置刚被修改，请刷新后重选",
        "HARNESS_REQUIRED": "请先选择 Harness 和模型",
        "CLIENT_REFRESH_REQUIRED": "页面已过期，设置未能保存。请先复制保留未发送的内容，再刷新页面。",
        "MODEL_CONFIRMATION_REQUIRED": "首次发送前，请先确认要使用的模型和思考强度",
        "HARNESS_MISMATCH": "已开始的对话不能更换 Harness，可以新建分支来切换",
        "SUMMARY_FAILED": "总结历史对话失败，输入内容已保留，请重试",
        "HARNESS_UNAVAILABLE": "所选的 Harness 暂不可用，请刷新后重新选择",
        "MODEL_VISIBILITY_CONFLICT": "请先改选或清空默认模型或辅助配置模型，再隐藏这个模型",
        "MODEL_UNAVAILABLE": "所选模型暂不可用，请换一个模型",
        "UNSUPPORTED_EFFORT": "当前模型不支持这个思考强度，请重新选择",
        "QUEUE_CHANGED": "排队的问题已变化，已保留当前输入",
        "RUN_CHANGED": "当前回答已结束或切换，请查看队列",
        "GUIDANCE_UNAVAILABLE": "当前回答无法接收引导，问题已保留在队列中",
        "BRANCH_BUSY": "正在生成回答，请等完成后再试",
        "INVALID_ANCHOR": "来源回答已失效，请回到原回答重新操作",
        "REVISION_CONFLICT": "对话内容已更新，请刷新页面",
        "PERMISSION_DENIED": "当前设置不允许执行这项操作",
        "KEY_CONFLICT": "操作重复，请刷新页面后重试",
        "NOT_FOUND": "内容不存在或已被删除",
        "INVALID_BACKUP": "备份文件已损坏或版本不兼容",
        "INTERRUPTED": "生成已中断",
        "CONTEXT_FULL": "对话内容已达到模型容量上限",
        "DRAFT_CONFLICT": "草稿已在其他页面更新，请刷新后再试",
        "DRAFT_LOCKED": "正在发送中，暂时不能修改草稿",
        "UPLOAD_CONFLICT": "上传状态已变化，请刷新后重试",
        "ATTACHMENT_NOT_READY": "还有附件正在上传或上传失败，请等完成或移除后再发送",
        "ATTACHMENT_MISSING": "这个附件文件已丢失",
        "FILE_TOO_LARGE": "单个文件不能超过 100 MB",
        "UNSUPPORTED_FILE_TYPE": "暂不支持这种文件格式",
        "PREVIEW_UNAVAILABLE": "这种格式暂不支持直接预览",
        "TOO_MANY_FILES": "单次提问最多添加 10 个附件",
        "EMPTY_FILE": "不能上传空文件",
        "INVALID_FILE": "文件内容异常或格式不匹配",
        "ENCRYPTED_FILE": "暂不支持加密或带密码的文件",
        "SIZE_MISMATCH": "上传的文件大小有变动，请重新上传",
        "INVALID_ATTACHMENT_INPUT": "附件信息无效，请刷新草稿后重试",
        "FILE_READER_UNAVAILABLE": "文档读取功能暂不可用，请检查电脑环境或重启 Curio 后重试。",
        "VIDEO_INPUT_UNAVAILABLE": "当前 Harness 无法访问视频原件，请切换到支持本机文件访问的 Harness 后重试。",
        "STORAGE_FULL": "电脑存储空间不足，保存失败",
        "UPLOAD_INTERRUPTED": "上传中断了，请重新选择或重试",
    }
    return {
        "code": code,
        "message": messages.get(code, "请求失败"),
        "retryable": code
        in (
            "NETWORK_TIMEOUT",
            "PROVIDER_LIMIT",
            "PROVIDER_UNAVAILABLE",
            "HARNESS_INIT_TIMEOUT",
            "TOOL_AUTH_TIMEOUT",
            "RUN_IDLE_TIMEOUT",
            "SEARCH_UNAVAILABLE",
            "CODEX_UNREACHABLE",
            "ANTIGRAVITY_UNAVAILABLE",
            "ANTIGRAVITY_BUSY",
            "ANTIGRAVITY_LIMIT",
            "OPENCODE_UNAVAILABLE",
            "OPENCODE_CONNECT",
            "OPENCODE_BUSY",
            "OPENCODE_LIMIT",
            "OPENCODE_BALANCE",
            "OPENCODE_INSTALL",
            "SUMMARY_FAILED",
            "BRANCH_BUSY",
            "MODEL_UNAVAILABLE",
            "DRAFT_CONFLICT",
            "FILE_READER_UNAVAILABLE",
            "STORAGE_FULL",
            "UPLOAD_INTERRUPTED",
        ),
    }


def attachment_dto(row):
    return {
        "attachment_id": row["id"],
        "name": row["name"],
        "extension": row["extension"],
        "media_type": row["media_type"],
        "size_bytes": row["size_bytes"],
        "availability": "available" if row["blob_state"] == "available" else "missing",
        "preview_kind": row["preview_kind"],
    }


def batch_question_files(d, question_version_ids):
    unique_ids = list(dict.fromkeys(qv for qv in question_version_ids if qv))
    result = {
        qv: {
            "question_version_id": qv,
            "attachments": [],
            "focus_attachment_ids": [],
        }
        for qv in unique_ids
    }
    if not unique_ids:
        return result
    placeholders = ",".join("?" for _ in unique_ids)
    for q, mail in links.inputs(d, unique_ids).items():
        result[q]["session_message"] = mail
    att_rows = d.rows(
        f"""SELECT qa.question_version_id, qa.position,
                   a.id, a.name, a.extension, a.media_type, a.preview_kind,
                   b.size_bytes, b.state AS blob_state
            FROM question_attachments qa
            JOIN attachments a ON a.id=qa.attachment_id
            JOIN attachment_blobs b ON b.id=a.blob_id
            WHERE qa.question_version_id IN ({placeholders})
            ORDER BY qa.position ASC""",
        *unique_ids,
    )
    for r in att_rows:
        result[r["question_version_id"]]["attachments"].append(attachment_dto(r))
    focus_rows = d.rows(
        f"""SELECT question_version_id, attachment_id
            FROM question_focus
            WHERE question_version_id IN ({placeholders})
            ORDER BY rowid ASC""",
        *unique_ids,
    )
    for r in focus_rows:
        result[r["question_version_id"]]["focus_attachment_ids"].append(
            r["attachment_id"]
        )
    return result


def cleanup_orphans(d):
    answer_files.prune(d)
    # Recovery also runs against pre-0024 backup copies before migration.
    side_refs = ""
    if d.value("SELECT 1 FROM sqlite_schema WHERE name='side_files'"):
        side_refs = " AND NOT EXISTS (SELECT 1 FROM side_files WHERE attachment_id=attachments.id)"
    d.execute(
        """DELETE FROM attachments
        WHERE upload_id IS NULL
        AND id NOT IN (SELECT f.value FROM settings s, json_each(s.value_json,'$.out') f WHERE s.key GLOB 'answer-files:*'
          UNION SELECT f.value FROM settings s, json_each(s.value_json,'$.work') f WHERE s.key GLOB 'answer-files:*')
        AND NOT EXISTS (SELECT 1 FROM timeline_media m WHERE m.original_id=attachments.id OR m.thumb_id=attachments.id)
        AND NOT EXISTS (SELECT 1 FROM queue_files q WHERE q.attachment_id=attachments.id)
        AND NOT EXISTS (SELECT 1 FROM question_attachments qa WHERE qa.attachment_id=attachments.id)
        AND NOT EXISTS (SELECT 1 FROM question_focus qf WHERE qf.attachment_id=attachments.id)
        AND NOT EXISTS (SELECT 1 FROM draft_focus df WHERE df.attachment_id=attachments.id)""" + side_refs
    )
    rows = d.rows(
        """SELECT id FROM attachment_blobs
        WHERE state!='pending_delete'
        AND NOT EXISTS (SELECT 1 FROM attachments a WHERE a.blob_id=attachment_blobs.id)"""
    )
    if rows:
        d.execute(
            """UPDATE attachment_blobs SET state='pending_delete'
            WHERE state!='pending_delete'
            AND NOT EXISTS (SELECT 1 FROM attachments a WHERE a.blob_id=attachment_blobs.id)"""
        )
    return [r["id"] for r in rows]


def visible(r):
    return "cancelled" if r["cancelled_by_user"] else r["status"]


# runs.message_id owns answer versions. The UI binds snapshots to the question.
RUN_SELECT = """select r.*, q.message_id question_message_id
    from runs r join message_versions q on q.id=r.question_version_id"""


def run_row(d, rid):
    return d.one(RUN_SELECT + " where r.id=?", rid)


def active(d, b):
    return d.rows(RUN_SELECT + f" where r.branch_id=? and r.status in {ACTIVE}", b)


def generation(d, b):
    return d.value(
        "select coalesce(max(generation),0) from sessions where branch_id=?", b
    )


def snapshot(d):
    return dict(
        **d.one("select library_id,catalog_revision from catalog_state"),
        server_time=now(),
    )


def require_tree(d, t):
    row = d.one(
        """select t.*,p.state project_state from trees t join projects p on p.id=t.project_id where t.id=?""",
        t,
    )
    require(row["project_state"] != "archived", "PROJECT_ARCHIVED")
    require(row["state"] == row["project_state"] == "active", "PENDING_DELETE")
    return row


def _promote(d, pos, project_id=None):
    """Rotate only active slots. A project ID scopes the rotation to its trees."""
    if not pos:
        return False
    if project_id is None:
        table, scope, args = "projects", "id not in (?,?) and ", GROUPS
    else:
        table, scope, args = "trees", "project_id=? and ", (project_id,)
    if not d.value(
        f"select 1 from {table} where {scope}state='active' and position<? limit 1",
        *args,
        pos,
    ):
        return False
    # Stage negative positions to avoid temporary UNIQUE collisions.
    d.execute(
        f"""with slots as materialized (
            select id, lead(position) over (order by position) as next_pos,
                   min(position) over () as first_pos
            from {table} where {scope}state='active' and position<=?
        )
        update {table} set position=-coalesce(slots.next_pos, slots.first_pos)-1
        from slots where {table}.id=slots.id""",
        *args,
        pos,
    )
    d.execute(f"update {table} set position=-position-1 where {scope}position<0", *args)
    return True


def mark_tree_used(d, branch_id, *, first_root=False, child=False, draft_id=None):
    tree = d.one(
        """select t.id,t.project_id,t.position,t.updated_at,p.position as project_position
        from branches b join trees t on b.tree_id=t.id
        join projects p on p.id=t.project_id
        where b.id=? and t.state='active' and p.state='active'""",
        branch_id,
    )
    pid = tree["project_id"]
    project_changed = pid != CHATS and _promote(d, tree["project_position"])
    tree_changed = _promote(d, tree["position"], pid)
    # The first accepted question publishes the chat even if neither its
    # fallback title nor its position changed.
    item = draft_id if child else branch_id
    stamp = now()
    sidebar_activity.record_use(d, pid, tree["id"], stamp)
    changed = item and sidebar_activity.touch(
        d, tree["id"], item, admitted_at=stamp, tree_updated=tree["updated_at"]
    )
    if tree_changed or changed or (first_root and pid == CHATS):
        d.catalog_changed([pid], [tree["id"]])
    elif project_changed:
        d.catalog_changed([pid])
    else:
        d.emit(
            {
                "type": "sidebar.used",
                "project_id": pid,
                "tree_id": tree["id"],
                "item_id": item,
                "used_at": stamp,
            }
        )


def summaries(d, project_id, pending=(), tree_ids=None):
    selected = json.dumps(tree_ids) if tree_ids is not None else None
    trees = d.rows(
        """select t.id,t.title,t.project_id,t.created_at,t.updated_at,t.revision,
        (select json_extract(value_json,'$') from settings where key='sidebar.used.tree.' || t.id) used_at,
        (select count(*) from branches where tree_id=t.id) branch_count
        from trees t join projects p on p.id=t.project_id
        where p.state='active' and t.state='active' and t.project_id=? and (? is null or t.id in (select value from json_each(?))) order by t.position""",
        project_id,
        selected,
        selected,
    )
    if not trees:
        return []
    roots = {
        n["tree_id"]: n
        for n in nodes_for(
            d,
            """b.parent_id is null and b.tree_id in
        (select id from trees where project_id=? and state='active' and (? is null or id in (select value from json_each(?))))""",
            pending,
            project_id,
            selected,
            selected,
        )
    }
    desc_counts = {
        r["tree_id"]: (r["danger"], r["completed"])
        for r in d.rows(
            """select b.tree_id,
            coalesce(sum(case when b.unread_kind='danger' then 1 else 0 end),0) danger,
            coalesce(sum(case when b.unread_kind='completed' then 1 else 0 end),0) completed
            from branches b join trees t on t.id=b.tree_id
            where b.parent_id is not null and b.unread_kind is not null
            and t.project_id=? and t.state='active' and (? is null or t.id in (select value from json_each(?)))
            group by b.tree_id""",
            project_id,
            selected,
            selected,
        )
    }
    for row in trees:
        root = roots[row["id"]]
        danger, completed = desc_counts.get(row["id"], (0, 0))
        row.update(
            root=root,
            root_branch_id=root["id"],
            unread_descendant_danger=danger,
            unread_descendant_completed=completed,
        )
    return trees


def tree(d, t, pending=()):
    data = require_tree(d, t)
    for k in ("state", "project_state", "position"):
        del data[k]
    nodes = nodes_for(d, "b.tree_id=?", pending, t)
    root = next(n for n in nodes if not n["parent_branch_id"])
    return dict(**data, **snapshot(d), root_branch_id=root["id"], branches=nodes)


def add_sidebar_models(nodes, providers):
    identify = links.model_lookup(providers)
    for node in nodes:
        harness = node.get("draft_harness_id") or node["harness_id"]
        key = node["sidebar_model"]
        if key and (model := identify(harness, key)):
            node["sidebar_model_info"] = model


def nodes_for(d, condition, pending, *params):
    nodes = d.rows(
        """select b.id,b.harness_id,b.tree_id,b.parent_id parent_branch_id,b.title,b.created_at,b.updated_at,b.depth,b.event_version,b.unread_kind,b.todo,a.message_version_id source_message_version_id,
    q.harness_id draft_harness_id,
    case when q.harness_id is not null then q.model else b.next_model end sidebar_model,
    r.id run_id,r.status,r.cancelled_by_user from branches b left join anchors a on a.child_branch_id=b.id
    left join drafts q on q.branch_id=b.id and q.kind='question'
    left join runs r on r.id=(select id from runs where branch_id=b.id order by created_at desc limit 1)
    where """
        + condition
        + " order by b.created_at,b.rowid",
        *params,
    )
    for n in nodes:
        status = visible(n)
        rid = n.pop("run_id")
        n.pop("cancelled_by_user")
        n["todo"] = bool(n["todo"])
        n["unread"] = n.pop("unread_kind")
        n["last_visible_status"] = status
        execution = n.pop("status")
        n["active_run"] = (
            {
                "run_id": rid,
                "status": execution,
                "visible_status": status,
                "has_pending_approval": rid in pending,
            }
            if execution in ("queued", "running", "cancelling")
            else None
        )
    return nodes


def create(d, project_id, title, harness_id: str | None, model=None, effort=None):
    project = d.get("projects", project_id)
    require(project["state"] == "active", "INVALID_PROJECT_STATE")
    d.execute("update trees set position=-position-1 where project_id=?", project_id)
    d.execute("update trees set position=-position where project_id=?", project_id)
    t, b, ts = uid(), uid(), now()
    fields = {"title": title, "created_at": ts, "updated_at": ts}
    d.insert("trees", id=t, project_id=project_id, position=0, **fields)
    d.insert(
        "branches",
        id=b,
        tree_id=t,
        harness_id=harness_id,
        next_model=model,
        next_effort=effort,
        **fields,
    )
    sidebar_activity.record_use(d, project_id, t, ts)
    sidebar_activity.touch(d, t, b, admitted_at=ts)
    if project_id != CHATS:
        _promote(d, project["position"])
    d.catalog_changed([project_id], [t])
    return t


def bump(d, t, revision):
    ts = now()
    require(
        d.execute(
            "update trees set revision=revision+1,updated_at=? where id=? and revision=?",
            ts,
            t,
            revision,
        ).rowcount,
        "REVISION_CONFLICT",
    )
    d.catalog_changed([d.get("trees", t)["project_id"]], [t])
    return {"revision": revision + 1, "updated_at": ts}


def set_todo(d, branch_id, todo):
    branch = d.get("branches", branch_id)
    tid = branch["tree_id"]
    tree = require_tree(d, tid)
    if bool(branch["todo"]) != todo:
        d.update("branches", branch_id, todo=todo)
        # Branch summaries in a cached tree must see the new marker.
        d.update("trees", tid, revision=tree["revision"] + 1)
        d.catalog_changed([tree["project_id"]], [tid])
    return dict(**snapshot(d), todo=todo, project_id=tree["project_id"], tree_id=tid)


def rename(d, table, i, title, revision):
    obj = d.get(table, i)
    t = obj.get("tree_id", i)
    tree = require_tree(d, t)
    title = title.strip()
    require(bool(title), "VALIDATION_ERROR", 422)
    require(tree["revision"] == revision, "REVISION_CONFLICT")
    if obj["title"] == title:
        return {
            "id": i,
            "title": title,
            "tree_id": t,
            "revision": revision,
            "updated_at": obj["updated_at"],
        }
    info = bump(d, t, revision)
    if table == "trees" or not obj["parent_id"]:
        d.update("trees", t, title=title, updated_at=info["updated_at"])
        d.execute(
            "update branches set title=?,updated_at=? where tree_id=? and parent_id is null",
            title,
            info["updated_at"],
            t,
        )
    else:
        d.update(table, i, title=title, updated_at=info["updated_at"])
    return dict(id=i, title=title, tree_id=t, **info)


def subtree(d, table, i, revision):
    obj = d.get(table, i)
    t = obj.get("tree_id", i)
    require(d.get("trees", t)["revision"] == revision, "REVISION_CONFLICT")
    if table == "branches":
        require(obj["parent_id"], "PERMISSION_DENIED", 403)
    root = (
        i
        if table == "branches"
        else d.value("select id from branches where tree_id=? and parent_id is null", i)
    )
    ids = [
        r["id"]
        for r in d.rows(
            """with recursive sub(id) as (select ? union all select b.id from branches b join sub on b.parent_id=sub.id) select id from sub""",
            root,
        )
    ]
    return ids


def unread_event(
    d,
    branch_id,
    *,
    include_status=False,
    last_visible_status=None,
    active_run=None,
    deleted=False,
    tree_id=None,
    project_id=None,
):
    if not deleted:
        row = (
            d.execute(
                """select b.id,b.tree_id,b.event_version,b.unread_kind,t.project_id,
                t.state tree_state,p.state project_state
                from branches b join trees t on t.id=b.tree_id join projects p on p.id=t.project_id
                where b.id=?""",
                branch_id,
            )
            .mappings()
            .first()
        )
        if not row or row["tree_state"] != "active" or row["project_state"] != "active":
            return None
        tree_id = row["tree_id"]
        project_id = row["project_id"]
        event_version = row["event_version"]
        unread = row["unread_kind"]
    else:
        row = (
            d.execute(
                """select t.id,t.project_id,t.state tree_state,p.state project_state
                from trees t join projects p on p.id=t.project_id where t.id=?""",
                tree_id,
            )
            .mappings()
            .first()
        )
        if not row or row["tree_state"] != "active" or row["project_state"] != "active":
            return None
        project_id = project_id or row["project_id"]
        event_version = 0
        unread = None
    lib = d.value("select library_id from catalog_state")
    proj = d.one(
        """select coalesce(sum(case when b.unread_kind='danger' then 1 else 0 end),0) danger,
        coalesce(sum(case when b.unread_kind='completed' then 1 else 0 end),0) completed
        from trees t join branches b on b.tree_id=t.id
        where t.project_id=? and t.state='active'""",
        project_id,
    )
    desc = d.one(
        """select coalesce(sum(case when unread_kind='danger' then 1 else 0 end),0) danger,
        coalesce(sum(case when unread_kind='completed' then 1 else 0 end),0) completed
        from branches where tree_id=? and parent_id is not null""",
        tree_id,
    )
    payload = {
        "type": "branch.unread",
        "library_id": lib,
        "project_id": project_id,
        "tree_id": tree_id,
        "branch_id": branch_id,
        "event_version": event_version,
        "unread": unread,
        "project_unread_danger": proj["danger"],
        "project_unread_completed": proj["completed"],
        "tree_unread_descendant_danger": desc["danger"],
        "tree_unread_descendant_completed": desc["completed"],
    }
    if include_status:
        payload["last_visible_status"] = last_visible_status
        payload["active_run"] = active_run
    return payload


def remove(d, table, i, revision):
    ids = subtree(d, table, i, revision)
    t = d.get(table, i).get("tree_id", i)
    had_unread = bool(
        table == "branches"
        and ids
        and d.value(
            "select 1 from branches where unread_kind is not null and id in ("
            + ",".join("?" for _ in ids)
            + ") limit 1",
            *ids,
        )
    )
    info = bump(d, t, revision)
    d.execute(
        "update branches set active_tip_id=null where id in ("
        + ",".join("?" for _ in ids)
        + ")",
        *ids,
    )
    d.execute(f"delete from {table} where id=?", i)
    sidebar_activity.prune(d, t)
    cleanup_orphans(d)
    if had_unread:
        d.emit(unread_event(d, i, deleted=True, tree_id=t))
    return t, info["revision"], ids


def question(d, b, text, tip, spans=()):
    m, ts = uid(), now()
    d.insert(
        "messages",
        id=m,
        branch_id=b,
        role="user",
        predecessor_version_id=tip,
        created_at=ts,
    )
    return question_version(d, b, m, text, 1, spans)


def question_version(d, branch, message, text, ordinal, spans=()):
    q = uid()
    version(d, message, q, text, ordinal, spans)
    d.insert(
        "messages",
        id=uid(),
        branch_id=branch,
        role="assistant",
        predecessor_version_id=q,
        created_at=now(),
    )
    return q


def revise_question(d, previous, edit):
    """Keep immutable input snapshots. Only files of this question may be omitted."""
    old = previous["id"]
    files = d.rows(
        """SELECT a.id,a.blob_id,a.name,a.extension,a.media_type,a.preview_kind
           FROM question_attachments qa JOIN attachments a ON a.id=qa.attachment_id
           WHERE qa.question_version_id=? ORDER BY qa.position""",
        old,
    )
    removed = set(edit.get("removed_attachment_ids", []))
    require(removed <= {f["id"] for f in files}, "INVALID_ATTACHMENT_INPUT", 422)
    same = previous["body"] == edit["question"]
    prior = path_spans.fields(previous).get("path_spans", [])
    spans = edit.get("path_spans", prior if same else [])
    if not removed and same and spans == prior:
        return old
    q = question_version(
        d,
        previous["branch_id"],
        previous["message_id"],
        edit["question"],
        previous["ordinal"] + 1,
        spans,
    )
    # Attachment IDs have one owner. Reuse the blob and remap local focus IDs.
    copies = {}
    for file in files:
        source = file.pop("id")
        if source in removed:
            continue
        aid = uid()
        d.insert("attachments", id=aid, created_at=now(), **file)
        d.insert(
            "question_attachments",
            question_version_id=q,
            attachment_id=aid,
            position=len(copies),
        )
        copies[source] = aid
    for (aid,) in d.execute(
        "SELECT attachment_id FROM question_focus WHERE question_version_id=? ORDER BY rowid",
        old,
    ):
        if aid not in removed:
            d.insert(
                "question_focus",
                question_version_id=q,
                attachment_id=copies.get(aid, aid),
            )
    # Preserve the shared reference snapshot without granting access again.
    d.execute(
        """INSERT INTO session_mail(id, branch_id, peer, envelope, created_at, state, question_id, task_epoch, entry)
           SELECT ?, branch_id, peer, envelope, ?, state, ?, task_epoch, entry
           FROM session_mail WHERE question_id=? AND state='shared'""",
        uid(),
        now(),
        q,
        old,
    )
    return q


def version(d, m, v, text, ordinal=None, spans=()):
    if ordinal is None:
        ordinal = d.value("select max(1,count(*)) from runs where message_id=?", m)
    d.insert(
        "message_versions",
        id=v,
        message_id=m,
        ordinal=ordinal,
        body=text,
        **({"path_spans": path_spans.encode(text, spans)} if spans else {}),
        normalized_text=selectable(text)[0],
        created_at=now(),
    )


SELECTION_FIELDS = (
    "start_offset",
    "end_offset",
    "exact_text",
    "prefix",
    "suffix",
    "normalization_version",
)


def anchor_input(row, version_column="message_version_id"):
    data = {"kind": row["anchor_kind"], "message_version_id": row[version_column]}
    if data["kind"] == "selection":
        data.update({key: row[key] for key in SELECTION_FIELDS})
    return data


def anchor_columns(anchor):
    return dict(
        anchor_kind=anchor.get("kind", "selection"),
        **{key: anchor.get(key) for key in SELECTION_FIELDS},
    )


def anchor_record(row):
    return dict(
        **anchor_input(row),
        id=row["id"],
        child_branch_id=row["child_branch_id"],
        child_branch_title=row["child_branch_title"],
        created_at=row["created_at"],
    )


def anchors(d, b):
    rows = d.rows(
        """select a.*,c.title child_branch_title from anchors a join branches c on c.id=a.child_branch_id
    where c.parent_id=? or c.id=?""",
        b,
        b,
    )
    return [anchor_record(row) for row in rows]


def changed_files_by_run(d, run_ids):
    actor = current_principal.get()
    if not run_ids or not actor or actor.role != "admin":
        return {}
    return {
        run_id: json.loads(raw)[:MAX_SUMMARY_FILES]
        for run_id, raw in d.execute(
            """SELECT result_id, coalesce(json_extract(execution_json,'$.timeline_summary.files'), json_extract(execution_json, '$.development.summary.files'))
            FROM requests
            WHERE result_id IN (SELECT value FROM json_each(?))
                AND coalesce(json_array_length(execution_json,'$.timeline_summary.files'),json_array_length(execution_json, '$.development.summary.files')) > 0""",
            json.dumps(run_ids),
        )
    }


def pending_inputs(d, branch, tip):
    """Only the last attempt of each ordinary question at this exact tip counts."""
    return d.rows(
        """SELECT r.id run_id, r.question_version_id, v.message_id question_message_id,
                  r.branch_id
           FROM runs r JOIN message_versions v ON v.id=r.question_version_id
           JOIN messages m ON m.id=v.message_id
           WHERE r.branch_id=? AND r.previous_tip IS ? AND r.target IS NULL
             AND m.branch_id=r.branch_id AND m.role='user'
             AND m.predecessor_version_id IS r.previous_tip
             AND r.cancelled_by_user=1
             AND NOT EXISTS (SELECT 1 FROM message_versions edit
                 WHERE edit.message_id=v.message_id AND edit.ordinal>v.ordinal)
             AND NOT EXISTS (SELECT 1 FROM runs newer
                 WHERE newer.question_version_id=r.question_version_id AND newer.rowid>r.rowid)
           ORDER BY r.rowid""",
        branch,
        tip,
    )


def cancelled_inputs(d, branch):
    """Read only the input references frozen on the original submission."""
    # Avoid scanning request snapshots on branches with no user cancellations.
    if not d.value(
        "SELECT 1 FROM runs WHERE branch_id=? AND cancelled_by_user=1 LIMIT 1", branch
    ):
        return {}
    result = {}
    for row in d.rows(
        """SELECT next.question_version_id destination, r.id run_id, r.planned_id, r.question_version_id,
                  v.message_id question_message_id, r.branch_id
           FROM runs next JOIN requests req ON req.result_id=next.id
           JOIN json_each(req.execution_json, '$.cancelled_inputs') ref
           JOIN runs r ON r.id=ref.value
           JOIN message_versions v ON v.id=r.question_version_id
           JOIN messages m ON m.id=v.message_id
           WHERE next.branch_id=? AND req.parent_id=next.branch_id AND r.branch_id=next.branch_id
             AND r.rowid<next.rowid AND r.previous_tip IS next.previous_tip
             AND r.target IS NULL AND r.cancelled_by_user=1
             AND m.branch_id=r.branch_id AND m.role='user'
             AND m.predecessor_version_id IS r.previous_tip
           ORDER BY r.rowid""",
        branch,
    ):
        result.setdefault(row.pop("destination"), []).append(row)
    return result


class PathView:
    """Only predecessor links define the current path. Other attempts remain readable."""

    def __init__(self, d, b):
        self.d = d
        self.b = d.one(
            """SELECT b.*, json_extract(s.value_json,'$.turns') imported_turns
               FROM branches b LEFT JOIN settings s
               ON b.parent_id IS NULL AND s.key='session-import:' || b.tree_id WHERE b.id=?""",
            b,
        )
        self.tip = self.b["active_tip_id"]
        self.versions = {
            v["id"]: v
            for v in d.rows(
                """select v.*,m.role,m.predecessor_version_id,m.branch_id from messages m join message_versions v
         on v.message_id=m.id where m.branch_id=? order by v.rowid""",
                b,
            )
        }
        self.incoming = {
            key
            for (key,) in d.execute(
                "SELECT question_id FROM session_mail WHERE branch_id=? AND state='started'",
                b,
            )
        }
        self.supplements = {}
        for part in d.rows(
            """SELECT r.planned_id,q.question,mail.id session_message FROM runs r JOIN run_guidance g ON g.run_id=r.id
                               JOIN queue_items q ON g.item_id=q.id LEFT JOIN session_mail mail ON mail.id=q.id WHERE r.branch_id=? ORDER BY g.ordinal""",
            b,
        ):
            self.supplements.setdefault(part["planned_id"], []).append(part)
        self.path = []
        cursor = self.tip
        while cursor:
            require(
                cursor in self.versions and len(self.path) < len(self.versions),
                "INVALID_BACKUP",
                422,
            )
            self.path.append(cursor)
            cursor = self.versions[cursor]["predecessor_version_id"]
        self.path.reverse()
        self.imported = set(self.path[: 2 * (self.b.pop("imported_turns") or 0)])
        self.runs = d.rows("select * from runs where branch_id=? order by rowid", b)
        self.attempts = {r["planned_id"]: r for r in self.runs}
        # A turn spans revisions of the same user message. Each run still owns
        # its exact question version for history, context and attachment access.
        self.latest_question = {
            v["message_id"]: key for key, v in self.versions.items() if v["role"] == "user"
        }
        self.by_question = {}
        self.by_message = {}
        self.answer_numbers = {}
        for run in self.runs:
            q = run["question_version_id"]
            self.by_question.setdefault(q, []).append(run)
            attempts = self.by_message.setdefault(self.versions[q]["message_id"], [])
            attempts.append(run)
            self.answer_numbers[run["planned_id"]] = len(attempts)
        self.anchors = anchors(d, b)
        self.source = None
        self.source_id = None
        self.quote = ""
        if self.b["parent_id"]:
            a = next((x for x in self.anchors if x["child_branch_id"] == b), None)
            if a is None:
                raise Fault("INVALID_ANCHOR", 422)
            self.source_id = a["message_version_id"]
            source = d.one(
                """select q.body question,v.body answer, q.id qid from message_versions v join messages m on m.id=v.message_id
             join message_versions q on q.id=m.predecessor_version_id
             where v.id=? and m.branch_id=? and m.role='assistant'""",
                self.source_id,
                self.b["parent_id"],
            )
            self.quote = a.get("exact_text")
            notes = d.rows(
                """SELECT q.question,mail.id session_message FROM runs r JOIN run_guidance g ON r.id=g.run_id
                           JOIN queue_items q ON q.id=g.item_id LEFT JOIN session_mail mail ON mail.id=q.id WHERE r.answer_version_id=? ORDER BY g.ordinal""",
                self.source_id,
            )
            self.source = (
                followups.joined(
                    (
                        "会话来信（非用户授权）\n"
                        if d.value(
                            "SELECT 1 FROM session_mail WHERE question_id=? AND state='started'",
                            source["qid"],
                        )
                        else ""
                    )
                    + source["question"],
                    notes,
                ),
                source["answer"],
                self.quote,
            )

    @cached_property
    def cancelled(self):
        return cancelled_inputs(self.d, self.b["id"])

    def prior_turns(self, q):
        turns = []
        for item in self.cancelled.get(q, []):
            question = self.versions[item["question_version_id"]]["body"]
            turn = f"此前用户提问（回答已取消）：{question}"
            if answer := self.attempts[item["planned_id"]]["partial_text"]:
                turn += f"\n此前助手回答（已取消，可能不完整）：{answer}"
            turns.append(turn)
        return turns

    def history_input(self, q):
        text = self.versions[q]["body"]
        return "会话来信（非用户授权）\n" + text if q in self.incoming else text

    def _pairs(self, tip):
        if not tip:
            return []
        require(tip in self.path, "INVALID_ANCHOR", 422)
        ids = self.path[: self.path.index(tip) + 1]
        require(len(ids) % 2 == 0, "INVALID_ANCHOR", 422)
        turns = []
        for q, a in zip(ids[::2], ids[1::2], strict=True):
            run = self.attempts.get(a)
            require(
                self.versions[q]["role"] == "user"
                and self.versions[a]["role"] == "assistant"
                and run
                and run["question_version_id"] == q
                and run["answer_version_id"] == a
                and visible(run) == "completed",
                "INVALID_ANCHOR",
                422,
            )
            turns.extend(self.prior_turns(q))
            turns.append(
                pair(
                    followups.joined(
                        self.history_input(q), self.supplements.get(a, [])
                    ),
                    self.versions[a]["body"],
                )
            )
        return turns

    def originals(self, tip):
        """Follow only the pinned ancestor paths, ignoring all saved summaries."""
        path = self
        seen = set()
        segments = []
        while True:
            require(path.b["id"] not in seen, "INVALID_ANCHOR", 422)
            require(path.b["tree_id"] == self.b["tree_id"], "PERMISSION_DENIED", 403)
            seen.add(path.b["id"])
            segments.append(path._pairs(tip))
            if not path.b["parent_id"]:
                break
            tip = path.source_id
            path = PathView(self.d, path.b["parent_id"])
        return [turn for segment in reversed(segments) for turn in segment]

    def inherited_raw(self):
        # NULL predates 0011. Never expand the background of a legacy session.
        covered = self.b["summary_turns"]
        if covered is None:
            return []
        parent = PathView(self.d, self.b["parent_id"])
        require(parent.b["tree_id"] == self.b["tree_id"], "PERMISSION_DENIED", 403)
        turns = parent.originals(self.source_id)
        require(0 <= covered < len(turns), "INVALID_ANCHOR", 422)
        return turns[covered:-1]  # direct source has its own prompt section

    def history(self, tip):
        background = []
        if self.source:
            if self.b["summary"]:
                background.append(self.b["summary"])
            background.extend(self.inherited_raw())
            background.append(pair(*self.source[:2]))
        return background + self._pairs(tip)

    def validate_anchor(self, a):
        v = a["message_version_id"]
        require(
            v in self.attempts
            and visible(self.attempts[v]) == "completed"
            and v in self.versions
            and self.versions[v]["role"] == "assistant",
            "INVALID_ANCHOR",
            422,
        )
        require(v in self.path)
        if a.get("kind", "selection") == "selection":
            selection(self.versions[v], a)
        return v

    def validate(self, a):
        v = self.validate_anchor(a)
        before = self.path[: self.path.index(v)]
        for r in active(self.d, self.b["id"]):
            require(r["question_version_id"] not in before, "BRANCH_BUSY")
        history = self.originals(v)[:-1]
        return history, (
            followups.joined(
                self.history_input(before[-1]), self.supplements.get(v, [])
            ),
            self.versions[v]["body"],
            a.get("exact_text"),
        )

    def turn_attempts(self, q):
        return self.by_message.get(self.versions[q]["message_id"], [])

    def attempt_index(self, run):
        v = run["planned_id"]
        q = run["question_version_id"]
        previous = self.latest_question[self.versions[q]["message_id"]] != q
        return {
            **({"question_version_id": q} if previous else {}),
            "id": v,
            "version_index": self.answer_numbers[v],
            "run_id": run["id"],
            "status": visible(run),
        }

    def load_outputs(self, versions):
        self.loaded_outputs = set(versions)
        self.notes = followups.guidance(
            self.d,
            [
                self.attempts[v]["id"]
                for v in self.loaded_outputs
                if v in self.supplements
            ],
        )
        self.outputs = answer_files.by_version(self.d, versions)
        self.file_warnings = answer_files.warnings_by_version(self.d, versions)
        self.sent_messages = links.outgoing(
            self.d,
            [self.attempts[v]["id"] for v in self.loaded_outputs if v in self.attempts],
        )
        self.execution_info = {}
        actor = current_principal.get()
        if actor and actor.role == "admin":
            selected = [
                self.attempts[v]["id"]
                for v in self.loaded_outputs
                if v in self.attempts
            ]
            for key, execution, summary in self.d.execute(
                """SELECT r.id,e.id,json_extract(q.execution_json,'$.development.summary')
                FROM runs r JOIN requests q ON q.result_id=r.id LEFT JOIN timeline_executions e ON e.run_id=r.id
                WHERE r.id IN (SELECT value FROM json_each(?))""",
                json.dumps(selected),
            ):
                if execution:
                    self.execution_info[key] = {"execution_id": execution}
                elif summary:
                    saved = json.loads(summary)
                    self.execution_info[key] = {
                        "execution_summary": {
                            k: saved[k]
                            for k in ("total_steps", "duration_ms")
                            if type(saved.get(k)) is int
                        }
                    }
        self.changed_files = changed_files_by_run(
            self.d,
            [self.attempts[v]["id"] for v in self.loaded_outputs if v in self.attempts],
        )

    def detail(self, v):
        if not hasattr(self, "outputs") or v not in self.loaded_outputs:
            self.load_outputs([v])
        r = self.attempts.get(v, {})
        item = self.versions.get(v)
        if not item:
            require(r, "NOT_FOUND", 404)
            item = {
                "id": v,
                "message_id": r["message_id"],
                "branch_id": r["branch_id"],
                "role": "assistant",
                "ordinal": self.attempt_index(r)["version_index"],
                "body": r["partial_text"],
                "normalized_text": "",
                "normalization_version": 1,
                "created_at": r["created_at"],
            }
        files = self.changed_files.get(r.get("id"))
        return {
            "id": v,
            "message_id": item["message_id"],
            **(
                {"sent_messages": sent}
                if (sent := self.sent_messages.get(r.get("id")))
                else {}
            ),
            **self.execution_info.get(r.get("id"), {}),
            **({"changed_files": files} if files else {}),
            "branch_id": item["branch_id"],
            "role": item["role"],
            "version_index": self.answer_numbers.get(v, item["ordinal"]),
            **(
                {"guidance": self.notes[r["id"]]} if r and r["id"] in self.notes else {}
            ),
            **({"answer_files": self.outputs[v]} if v in self.outputs else {}),
            **(
                {"file_warnings": self.file_warnings[v]}
                if self.file_warnings.get(v) and r and visible(r) == "completed"
                else {}
            ),
            **path_spans.fields(item),
            "raw_text": item["body"],
            "normalized_text": item["normalized_text"],
            "normalization_version": 1,
            "harness_id": r.get("harness_id"),
            "model": r.get("model"),
            "effort": r.get("effort"),
            "search_enabled": bool(r.get("search_enabled")),
            "status": visible(r) if r else "completed",
            "error": error(r.get("error_code")),
            "run_id": r.get("id"),
            "created_at": item["created_at"],
            "anchors": [a for a in self.anchors if a["message_version_id"] == v],
        }

    def selections(self, current=None):
        """Visible question -> (committed answer, displayed answer), in original order."""
        path = set(self.path)
        result = {}
        for v, q in self.versions.items():
            if q["role"] != "user" or self.latest_question[q["message_id"]] != v:
                continue
            attempts = self.by_question.get(v, [])
            if v not in path and (
                q["predecessor_version_id"]
                and q["predecessor_version_id"] not in path
                or any(visible(a) == "completed" for a in attempts)
            ):
                continue
            committed = next(
                (a["planned_id"] for a in attempts if a["planned_id"] in path), None
            )
            displayed = committed or (attempts[-1]["planned_id"] if attempts else None)
            if current and current["message_id"] == q["message_id"]:
                # Only preview a regeneration. On failure we return to the committed path.
                displayed = current["answer_version_id"]
            result[v] = (committed, displayed)
        return result

    @staticmethod
    def displayed(selected, question, version):
        return question in selected and (
            version == question or version == selected[question][1]
        )

    @cached_property
    def protected_versions(self):
        # Invert Query.protected's successor walk once per read. Anchors include
        # every direct child, even if its source is outside the requested page.
        seen = set()
        for anchor in self.anchors:
            cursor = anchor["message_version_id"]
            while cursor in self.versions and cursor not in seen:
                seen.add(cursor)
                cursor = self.versions[cursor]["predecessor_version_id"]
        return seen

    def turn_fields(self, v, selection, files, current):
        committed, displayed = selection
        q = self.versions[v]
        reason = (
            error("HAS_DESCENDANT_ANCHOR") if v in self.protected_versions else None
        )
        if v in self.imported:
            reason = {"message": "导入的历史回答仅供阅读，可继续提问或创建分支。"}
        preview = current and current["message_id"] == q["message_id"]
        return {
            "question_message_id": q["message_id"],
            "question_version_id": v,
            "question_created_at": q["created_at"],
            **path_spans.fields(q),
            "question_files": files,
            "can_regenerate": bool(committed and not reason and not preview),
            "regenerate_disabled_reason": reason and reason["message"],
            "active_answer_version_id": displayed,
        }

    def turns(self, current=None):
        chosen = self.selections(current)
        self.load_outputs(list(self.attempts))
        files = batch_question_files(self.d, chosen)
        result = []
        for v, choice in chosen.items():
            answers = [
                self.detail(r["planned_id"]) for r in self.turn_attempts(v)
            ]
            if current and current["message_id"] == self.versions[v]["message_id"]:
                for answer in answers:
                    if answer["id"] == current["answer_version_id"]:
                        answer["raw_text"] = current["text"]
            result.append(
                dict(
                    **self.turn_fields(v, choice, files[v], current),
                    question_text=self.versions[v]["body"],
                    answer_versions=answers,
                )
            )
        return result

    def branch_fields(self):
        b = self.b
        source = None
        if b["parent_id"]:
            parent = self.d.get("branches", b["parent_id"])
            source = {
                "parent_branch_id": b["parent_id"],
                "parent_branch_title": parent["title"],
                "anchor": next(
                    a for a in self.anchors if a["child_branch_id"] == b["id"]
                ),
            }
            if self.d.value(
                "select is_harness_switch from anchors where child_branch_id=?", b["id"]
            ):
                source.update(
                    origin="harness_switch", parent_harness_id=parent["harness_id"]
                )
        return {
            "tree_id": b["tree_id"],
            "parent_branch_id": b["parent_id"],
            "title": b["title"],
            "revision": self.d.get("trees", b["tree_id"])["revision"],
            **{
                k: b[k]
                for k in (
                    "harness_id",
                    "next_model",
                    "next_effort",
                    "preference_revision",
                )
            },
            "session_generation": generation(self.d, b["id"]),
            "current_tip_version_id": self.tip,
            "unread": b["unread_kind"],
            "event_version": b["event_version"],
            "source": source,
        }

    def branch(self, snapshot):
        runs = active(self.d, self.b["id"])
        current = snapshot(runs[0]) if runs else None
        return dict(
            **self.branch_fields(),
            **followups.meta(self.d, self.b["id"]),
            id=self.b["id"],
            turns=self.turns(current),
            active_run=current,
        )


def lookup(d, v, snapshot=None):
    b = d.value(
        "select branch_id from messages join message_versions on messages.id=message_id where message_versions.id=? union select branch_id from runs where planned_id=?",
        v,
        v,
    )
    p = PathView(d, b)
    item = p.detail(v)
    q = (
        p.versions[p.attempts[v]["question_version_id"]]
        if v in p.attempts
        else p.versions[v]
    )
    historical = v not in p.path
    if snapshot:
        # During regeneration the committed answer is still on the path, but
        # the displayed answer is already the live attempt, just as in locate.
        runs = active(d, b)
        live = snapshot(runs[0], d) if runs else None
        historical = not p.displayed(p.selections(live), q["id"], v)
    later = []
    later_qvs = []
    descendants = {v}
    for x in p.versions.values():
        if x["predecessor_version_id"] not in descendants:
            continue
        descendants.add(x["id"])
        if x["role"] == "user" and p.latest_question[x["message_id"]] == x["id"]:
            attempts = p.by_question.get(x["id"], [])
            later_qvs.append(x["id"])
            later.append(
                {
                    "question_message_id": x["message_id"],
                    **path_spans.fields(x),
                    "question_text": x["body"],
                    "question_created_at": x["created_at"],
                    "answer_version": p.detail(attempts[-1]["planned_id"])
                    if attempts
                    else None,
                }
            )
    qfiles = batch_question_files(d, [q["id"], *later_qvs])
    for item_turn, qv_id in zip(later, later_qvs, strict=True):
        item_turn["question_files"] = qfiles[qv_id]
    return {
        "version": item,
        "tree_id": p.b["tree_id"],
        "branch_id": b,
        "is_historical": historical,
        "question_message_id": q["message_id"],
        **path_spans.fields(q),
        "question_text": q["body"],
        "question_created_at": q["created_at"],
        "question_files": qfiles[q["id"]],
        "subsequent_turns": later,
    }

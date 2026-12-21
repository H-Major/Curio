from functools import cached_property

from context import pair, selection
from db import ACTIVE, Fault, now, require, uid
from selectable import selectable


def error(code):
    if not code:
        return None
    messages = {
        "WORKSPACE_UNAVAILABLE": "个人工作区暂时无法打开，请稍后再试或联系管理员",
        "SESSION_INVALID": "登录已失效，请重新登录",
        "ACCESS_EXPIRED": "需要续期",
        "LOGIN_FAILED": "邮箱或密码错误，或暂时无法登录",
        "USER_ACCESS_CLOSED": "当前未开放普通用户访问",
        "REAUTH_REQUIRED": "请再次输入密码确认操作",
        "CSRF_INVALID": "安全校验已失效，请刷新后重试",
        "RATE_LIMITED": "操作过于频繁，请稍后再试",
        "SANDBOX_REQUIRED": "请先在安全设置中启用沙箱",
        "USER_ACCESS_OPEN": "请先关闭普通用户访问",
        "PRECONDITION_REQUIRED": "请先获取当前版本",
        "REFRESH_RACE": "另一页面正在续期，请稍后读取会话",
        "STATE_CONFLICT": "当前状态不允许此操作，请刷新",
        "CONNECTION_BUSY": "连接正在使用，请等待当前操作完成后重试",
        "CONNECTION_CHECK_TIMEOUT": "检查个人连接超时，请检查服务电脑的网络后重试",
        "CONNECTION_CATALOG_TIMEOUT": "获取模型目录或核验账号超时，请检查服务电脑的网络和代理",
        "CONNECTION_REFRESH_TIMEOUT": "订阅续签超时，请检查服务电脑到授权服务的连接",
        "CONNECTION_PROGRAM_TIMEOUT": "本机程序检查超时，请检查服务电脑上的程序和沙箱状态",
        "CODEX_DNS_FAILED": "无法安全解析 Codex 服务地址，请检查服务电脑的 DNS 和代理设置",
        "ENDPOINT_DNS_FAILED": "无法解析服务地址，请检查服务电脑的 DNS 后重试",
        "ENDPOINT_NOT_PUBLIC": "服务地址包含非公网、本机或本站目标，无法批准为共享端点",
        "INTRANET_PROXY": "内网连接需要直连，请将服务域名加入服务电脑的 NO_PROXY 后重启服务",
        "INTRANET_CHANGED": "内网地址已变化，请重新读取本机连接并批准",
        "PROXY_UNAVAILABLE": "无法通过代理连接服务商，请检查服务电脑的代理设置",
        "LOGIN_BUSY": "已有个人连接正在授权，请在发起设备完成或取消",
        "LOGIN_EXPIRED": "个人连接授权已过期，请重新发起",
        "LOGIN_REQUIRED": "请检查个人连接或重新授权",
        "CAPACITY_EXCEEDED": "此 Harness 已达个人连接上限，请先断开不再使用的连接",
        "WORKSPACE_BUSY": "个人工作区仍在使用，请稍后再试",
        "SESSION_LOST": "执行会话中断，未自动重发，请先核对本次结果",
        "DSH_NO_MODELS": "未发现可用模型，请检查服务配置",
        "INSTALL_CHECK_FAILED": "安装后验证失败，请在服务电脑重新检查",
        "INSTALL_UNSUPPORTED": "当前环境不支持此安装操作",
        "INSTALL_VERSION_MISMATCH": "程序版本和已核验的版本不一致",
        "PROGRAM_UNQUALIFIED": "此程序组合尚未通过隔离验证，无法启用",
        "VERSION_DATA": "版本记录无效，请核对后重试",
        "VERSION_STORAGE": "无法读取版本记录，请检查存储状态",
        "REGISTRATION_FAILED": "注册未完成，请核对注册信息",
        "RECOVERY_FAILED": "密码重置未完成，请核对恢复信息",
        "SETUP_FAILED": "初始化未完成，请核对初始化信息",
        "SERVICE_UNAVAILABLE": "服务暂时不可用",
        "STORAGE_LIMIT": "可用存储空间不足",
        "PAYLOAD_TOO_LARGE": "请求内容过大",
        "LIBRARY_CHANGED": "数据库已切换，请刷新页面",
        "PUBLIC_DOMAINS_CHANGED": "域名列表已更新，请重新读取后再操作",
        "PUBLIC_DOMAINS_SAVE_FAILED": "无法保存公网域名，已保留原配置",
        "VALIDATION_ERROR": "请检查名称、项目和请求条件",
        "CATALOG_CONFLICT": "项目列表已更新，请刷新后重试",
        "IMPACT_CHANGED": "影响范围已变化，请重新确认",
        "INVALID_ORDER": "排序项目不完整或不属于同一组",
        "PROJECT_TITLE_TAKEN": "已有同名项目，请检查项目列表及设置中的已归档内容。若刚删除，请等待清理完成",
        "LAST_ACTIVE_PROJECT": "请先新建或恢复另一个项目",
        "INVALID_PROJECT_STATE": "项目当前状态不允许此操作",
        "PROJECT_ARCHIVED": "项目已归档，可前往设置中的已归档内容恢复",
        "PENDING_DELETE": "内容已删除，撤销期内可恢复",
        "PENDING_DELETIONS": "有内容正在删除，请稍后重试",
        "OPERATION_CLOSED": "操作已撤销或已失效",
        "UNDO_EXPIRED": "撤销时间已过",
        "SEARCH_UNAVAILABLE": "联网搜索不可用",
        "LOGOUT_FAILED": "退出 Codex 失败，请重新检测后重试",
        "CODEX_UNREACHABLE": "无法连接 Codex",
        "PROGRAM_CHANGED": "程序或选择已变化，请重新检测后确认。",
        "VERSION_CHANGED": "程序或推荐版本已经变化，请核对后重新操作。",
        "VERSION_BUSY": "已有安装或更新任务，请稍后再试。",
        "VERSION_REVOKED": "当前版本已停用，请在连接页选择其他可用版本。",
        "INSTALL_INTEGRITY": "程序文件校验失败，请重新下载或指定已有程序。",
        "PROGRAM_MISSING": "未找到该程序，请检查绝对路径。",
        "PROGRAM_PERMISSION": "程序不可执行，请检查读取与执行权限。",
        "PROGRAM_TIMEOUT": "检测超时，请检查程序或稍后重试。",
        "PROGRAM_INCOMPATIBLE": "无法验证该程序，请检查绝对路径、来源、系统和版本。",
        "PROGRAM_SETTINGS": "无法读写本机程序设置，请检查应用数据目录。",
        "ANTIGRAVITY_MISSING": "未找到 Antigravity CLI，请指定本机程序或安装。",
        "ANTIGRAVITY_VERSION": "此程序不支持所需的 Antigravity 接口，请检查版本和路径。",
        "ANTIGRAVITY_UNAVAILABLE": "无法连接 Antigravity，请检查网络和登录状态后重试。",
        "ANTIGRAVITY_ACCESS": "该账号暂时无法使用此模型，请检查账号权限和服务所在地区。",
        "ANTIGRAVITY_AUTH": "Antigravity 认证失败，请重新登录或检查 Gemini API Key。",
        "ANTIGRAVITY_LIMIT": "Antigravity 额度不足或请求受限，请稍后重试。",
        "ANTIGRAVITY_CHANGED": "原连接或账号已变化，请重新检测并确认。",
        "ANTIGRAVITY_NO_MODELS": "未发现可用的 Antigravity 模型，请检查账号后重新检测。",
        "ANTIGRAVITY_ISOLATION": "无法确认 Antigravity 的工具权限，已停止本次操作。",
        "ANTIGRAVITY_LOGIN_ISOLATION": "无法隔离新的 Google 登录。可在本机登录官方 CLI 后确认复用，或添加 Gemini API Key。",
        "ANTIGRAVITY_BUSY": "Antigravity 正在使用中，请等待任务结束或先取消。",
        "ANTIGRAVITY_DUPLICATE": "此账号或密钥已添加，请选择已有连接。",
        "ANTIGRAVITY_STORAGE": "无法读写 Antigravity 本机设置，请检查应用数据目录和权限。",
        "ANTIGRAVITY_TOOLS": "本次未能核实工具调用和出处，可检查模型权限或改为单独验证。",
        "OPENCODE_MISSING": "未找到 OpenCode，请安装或指定程序路径",
        "LOCAL_CONNECTION_CHANGED": "本机连接已变化或预览已过期，请重新读取。",
        "LOCAL_CONNECTION_UNAVAILABLE": "无法读取本机连接，请检查本机登录和配置。",
        "OPENCODE_LOCAL_READ": "无法读取本机 OpenCode 提供商，请检查配置格式与访问权限",
        "OPENCODE_LOCAL_CHANGED": "本机提供商已变更或不支持直接导入，请刷新列表后重试",
        "OPENCODE_UNAVAILABLE": "OpenCode 暂不可用，请在设置中检查程序连接和提供商是否已启用",
        "OPENCODE_VERSION": "请使用支持 ACP 和管理接口的 OpenCode 2.x 版本",
        "OPENCODE_INSTALL": "OpenCode 安装或校验失败，请重试或指定已安装的程序",
        "OPENCODE_PLATFORM": "当前系统没有兼容的 OpenCode 程序",
        "OPENCODE_ISOLATION": "无法验证 OpenCode 运行环境，已停止本次操作",
        "SANDBOX_CHECK_FAILED": "无法确认运行环境，请在安全设置中重新检测",
        "SANDBOX_SAVE_FAILED": "无法保存安全设置，已保留原选择",
        "OPENCODE_ENDPOINT": "请填写 HTTPS 服务地址，本机服务也可用 HTTP。地址不能包含密钥、查询或片段",
        "OPENCODE_CHANGED": "原连接或模型信息已变更，请重新选择来源和模型",
        "OPENCODE_CONNECT": "无法连接该提供商，请检查认证方式并重试",
        "OPENCODE_AUTH": "OpenCode 未通过认证或授权，请检查账户和工作区权限",
        "OPENCODE_EMPTY": "暂未发现可用的问答模型，请重新检测或检查连接",
        "OPENCODE_ACCESS": "没有使用此模型的权限，请检查工作区与订阅",
        "OPENCODE_LIMIT": "请求受限，请稍后手动重试或改选模型",
        "OPENCODE_BALANCE": "提供商额度不足，请检查服务状态或改选模型",
        "OPENCODE_BUSY": "连接正在使用，请等待任务完成或先取消",
        "OPENCODE_EFFORT_IN_USE": "档位正用于默认问答、标题或分支摘要，请先更换对应强度",
        "HAS_DESCENDANT_ANCHOR": "该轮或后续问答已有子分支，请继续提问",
        "HISTORICAL_VERSION_READ_ONLY": "历史版本只读",
        "INPUT_TOO_LONG": "输入超出模型上下文限制，请缩短问题或切换模型",
        "SUMMARY_NOT_CONFIGURED": "历史较长，请设置分支摘要，或改用更大窗口的问答模型",
        "SUMMARY_UNAVAILABLE": "分支摘要服务不可用，请检查配置或连接",
        "SUMMARY_TIMEOUT": "压缩超过 5 分钟，已停止",
        "SUMMARY_CALL_LIMIT": "已达到 12 次摘要调用上限",
        "SUMMARY_CANCELLED": "压缩已取消",
        "SUMMARY_NO_PROGRESS": "摘要未能进一步缩短，请调整模型后重试",
        "PREFERENCE_CONFLICT": "此节点的模型已更新，请刷新后重选",
        "HARNESS_REQUIRED": "请先选择工具和模型",
        "CLIENT_REFRESH_REQUIRED": "此页面已过期，设置未保存。请先保留未发送的内容，再刷新页面。",
        "MODEL_CONFIRMATION_REQUIRED": "请先确认模型和思考强度",
        "HARNESS_MISMATCH": "无法更换已绑定的 Harness",
        "SUMMARY_FAILED": "摘要生成失败，已保留输入，请重试",
        "HARNESS_UNAVAILABLE": "所选 Harness 不可用，请刷新后重新选择",
        "MODEL_VISIBILITY_CONFLICT": "请先更换或清空使用该模型的设置，或重新勾选要使用的模型",
        "MODEL_UNAVAILABLE": "模型不可用，请重新选择",
        "UNSUPPORTED_EFFORT": "模型与思考强度不兼容",
        "BRANCH_BUSY": "分支忙，请稍后再试",
        "INVALID_ANCHOR": "分支来源无效",
        "REVISION_CONFLICT": "树已更新，请刷新",
        "PERMISSION_DENIED": "操作未获授权",
        "KEY_CONFLICT": "幂等键冲突",
        "NOT_FOUND": "记录不存在",
        "INVALID_BACKUP": "备份文件损坏或版本不兼容",
        "INTERRUPTED": "任务已中断",
        "CONTEXT_FULL": "上下文窗口已满",
        "DRAFT_CONFLICT": "草稿已在其他操作中更新，请重新同步",
        "DRAFT_LOCKED": "草稿正在提交准备中，暂不可修改",
        "UPLOAD_CONFLICT": "上传占位状态冲突，请刷新后重试",
        "ATTACHMENT_NOT_READY": "仍有附件未上传就绪或上传失败，请先处理",
        "ATTACHMENT_MISSING": "该资料原件已缺失",
        "FILE_TOO_LARGE": "单份文件不能超过 100 MiB",
        "UNSUPPORTED_FILE_TYPE": "不支持的文件格式",
        "PREVIEW_UNAVAILABLE": "该格式不支持站内原件预览",
        "TOO_MANY_FILES": "每轮最多新增上传 10 份资料",
        "EMPTY_FILE": "不支持上传空文件",
        "INVALID_FILE": "文件内容或格式校验未通过",
        "ENCRYPTED_FILE": "暂不支持已加密或受密码保护的文件",
        "SIZE_MISMATCH": "上传字节数与预留声明不符",
        "INVALID_ATTACHMENT_INPUT": "附件或重点选择参数不合法",
        "FILE_READER_UNAVAILABLE": "文档读取服务暂不可用，请稍后重试",
        "STORAGE_FULL": "本地存储空间不足，保存失败",
        "UPLOAD_INTERRUPTED": "上传已中断，请重新选择或重试",
    }
    return {
        "code": code,
        "message": messages.get(code, "请求失败"),
        "retryable": code
        in (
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
    d.execute(
        """DELETE FROM attachments
        WHERE upload_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM question_attachments qa WHERE qa.attachment_id=attachments.id)
        AND NOT EXISTS (SELECT 1 FROM question_focus qf WHERE qf.attachment_id=attachments.id)
        AND NOT EXISTS (SELECT 1 FROM draft_focus df WHERE df.attachment_id=attachments.id)"""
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


def mark_tree_used(d, branch_id):
    """Move this branch's tree to the first visible slot in the same transaction."""
    tree = d.one(
        """select t.id,t.project_id,t.position from trees t
        join branches b on b.tree_id=t.id where b.id=? and t.state='active'""",
        branch_id,
    )
    pid, pos = tree["project_id"], tree["position"]
    if not pos or not d.value(
        "select 1 from trees where project_id=? and state='active' and position<? limit 1",
        pid,
        pos,
    ):
        return

    # Each preceding tree takes the next visible slot. Keep pending deletions in
    # place and stage negative positions to avoid temporary UNIQUE collisions.
    d.execute(
        """with slots as materialized (
            select id, lead(position) over (order by position) as next_pos,
                   min(position) over () as first_pos
            from trees where project_id=? and state='active' and position<=?
        )
        update trees set position=-coalesce(slots.next_pos, slots.first_pos)-1
        from slots where trees.id=slots.id""",
        pid,
        pos,
    )
    d.execute(
        "update trees set position=-position-1 where project_id=? and position<0", pid
    )
    d.catalog_changed([pid], [tree["id"]])


def summaries(d, project_id, pending=(), tree_id=None):
    trees = d.rows(
        """select t.id,t.title,t.project_id,t.created_at,t.updated_at,t.revision,
        (select count(*) from branches where tree_id=t.id) branch_count
        from trees t join projects p on p.id=t.project_id
        where p.state='active' and t.state='active' and t.project_id=? and (? is null or t.id=?) order by t.position""",
        project_id,
        tree_id,
        tree_id,
    )
    if not trees:
        return []
    roots = {
        n["tree_id"]: n
        for n in nodes_for(
            d,
            """b.parent_id is null and b.tree_id in
        (select id from trees where project_id=? and state='active' and (? is null or id=?))""",
            pending,
            project_id,
            tree_id,
            tree_id,
        )
    }
    for row in trees:
        root = roots[row["id"]]
        row.update(root=root, root_branch_id=root["id"])
    return trees


def tree(d, t, pending=()):
    data = require_tree(d, t)
    for k in ("state", "project_state", "position"):
        del data[k]
    nodes = nodes_for(d, "b.tree_id=?", pending, t)
    root = next(n for n in nodes if not n["parent_branch_id"])
    return dict(**data, **snapshot(d), root_branch_id=root["id"], branches=nodes)


def nodes_for(d, condition, pending, *params):
    nodes = d.rows(
        """select b.id,b.harness_id,b.tree_id,b.parent_id parent_branch_id,b.title,b.created_at,b.updated_at,b.depth,a.message_version_id source_message_version_id,
    r.id run_id,r.status,r.cancelled_by_user from branches b left join anchors a on a.child_branch_id=b.id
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
    require(d.get("projects", project_id)["state"] == "active", "INVALID_PROJECT_STATE")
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


def remove(d, table, i, revision):
    ids = subtree(d, table, i, revision)
    t = d.get(table, i).get("tree_id", i)
    info = bump(d, t, revision)
    d.execute(
        "update branches set active_tip_id=null where id in ("
        + ",".join("?" for _ in ids)
        + ")",
        *ids,
    )
    d.execute(f"delete from {table} where id=?", i)
    cleanup_orphans(d)
    return t, info["revision"], ids


def question(d, b, text, tip):
    q, m, ts = uid(), uid(), now()
    d.insert(
        "messages",
        id=m,
        branch_id=b,
        role="user",
        predecessor_version_id=tip,
        created_at=ts,
    )
    version(d, m, q, text)
    d.insert(
        "messages",
        id=uid(),
        branch_id=b,
        role="assistant",
        predecessor_version_id=q,
        created_at=ts,
    )
    return q


def version(d, m, v, text):
    ordinal = d.value("select max(1,count(*)) from runs where message_id=?", m)
    d.insert(
        "message_versions",
        id=v,
        message_id=m,
        ordinal=ordinal,
        body=text,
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


class PathView:
    """Only predecessor links define the current path. Other attempts remain readable."""

    def __init__(self, d, b):
        self.d = d
        self.b = d.get("branches", b)
        self.tip = self.b["active_tip_id"]
        self.versions = {
            v["id"]: v
            for v in d.rows(
                """select v.*,m.role,m.predecessor_version_id,m.branch_id from messages m join message_versions v
         on v.message_id=m.id where m.branch_id=? order by v.rowid""",
                b,
            )
        }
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
        self.runs = d.rows("select * from runs where branch_id=? order by rowid", b)
        self.attempts = {r["planned_id"]: r for r in self.runs}
        self.by_question = {}
        for run in self.runs:
            self.by_question.setdefault(run["question_version_id"], []).append(run)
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
                """select q.body question,v.body answer from message_versions v join messages m on m.id=v.message_id
             join message_versions q on q.id=m.predecessor_version_id
             where v.id=? and m.branch_id=? and m.role='assistant'""",
                self.source_id,
                self.b["parent_id"],
            )
            self.quote = a.get("exact_text")
            self.source = (source["question"], source["answer"], self.quote)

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
            turns.append(pair(self.versions[q]["body"], self.versions[a]["body"]))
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
        q = self.versions[before[-1]]
        return history, (
            q["body"],
            self.versions[v]["body"],
            a.get("exact_text"),
        )

    def attempt_index(self, run):
        v = run["planned_id"]
        item = self.versions.get(v)
        ordinal = (
            item["ordinal"]
            if item
            else 1
            + sum(
                x["message_id"] == run["message_id"]
                and x["created_at"] < run["created_at"]
                for x in self.by_question[run["question_version_id"]]
            )
        )
        return {
            "id": v,
            "version_index": ordinal,
            "run_id": run["id"],
            "status": visible(run),
        }

    def detail(self, v):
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
        return {
            "id": v,
            "message_id": item["message_id"],
            "branch_id": item["branch_id"],
            "role": item["role"],
            "version_index": item["ordinal"],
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
            if q["role"] != "user":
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
        preview = current and current["message_id"] == q["message_id"]
        return {
            "question_message_id": q["message_id"],
            "question_version_id": v,
            "question_created_at": q["created_at"],
            "question_files": files,
            "can_regenerate": bool(committed and not reason and not preview),
            "regenerate_disabled_reason": reason and reason["message"],
            "active_answer_version_id": displayed,
        }

    def turns(self, current=None):
        chosen = self.selections(current)
        files = batch_question_files(self.d, chosen)
        result = []
        for v, choice in chosen.items():
            answers = [
                self.detail(r["planned_id"]) for r in self.by_question.get(v, [])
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
            source = {
                "parent_branch_id": b["parent_id"],
                "parent_branch_title": self.d.get("branches", b["parent_id"])["title"],
                "anchor": next(
                    a for a in self.anchors if a["child_branch_id"] == b["id"]
                ),
            }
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
            "source": source,
        }

    def branch(self, snapshot):
        runs = active(self.d, self.b["id"])
        current = snapshot(runs[0]) if runs else None
        return dict(
            **self.branch_fields(),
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
        if x["role"] == "user":
            attempts = p.by_question.get(x["id"], [])
            later_qvs.append(x["id"])
            later.append(
                {
                    "question_message_id": x["message_id"],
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
        "question_text": q["body"],
        "question_created_at": q["created_at"],
        "question_files": qfiles[q["id"]],
        "subsequent_turns": later,
    }

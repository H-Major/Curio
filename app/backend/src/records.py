from context import normalize, pair, selection
from db import ACTIVE, now, require, uid


def error(code):
    if not code:
        return None
    messages = {
        "SEARCH_UNAVAILABLE": "联网搜索不可用",
        "CODEX_UNREACHABLE": "无法连接 Codex",
        "HAS_DESCENDANT_ANCHOR": "该轮或后续问答已有子分支，请继续提问",
        "HISTORICAL_VERSION_READ_ONLY": "历史版本只读",
        "INPUT_TOO_LONG": "请缩短问题或选文",
        "SUMMARY_FAILED": "摘要生成失败",
        "MODEL_UNAVAILABLE": "模型不可用，请重新选择",
        "UNSUPPORTED_EFFORT": "模型与思考强度不兼容",
        "BRANCH_BUSY": "分支忙，请稍后再试",
        "INVALID_ANCHOR": "选区无效",
        "REVISION_CONFLICT": "树已更新，请刷新",
        "PERMISSION_DENIED": "操作未获授权",
        "KEY_CONFLICT": "幂等键冲突",
        "NOT_FOUND": "记录不存在",
        "INVALID_BACKUP": "备份文件损坏或版本不兼容",
        "INTERRUPTED": "任务已中断",
        "CONTEXT_FULL": "上下文窗口已满",
    }
    return {
        "code": code,
        "message": messages.get(code, "请求失败"),
        "retryable": code
        in (
            "SEARCH_UNAVAILABLE",
            "CODEX_UNREACHABLE",
            "SUMMARY_FAILED",
            "BRANCH_BUSY",
            "MODEL_UNAVAILABLE",
        ),
    }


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


def summaries(d):
    return d.rows("""select t.*,max(case when parent_id is null then b.id end) root_branch_id,count(*) branch_count
    from trees t join branches b on b.tree_id=t.id group by t.id order by t.updated_at desc""")


def tree(d, t, pending=()):
    data = d.get("trees", t)
    nodes = d.rows(
        """select b.id,b.tree_id,b.parent_id parent_branch_id,b.title,b.created_at,b.updated_at,b.depth,a.message_version_id source_message_version_id,
    r.id run_id,r.status,r.cancelled_by_user from branches b left join anchors a on a.child_branch_id=b.id
    left join runs r on r.id=(select id from runs where branch_id=b.id order by created_at desc limit 1)
    where b.tree_id=? order by b.created_at""",
        t,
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
        if not n["parent_branch_id"]:
            data["root_branch_id"] = n["id"]
    return dict(**data, branches=nodes)


def create(d, title):
    t, b, ts = uid(), uid(), now()
    fields = {"title": title, "created_at": ts, "updated_at": ts}
    d.insert("trees", id=t, **fields)
    d.insert("branches", id=b, tree_id=t, **fields)
    data = tree(d, t)
    return {
        "root_branch": data.pop("branches")[0],
        "tree": dict(**data, branch_count=1),
    }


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
    return {"revision": revision + 1, "updated_at": ts}


def rename(d, table, i, title, revision):
    t = d.get(table, i).get("tree_id", i)
    info = bump(d, t, revision)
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
        normalized_text=normalize(text),
        created_at=now(),
    )


def anchors(d, b):
    return d.rows(
        """select a.*,c.title child_branch_title from anchors a join branches c on c.id=a.child_branch_id
    where c.parent_id=? or c.id=?""",
        b,
        b,
    )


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
        self.anchors = anchors(d, b)
        self.source = None
        self.background = []
        self.quote = ""
        if self.b["parent_id"]:
            a = next(x for x in self.anchors if x["child_branch_id"] == b)
            self.source = d.one(
                """select q.body question,v.body answer from message_versions v join messages m on m.id=v.message_id
             join message_versions q on q.id=m.predecessor_version_id where v.id=?""",
                a["message_version_id"],
            )
            self.quote = a["exact_text"]
            if self.b["summary"]:
                self.background.append(self.b["summary"])
            self.background.append(pair(*self.source.values()))
            self.source = (self.source["question"], self.source["answer"], self.quote)

    def history(self, tip):
        ids = self.path[: self.path.index(tip) + 1] if tip else []
        return self.background + [
            pair(self.versions[q]["body"], self.versions[a]["body"])
            for q, a in zip(ids[::2], ids[1::2], strict=True)
        ]

    def validate(self, a):
        v = a["message_version_id"]
        require(
            v in self.attempts and visible(self.attempts[v]) == "completed",
            "INVALID_ANCHOR",
            422,
        )
        require(v in self.path)
        selection(self.versions[v], a)
        before = self.path[: self.path.index(v)]
        for r in active(self.d, self.b["id"]):
            require(r["question_version_id"] not in before, "BRANCH_BUSY")
        q = self.versions[before[-1]]
        return self.history(q["predecessor_version_id"]), (
            q["body"],
            self.versions[v]["body"],
            a["exact_text"],
        )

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
                "ordinal": 1
                + sum(
                    x["message_id"] == r["message_id"]
                    and x["created_at"] < r["created_at"]
                    for x in self.runs
                ),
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
            "model": r.get("model"),
            "effort": r.get("effort"),
            "search_enabled": bool(r.get("search_enabled")),
            "status": visible(r) if r else "completed",
            "error": error(r.get("error_code")),
            "run_id": r.get("id"),
            "created_at": item["created_at"],
            "anchors": [a for a in self.anchors if a["message_version_id"] == v],
        }

    def turns(self):
        result = []
        for v, q in self.versions.items():
            if q["role"] != "user":
                continue
            attempts = [
                self.detail(r["planned_id"])
                for r in self.runs
                if r["question_version_id"] == v
            ]
            if v not in self.path and (
                q["predecessor_version_id"]
                and q["predecessor_version_id"] not in self.path
                or any(a["status"] == "completed" for a in attempts)
            ):
                continue
            current = next((a["id"] for a in attempts if a["id"] in self.path), None)
            reason = error("HAS_DESCENDANT_ANCHOR") if self.d.protected(v) else None
            result.append(
                {
                    "question_message_id": q["message_id"],
                    "question_version_id": v,
                    "question_text": q["body"],
                    "question_created_at": q["created_at"],
                    "can_regenerate": bool(current and not reason),
                    "regenerate_disabled_reason": reason and reason["message"],
                    "active_answer_version_id": current
                    or (attempts[-1]["id"] if attempts else None),
                    "answer_versions": attempts,
                }
            )
        return result

    def branch(self, snapshot):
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
        runs = active(self.d, b["id"])
        current = snapshot(runs[0]) if runs else None
        turns = self.turns()
        if current:
            # Preview only. A failed or cancelled regeneration keeps the original tip.
            turn = next(
                t for t in turns if t["question_message_id"] == current["message_id"]
            )
            turn["active_answer_version_id"] = current["answer_version_id"]
            turn["can_regenerate"] = False
            for answer in turn["answer_versions"]:
                if answer["id"] == current["answer_version_id"]:
                    answer["raw_text"] = current["text"]
        return {
            "id": b["id"],
            "tree_id": b["tree_id"],
            "parent_branch_id": b["parent_id"],
            "title": b["title"],
            "revision": self.d.get("trees", b["tree_id"])["revision"],
            "session_generation": generation(self.d, b["id"]),
            "current_tip_version_id": self.tip,
            "source": source,
            "turns": turns,
            "active_run": current,
        }


def lookup(d, v):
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
    later = []
    descendants = {v}
    for x in p.versions.values():
        if x["predecessor_version_id"] not in descendants:
            continue
        descendants.add(x["id"])
        if x["role"] == "user":
            answers = [
                p.detail(r["planned_id"])
                for r in p.runs
                if r["question_version_id"] == x["id"]
            ]
            later.append(
                {
                    "question_message_id": x["message_id"],
                    "question_text": x["body"],
                    "question_created_at": x["created_at"],
                    "answer_version": answers[-1] if answers else None,
                }
            )
    return {
        "version": item,
        "tree_id": p.b["tree_id"],
        "branch_id": b,
        "is_historical": v not in p.path,
        "question_message_id": q["message_id"],
        "question_text": q["body"],
        "question_created_at": q["created_at"],
        "subsequent_turns": later,
    }

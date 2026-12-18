"""Opt-in, single-turn capability check using only a generated public example."""

import asyncio
import hashlib
import re
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field

from attachments import BlobStore
from contracts import Contract
from db import Settings, require, uid
from maintenance import preferences
from reader_broker import AuthorizedBlob, ReaderBroker

from .profiles import CHANGED, ToolCheck
from .provider import AntigravityProvider
from .runtime import READ, SEARCH


class Verify(Contract):
    model: str = Field(pattern=r"^agy:[a-f0-9]{32}:[a-f0-9]{32}$")
    read: bool
    search: bool
    confirmed: bool


def question(aid: str | None, search: bool):
    parts = ["这是一次工具检查。请实际使用指定工具，简短回答。不要调用其他工具。"]
    if aid:
        parts.append(
            '请先用 call_mcp_tool，ServerName="curiotree"，ToolName="read_attachment"，'
            f'Arguments={{"attachment_id":"{aid}"}} 读取附件《发布记录.txt》。'
            f"写出资料编号和记录中的发布日期（YYYY-MM-DD），附上文件引用 [发布记录](#ct-file/{aid}?line_start=1&line_end=2)。"
        )
    if search:
        parts.append(
            "请实际用 search_web 查询 Python 3.13.0 正式版的发布日期，只用公开关键词。"
            "用 YYYY-MM-DD 格式作答，附上 python.org 上该版本发布页的完整 Markdown 链接（不要搜索中转链接）。"
        )
        if aid:
            parts.append("比较附件与网上查到的两个版本，说明哪个发布时间更晚。")
    return "\n".join(parts)


def evidence(
    program: str, completed: set[str], text: str, aid: str | None, marker: str
):
    read = bool(
        aid
        and READ in completed
        and marker in text
        and "2023-10-02" in text
        and f"#ct-file/{aid}?line_start=1&line_end=2)" in text
    )
    search = bool(
        SEARCH in completed
        and "2024-10-07" in text
        and re.search(
            r"\]\(https://(?:www\.)?python\.org/downloads/release/python-3130/?\)", text
        )
    )
    return ToolCheck(program=program, read=read, search=search)


async def verify(s: AntigravityProvider, jobs, body: Verify):
    require(body.confirmed and (body.read or body.search), "VALIDATION_ERROR", 422)
    c, model = s.resolve(body.model)
    candidate = s.selected()
    pref = await jobs.db.read(preferences)
    require(not body.search or pref["search_enabled"], "SEARCH_UNAVAILABLE", 409)
    require(
        not body.read or (s.broker and s.broker.ready), "FILE_READER_UNAVAILABLE", 422
    )
    native = model["native_id"]
    effort = model["efforts"][0]["value"] if model["efforts"] else None
    run_id = uid()
    aid = uid() if body.read else None
    marker = secrets.token_hex(6)

    def authorize():
        require(
            s.selected() == candidate and s.resolve(body.model)[0] is c, CHANGED, 409
        )
        s.authorize(c)

    async def allow_search():
        authorize()
        return body.search

    # Separate store, IPC path and grant. No project files can be addressed here.
    with TemporaryDirectory(prefix="ct-agy-sample-") as tmp:
        broker = client = token = None
        try:
            async with asyncio.timeout(180):
                if aid:
                    assert s.broker
                    store = BlobStore(Settings(data=Path(tmp)))
                    data = f"资料编号 {marker}\nPython 3.12.0 正式发布日期 2023-10-02\n".encode()
                    store.object_path(aid).write_bytes(data)
                    broker = ReaderBroker(store, s.broker.tool_env)
                    await broker.start()
                    require(broker.ready, "FILE_READER_UNAVAILABLE", 422)
                    token = broker.register_run(
                        run_id,
                        run_id,
                        1,
                        [
                            AuthorizedBlob(
                                aid,
                                aid,
                                hashlib.sha256(data).hexdigest(),
                                "txt",
                                "available",
                            )
                        ],
                    )
                client = await s.connect(
                    c,
                    search=body.search,
                    socket=broker.sock_path if broker else None,
                    token=token,
                )
                answer: list[str] = []
                with s.target.active(s.target.plan):
                    await client.generate(
                        native,
                        effort,
                        question(aid, body.search),
                        answer.append,
                        lambda *_: None,
                        allow_search,
                        authorize,
                        None,
                    )
                authorize()
                check = evidence(
                    candidate.key, client.completed, "".join(answer), aid, marker
                )
        finally:
            if broker:
                broker.revoke_run(run_id)
            if client:
                await client.close()
            if broker:
                await broker.close()

    # Never combine two independent checks into an unverified simultaneous claim.
    authorize()
    old = c.profile
    receipts = old.verified_tools.copy()
    if check.read or check.search:
        receipts[native] = check
    else:
        # A complete answer without tool evidence invalidates a previous claim.
        receipts.pop(native, None)
    c.profile = old.model_copy(update={"verified_tools": receipts})
    try:
        s.save(connections=s.connections)
    except BaseException:
        c.profile = old
        raise
    c.verified = True
    c.last_error = None
    s.changed()
    require(check.read or check.search, "ANTIGRAVITY_TOOLS", 422)
    return {"read": check.read, "search": check.search}

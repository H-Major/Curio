"""AC-40 real account dispatcher, throwaway projects, PTY and local ACP stand-in."""

import asyncio
import json
import os
import platform
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from leased_client import accounts

from db import Fault, uid

pytestmark = pytest.mark.skipif(
    sys.platform != "linux"
    and not (sys.platform == "darwin" and platform.machine().lower() == "arm64"),
    reason="Native POSIX development backend",
)


@pytest.fixture(autouse=True)
def deployment(monkeypatch):
    monkeypatch.delenv("CURIO_DEVELOPMENT_USER", raising=False)


async def create(actor, root, headers=None, status=201):
    return await actor.request(
        "POST",
        "/projects",
        {"title": "demo", "working_directory": str(root)},
        headers=headers
        or {
            "x-catalog-revision": str(
                (await actor.get("/projects"))["catalog_revision"]
            ),
            "idempotency-key": uid(),
        },
        status=status,
    )


def test_working_directory_picker_filters_before_paging(tmp_path):
    from development.worker import listing

    hidden = {".git", ".venv", ".config", "__pycache__", "node_modules"}
    for name in hidden:
        (tmp_path / name).mkdir()
    (tmp_path / ".config" / "demo").mkdir()
    tree = listing(tmp_path, 0, for_picker=False)
    assert {item["name"] for item in tree["entries"]} == hidden
    assert listing(tmp_path, 0, for_picker=True) == {"entries": [], "next_offset": None}
    direct = listing(tmp_path / ".config", 0, for_picker=True)
    assert [item["name"] for item in direct["entries"]] == ["demo"]

    projects = [f"demo.{i:03}" for i in range(151)]
    for name in projects:
        (tmp_path / name).mkdir()
    first = listing(tmp_path, 0, for_picker=True)
    second = listing(tmp_path, first["next_offset"], for_picker=True)
    assert [item["name"] for item in first["entries"] + second["entries"]] == projects
    assert second["next_offset"] is None


def test_git_tree_status_handles_non_git_and_subdirectories(tmp_path, monkeypatch):
    from development.worker import git_tree_status

    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    assert git_tree_status(None) == {
        "repository": False,
        "revision": "",
        "changes": [],
        "ignored": [],
        "truncated": False,
    }

    repo = tmp_path / "repo"
    sub = repo / "pkg"
    sub.mkdir(parents=True)
    (repo / ".gitignore").write_text("pkg/build/\nroot_ignored/\n")
    (sub / "tracked.py").write_text("a = 1\n")
    for args in [
        ["init"],
        ["add", ".gitignore", "pkg/tracked.py"],
        [
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.test",
            "commit",
            "-m",
            "init",
        ],
    ]:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    (sub / "tracked.py").write_text("a = 2\n")
    (sub / "new.py").write_text("b = 1\n")
    (sub / "build").mkdir()
    (sub / "build" / "out.js").write_text("x\n")
    (repo / "root_ignored").mkdir()
    (repo / "root_ignored" / "z.txt").write_text("z\n")

    monkeypatch.chdir(sub)
    state = git_tree_status(None)
    assert state["repository"] is True and not state["truncated"]
    assert isinstance(state["changes"], list)
    assert {c["path"]: c["xy"] for c in state["changes"]} == {
        "tracked.py": ".M",
        "new.py": "??",
    }
    assert state["ignored"] == ["build/"]
    assert git_tree_status(state["revision"]) == {"unchanged": True}


async def test_files_git_and_binding(tmp_path):
    root = tmp_path / "demo 空格"
    root.mkdir()
    src = root / "code.py"
    src.write_bytes(b"hello\r\n")
    for args in [
        ["init"],
        ["symbolic-ref", "HEAD", "refs/heads/main"],
        ["add", "code.py"],
        [
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.test",
            "commit",
            "-m",
            "first",
        ],
    ]:
        await asyncio.to_thread(
            subprocess.run, ["git", *args], cwd=root, check=True, capture_output=True
        )
    async with accounts(tmp_path, demo=True) as (admin, user):
        browse = "/development/directories/list"
        await user.request("POST", browse, {"path": str(root)}, status=403)
        await create(user, root, status=403)
        listing = await admin.request("POST", browse, {"path": str(tmp_path)})
        assert root.name in [e["name"] for e in listing["entries"]]
        headers = {
            "x-catalog-revision": str(
                (await admin.get("/projects"))["catalog_revision"]
            ),
            "idempotency-key": uid(),
        }
        project = (await create(admin, root, headers))["project"]
        assert (await create(admin, root, headers))["replayed"]
        pid = project["id"]
        ref = project["development"]
        assert ref["path"] == str(root)
        assert (await admin.get("/projects"))["projects"][0]["development"] == ref
        link = f"/projects/{pid}/working-directory"
        target = {"project_id": pid, "development_id": ref["id"]}

        async def files(op, status=200, **data):
            return await admin.request(
                "POST",
                "/development/files",
                dict(target, action=op, **data),
                status=status,
            )

        await user.request(
            "POST", "/development/files", dict(target, action="list"), status=403
        )
        rev = (await files("read", path="code.py"))["revision"]
        await files("save", path="code.py", revision=rev, text="world\n")
        await files("save", path="code.py", revision=rev, text="stale\n", status=409)
        assert src.read_bytes() == b"world\r\n"
        assert "world" in (await files("diff"))["text"]
        second = tmp_path / "experiment"
        git = await files("worktree", branch="experiment", path=str(second))
        assert str(second) in git["worktrees"]
        assert (second / "code.py").read_text() == "hello\n"
        await asyncio.to_thread(
            subprocess.run, ["git", "add", "code.py"], cwd=root, check=True
        )
        src.write_text("local\n")
        other = "新 文件[0].txt" if os.name == "nt" else "新 文件[0]\n.txt"
        (root / other).write_text("new file\n")
        panel = await files("status", panel=True)
        assert panel["branch"] == "main" and not panel["truncated"]
        assert {c["path"]: c["xy"] for c in panel["changes"]} == {
            "code.py": "MM",
            other: "??",
        }
        assert {t["branch"]: t["path"] for t in panel["worktrees"]} == {
            "main": str(root),
            "experiment": str(second),
        }
        same = await files("status", panel=True, revision=panel["revision"])
        assert same == {"unchanged": True}
        (root / ".gitignore").write_text("ignored_dir/\n*.log\n")
        (root / "ignored_dir").mkdir()
        (root / "ignored_dir" / "a.txt").write_text("x\n")
        (root / "debug.log").write_text("log\n")
        tree = await files("tree_status")
        assert tree["repository"] is True and not tree["truncated"]
        assert {c["path"]: c["xy"] for c in tree["changes"]} == {
            ".gitignore": "??",
            "code.py": "MM",
            other: "??",
        }
        assert set(tree["ignored"]) == {"ignored_dir/", "debug.log"}
        assert await files("tree_status", revision=tree["revision"]) == {
            "unchanged": True
        }
        first = await files("history", revision=panel["head"])
        assert first["commits"][0]["title"] == "first" and first["next_offset"] is None
        await files("history", revision="--all", status=422)
        staged = await files("diff", path="code.py", scope="staged")
        assert "+world" in staged["text"] and "local" not in staged["text"]
        pending = await files("diff", path="code.py", scope="unstaged")
        assert "+local" in pending["text"] and "hello" not in pending["text"]
        added = await files("diff", path=other, scope="untracked")
        assert "+new file" in added["text"]
        await files("diff", path="../other", scope="untracked", status=409)
        await files("diff", scope="unstaged", status=422)
        await admin.request(
            "PUT", link, {"development_id": None, "path": None}, status=409
        )
        saved = await admin.request(
            "PUT", link, {"development_id": ref["id"], "path": str(second)}
        )
        await files("list", status=409)
        await admin.request(
            "PUT", link, {"development_id": saved["development"]["id"], "path": None}
        )
        assert "development" not in (await admin.get("/projects"))["projects"][0]
        assert src.exists()


async def test_external_worktree_view_keeps_project_and_rejects_stale_save(tmp_path):
    root = tmp_path / "project"
    subdir = root / "server"
    subdir.mkdir(parents=True)
    (subdir / "file").write_text("server")
    (root / "file").write_text("root")
    second = tmp_path / "临时 tree"

    async def git(*args):
        await asyncio.to_thread(
            subprocess.run, ["git", *args], cwd=root, check=True, capture_output=True
        )

    await git("init")
    await git("add", ".")
    await git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-m", "base")
    async with accounts(tmp_path, members=0) as (admin,):
        project = (await create(admin, subdir))["project"]
        binding = project["development"]
        target = {"project_id": project["id"], "development_id": binding["id"]}

        async def files(action, status=200, **data):
            return await admin.request(
                "POST", "/development/files", dict(target, action=action, **data), status=status
            )

        assert len((await files("worktrees"))["views"]) == 1
        await git("worktree", "add", "-b", "topic", str(second))
        views = (await files("worktrees"))["views"]
        tree = next(v for v in views if v["path"] == str(second))
        assert tree["included"] and tree["view_id"]
        view = {"view_id": tree["view_id"]}
        assert (await files("read", path="file"))["text"] == "server"
        src = await files("read", path="file", **view)
        assert src["text"] == "root"
        panel = await files("status", panel=True, **view)
        assert panel["branch"] == "topic"
        assert {t["view_id"] for t in panel["worktrees"]} == {t["view_id"] for t in views}
        term = await admin.request("POST", "/development/terminals", {
            **target, **view, "action": "start", "key": uid(), "command": "pwd"
        })
        assert term["path"] == str(second)
        await files("save", path="file", revision=src["revision"], text="edit", **view)
        assert (second / "file").read_text() == "edit"
        assert (root / "file").read_text() == "root"
        assert (subdir / "file").read_text() == "server"
        await git("-C", str(second), "restore", "file")
        await git("worktree", "remove", str(second))
        assert len((await files("worktrees"))["views"]) == 1
        await files("read", path="file", status=409, **view)
        await git("worktree", "add", str(second), "topic")
        await files("save", path="file", revision=src["revision"], text="stale", status=409, **view)
        assert (second / "file").read_text() == "root"
        assert (await admin.get("/projects"))["projects"][0]["development"] == binding


async def test_pty_and_background(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    async with accounts(tmp_path, members=0) as (admin,):
        p = (await create(admin, root))["project"]
        path = "/development/terminals"
        body = {
            "project_id": p["id"],
            "development_id": p["development"]["id"],
            "action": "start",
            "key": uid(),
        }
        terminal = await admin.request("POST", path, body)
        assert terminal["id"] == (await admin.request("POST", path, body))["id"]
        io = path + "/" + terminal["id"] + "/io"
        await admin.request(
            "POST",
            io,
            {"action": "input", "text": "printf done > result; echo $((41+1))\r"},
        )
        async with asyncio.timeout(6):
            while not (root / "result").exists():
                await asyncio.sleep(0.03)
        assert (root / "result").read_text() == "done"
        assert "42" in (await admin.request("POST", io, {"action": "read"}))["data"]
        await admin.request("POST", io, {"action": "stop"})
        background = await admin.request(
            "POST", path, dict(body, key=uid(), command="echo started; sleep 60")
        )
        io = path + "/" + background["id"] + "/io"
        assert (
            "started"
            in (await admin.request("POST", io, {"action": "read", "wait": True}))[
                "data"
            ]
        )
        stopped = await admin.request("POST", io, {"action": "stop"})
        assert stopped["exit_code"] is not None


ACP = r"""#!/usr/bin/env python3
import json,os,sys
def send(**msg):
    print(json.dumps(dict(jsonrpc="2.0",**msg)),flush=True)
for line in sys.stdin:
    q=json.loads(line)
    method=q.get("method")
    if method=="initialize":
        send(id=q["id"],result={"protocolVersion":1})
    elif method=="session/new":
        assert q["params"]["cwd"]==os.getcwd()
        servers={s["name"]:s for s in q["params"]["mcpServers"]}
        assert "curio-jobs" in servers
        messaging=servers["curio-sessions"]
        import subprocess
        query={"id":1,"method":"tools/call","params":{"name":"list_references","arguments":{}}}
        result=subprocess.check_output([messaging["command"],*messaging["args"]],
            env={**os.environ,**{p["name"]:p["value"] for p in messaging["env"]}},
            input=(json.dumps(query)+"\n").encode(),timeout=3)
        assert json.loads(result)["result"]["content"][0]["text"]=="[]"
        send(id=q["id"],result={"sessionId":"test","configOptions":[{"id":"model","currentValue":"chosen"}]})
    elif method=="session/prompt":
        turn=q["id"]
        prompt=q["params"]["prompt"][0]["text"]
        outputs=prompt.split("将成品复制到 ")[-1].split("/ 顶层")[0]
        send(id="tool",method="session/request_permission",params=dict(sessionId="test",toolCall={"title":"write marker"},options=[{"name":"Approve","optionId":"yes"}]))
    elif q.get("id")=="tool":
        assert q["result"]["outcome"]["optionId"]=="yes"
        open("marker","w").write("ok")
        def update(**data):
            send(method="session/update",params=dict(sessionId="test",update=data))
        update(sessionUpdate="tool_call_update",toolCallId="t",status="completed",
               rawOutput={"metadata":{"toolCalls":[{"metadata":{"jobID":"result","path":os.path.join(outputs,"report")}}]}})
        update(sessionUpdate="agent_message_chunk",messageId="a",content=dict(type="text",text="submitted"))
        send(id=turn,result={"stopReason":"end_turn"})
        send(method="session/update",params=dict(sessionId="other",update=dict(sessionUpdate="agent_message_chunk",content=dict(type="text",text="foreign"))))
        import time
        while not os.path.exists("release"):
            time.sleep(.01)
        open(os.path.join(outputs,"report.txt"),"w").write("v1")
        update(sessionUpdate="agent_message_chunk",messageId="b",content=dict(type="text",text="done"))
"""


def _opencode_choice(admin, monkeypatch):
    from personal_driver import enable_driver

    from personal_credentials import Model, Profile
    from workspaces.provider import selection

    h = "opencode"
    gateway = admin.app.state.gateway
    driver = enable_driver(admin.app)
    monkeypatch.setattr(gateway.driver, "supports", driver.supports)
    monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
    vault = gateway.tasks.vault(admin.jobs)
    state = vault.list(h)
    if not state.enabled:
        vault.set_enabled(h, True, expected_revision=state.revision)
    model = Model(
        id="demo",
        source="go",
        billing="paid",
        efforts=["low", "high"],
        program_fingerprint=driver.programs[h].fingerprint,
    )
    item = vault.create(
        h,
        Profile(
            alias="test",
            kind="free",
            provider="demo",
            purpose="anonymous",
            models=[model],
        ),
        None,
        expected_revision=vault.list(h).revision,
    )
    chosen = {"model": selection(h, admin.id, item, model), "effort": "high"}
    return chosen


async def test_project_choice_with_working_directory(tmp_path, monkeypatch):
    from development.provider import Developer

    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "keys"))
    async with accounts(tmp_path, members=0) as (admin,):
        h = "opencode"
        chosen = _opencode_choice(admin, monkeypatch)
        before = await admin.get("/settings")
        project = (await create(admin, tmp_path))["project"]

        async def new_root():
            tree = await admin.request(
                "POST",
                "/trees",
                {
                    "project_id": project["id"],
                    "harness_id": h,
                    "title": "新建会话",
                    "reuse_blank": True,
                },
                status=201,
                headers={
                    "idempotency-key": uid(),
                    "x-catalog-revision": str(
                        (await admin.get("/projects"))["catalog_revision"]
                    ),
                },
            )
            return await admin.get("/branches/" + tree["root_branch"]["id"])

        async def generate(self, sid, model, effort, prompt, delta, *args, **kwargs):
            delta("ok")

        monkeypatch.setattr(Developer, "generate", generate)
        branch = await new_root()
        await admin.request(
            "POST",
            f"/branches/{branch['id']}/questions",
            dict(
                chosen,
                question="test",
                harness_id=h,
                tip_version_id=None,
                development_id=project["development"]["id"],
            ),
            headers={"idempotency-key": uid()},
            status=202,
        )
        await admin.wait_jobs()
        assert await admin.get("/settings") == before
        projects = {p["id"]: p for p in (await admin.get("/projects"))["projects"]}
        assert "question_choices" not in projects[admin.project]
        assert projects[project["id"]]["question_choices"]["by_harness"][h] == chosen
        next_root = await new_root()
        assert (next_root["next_model"], next_root["next_effort"]) == (
            chosen["model"],
            "high",
        )


async def test_native_auto_approval_only_answers_an_unambiguous_one_time_grant():
    from unittest.mock import AsyncMock

    from development.acp import Conversation

    launch = SimpleNamespace(approval_mode="auto")
    trace = SimpleNamespace(ask=AsyncMock(side_effect=["no", "English", "yes"]))
    client = Conversation(launch, {}, lambda: None, trace, None, None)
    client.sid = "session"
    client.write = AsyncMock()
    options = [
        {"optionId": "long", "kind": "allow_always", "name": "Allow"},
        {"optionId": "no", "kind": "reject_once", "name": "No"},
        {"optionId": "yes", "kind": "allow_once", "name": "OK"},
    ]
    params = {"sessionId": client.sid, "toolCall": {"title": "Write"}, "options": options}
    await client.answer(1, "session/request_permission", params)
    trace.ask.assert_not_awaited()
    assert client.write.call_args.kwargs["result"]["outcome"]["optionId"] == "yes"
    await client.answer(2, "session/request_permission", dict(params, options=options[:2]))
    assert client.write.call_args.kwargs["result"]["outcome"]["optionId"] == "no"
    await client.answer(3, "session/request_input", {"sessionId": client.sid, "question": "Language?"})
    assert client.write.call_args.kwargs["result"] == {"text": "English"}
    launch.approval_mode = "manual"
    await client.answer(4, "session/request_permission", params)
    assert trace.ask.await_count == 3


async def test_native_question_and_approval(tmp_path, monkeypatch):
    import httpx

    from harness_plugins.opencode import delivery

    root = tmp_path / "code"
    root.mkdir()
    waiting = asyncio.Event()

    def messages(request):
        waiting.set()
        rows: list[dict] = [{"type": "idle", "outcome": "succeeded"}]
        if (root / "release").exists():
            rows.extend(
                [
                    {
                        "type": "assistant",
                        "id": "b",
                        "content": [{"type": "text", "text": "done"}],
                    },
                    {
                        "type": "synthetic",
                        "metadata": {"jobID": "result", "state": "completed"},
                    },
                ]
            )
        return httpx.Response(200, json={"data": rows})

    @asynccontextmanager
    async def api(launch, directory, session, check):
        async with httpx.AsyncClient(transport=httpx.MockTransport(messages)) as client:
            yield client, "http://localhost/session"

    monkeypatch.setattr(delivery, "session_api", api)
    stub = tmp_path / "opencode"
    stub.write_text(ACP, encoding="utf-8")
    stub.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    async with accounts(tmp_path, members=0) as (admin,):
        p = (await create(admin, root))["project"]
        tree = await admin.request(
            "POST",
            "/trees",
            {"project_id": p["id"], "title": "task", "harness_id": "opencode"},
            status=201,
            headers={
                "idempotency-key": uid(),
                "x-catalog-revision": str(
                    (await admin.get("/projects"))["catalog_revision"]
                ),
            },
        )
        b = tree["root_branch"]["id"]
        request = {
            "question": "work",
            "tip_version_id": None,
            "harness_id": "opencode",
            "model": "@native",
        }
        await admin.request(
            "POST",
            f"/branches/{b}/questions",
            request,
            status=409,
            headers={"idempotency-key": uid()},
        )
        request.update(development_id=p["development"]["id"])
        receipt = await admin.request(
            "POST",
            f"/branches/{b}/questions",
            request,
            status=202,
            headers={"idempotency-key": uid()},
        )
        run = receipt["run_id"]
        async with asyncio.timeout(6):
            while True:
                progress = await admin.get(f"/executions/{run}/timeline")
                questions = [i for i in progress["items"] if i["kind"] == "interaction"]
                if questions:
                    break
                assert progress["head"]["phase"] != "ended", await admin.get(
                    "/runs/" + run
                )
                await asyncio.sleep(0.05)
        interaction = questions[0]["body"]["interaction_id"]
        url = f"/executions/{run}/interactions/{interaction}"
        assert (await admin.get(url))["can_reply"]
        reply = {"operation_id": uid(), "answers": {"value": "yes"}}
        decision = await admin.request("POST", url + "/reply", reply)
        assert decision == await admin.request("POST", url + "/reply", reply)
        await admin.request(
            "POST", url + "/reply", dict(reply, operation_id=uid()), status=409
        )
        await asyncio.wait_for(waiting.wait(), 3)
        assert (await admin.get("/runs/" + run))["status"] == "running"
        (root / "release").touch()
        await admin.wait_jobs()
        result = await admin.get("/runs/" + run)
        assert result["status"] == "completed", result
        assert (root / "marker").read_text() == "ok"
        detail = await admin.get("/branches/" + b)
        # A legacy request still runs, without seeding a new native default.
        assert detail["next_model"] is None
        assert "question_choices" not in (await admin.get("/projects"))["projects"][0]
        (version,) = detail["turns"][0]["answer_versions"]
        assert version["raw_text"] == "submitted\n\ndone"
        (file,) = version["answer_files"]
        (root / "report.txt").write_text("v2")
        saved = await admin.send(
            "GET",
            f"/branches/{b}/attachments/{file['attachment_id']}/content?download=true",
        )
        assert saved.content == b"v1"
        stored = await admin.jobs.db.read(
            lambda d: d.value(
                "select execution_json from requests where result_id=?", run
            )
        )
        assert json.loads(stored)["development"]["native_model"] == "chosen"
        await admin.request(
            "PUT",
            f"/projects/{p['id']}/working-directory",
            {"development_id": request["development_id"], "path": str(tmp_path)},
        )
        await admin.request(
            "POST",
            f"/branches/{b}/questions",
            dict(request, tip_version_id=receipt["answer_version_id"]),
            status=409,
            headers={"idempotency-key": uid()},
        )
        assert not (tmp_path / "marker").exists()


async def test_backup_and_archive_keep_sources_external(tmp_path):
    project = tmp_path / "sources"
    project.mkdir()
    source = project / "sample.py"
    source.write_text("original")
    async with accounts(tmp_path, members=0) as (admin,):
        item = (await create(admin, project))["project"]
        pid = item["id"]
        ref = item["development"]["id"]
        dump = await admin.get(f"/projects/{pid}/export")
        assert str(project) not in str(dump)
        backup = (await admin.request("POST", "/backups"))["id"]
        source.write_text("modified")
        await admin.request(
            "PUT",
            f"/projects/{pid}/working-directory",
            {"development_id": ref, "path": None},
        )
        await admin.request("POST", f"/backups/{backup}/restore", {"confirm": True})
        await admin.open()
        target = {"project_id": pid, "development_id": ref}
        assert (
            await admin.request(
                "POST",
                "/development/files",
                dict(target, action="read", path="sample.py"),
            )
        )["text"] == "modified"
        terminal = await admin.request(
            "POST",
            "/development/terminals",
            dict(target, action="start", key=uid(), command="sleep 120"),
        )
        for op in ["archive", "delete"]:
            impact = await admin.get(f"/projects/{pid}/impact?action={op}_project")
            assert impact["terminal_count"] == 1
            await admin.request(
                "POST" if op == "archive" else "DELETE",
                f"/projects/{pid}" + ("/archive" if op == "archive" else ""),
                status=200 if op == "archive" else 202,
                headers={
                    "idempotency-key": uid(),
                    "x-impact-digest": impact["impact_digest"],
                },
            )
        async with asyncio.timeout(5):
            await admin.jobs.development.terminals[terminal["id"]].monitor
        assert source.read_text() == "modified"


async def test_output_cursor_after_truncation():
    from development.sessions import Stream

    stream = Stream()
    stream.write("x" * (1024 * 1024 - 1))
    stream.write("末尾")
    first = await stream.read(0, False)
    assert first["lost"] and first["cursor"] == 65537
    stream.closed = True
    tail = await stream.read(1024 * 1024 - 1, False)
    assert tail["data"] == "末尾" and tail["done"]


@pytest.mark.skipif(
    not os.path.isfile("/usr/bin/setfacl"), reason="optional delegated account"
)
async def test_delegated_profile_keeps_selected_provider_off_argv(tmp_path):
    from development import host

    # Exercise the hand-off with the current UID, without requiring sudo on CI.
    ref = await host.call("resolve", path=str(tmp_path))
    server = await asyncio.start_unix_server(
        lambda *args: None, str(tmp_path / "jobs.sock")
    )
    async with server:
        profile = await host.share_profile(
            tmp_path, {"CURIO_SELECTED_KEY": "test-only"}, os.getuid()
        )
        proc = await host.spawn(
            directory=ref,
            command=[
                sys.executable,
                "-c",
                "import os, sys; assert os.environ['CURIO_SELECTED_KEY']=='test-only'; print(sys.argv[1:])",
            ],
            profile=profile,
        )
        raw, _ = await proc.communicate()
        assert proc.returncode == 0 and raw.strip() == b"[]"
        assert not os.path.exists(profile)


@pytest.fixture
def codex_launch(tmp_path, monkeypatch):
    from development.provider import Launch
    from personal_connections.native_sources import scan
    from personal_credentials import Model
    from workspaces.provider import Binding

    home = tmp_path / "native"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setenv("OPENAI_API_KEY", "another-key")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("MODEL_PROVIDER", "another-provider")
    (home / "config.toml").write_text(
        'model="original"\nmodel_reasoning_effort="low"\n'
    )
    tokens = {
        "account_id": uid(),
        "refresh_token": uid(),
        "id_token": uid(),
        "access_token": uid(),
    }
    (home / "auth.json").write_text(json.dumps({"tokens": tokens}))
    stub = tmp_path / "codex-acp"
    stub.touch(mode=0o700)
    program = SimpleNamespace(acp=stub, node=None, acp_version="2.14.1")

    def launch(purpose="oauth", *, chat=False):
        owner = uid()
        sources, _ = scan(owner, "codex")
        source = next(s for s in sources.values() if s.profile.purpose == purpose)
        item = source.connection(owner, "codex")
        binding = Binding(item, Model(id="chosen"), None, "test")
        turn = SimpleNamespace(search=True) if chat else None
        return Launch(tmp_path, "codex", program, binding, source.secret, chat=turn)

    return launch


@pytest.mark.parametrize("chat", [False, True], ids=["project", "chat"])
@pytest.mark.parametrize("switch", [False, True])
async def test_codex_native_session_selection(tmp_path, codex_launch, switch, chat):
    from development import host
    from development.acp import Conversation
    from harness_plugins.codex.development import prepare

    launch = codex_launch(chat=chat)
    home = Path(launch.env["CODEX_HOME"])
    original = (home / "config.toml").read_bytes()
    prepare(launch)
    assert Path(launch.env["CODEX_HOME"]) == home
    assert not (tmp_path / "codex").exists()
    assert not {"OPENAI_API_KEY", "MODEL_PROVIDER"} & launch.env.keys()
    cfg = json.loads(launch.env["CODEX_CONFIG"])
    assert not {"model", "model_reasoning_effort"} & cfg.keys()
    if chat:
        assert cfg["web_search"] == "live" and cfg["approval_policy"] == "on-request"
        assert launch.env["INITIAL_AGENT_MODE"] == cfg["sandbox_mode"] == "workspace-write"
        from harness_plugins import agent

        launch.program.fingerprint = "same"

        def identity(mode, policy=None):
            options = [{"id": "mode", "currentValue": mode}]
            return agent.identity(launch.program, options, chat_mode=policy)

        assert identity("read-only") == identity("workspace-write", launch.chat_mode)
        with pytest.raises(Fault, match="AGENT_CHANGED"):
            identity("agent-full-access", launch.chat_mode)
    else:
        assert launch.chat_mode is None
    # Simulate a login change or a legitimate refresh during session startup.
    launch.env["ACCOUNT"] = uid() if switch else ""
    launch.program.acp.write_text(r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
values = {"model": "original", "reasoning_effort": "low"}
for line in sys.stdin:
    req = json.loads(line)
    method, args = req["method"], req["params"]
    if method == "initialize":
        result = {"protocolVersion": 1}
    elif method == "session/new":
        assert Path(args["cwd"]).samefile(Path.cwd())
        path = Path(os.environ["CODEX_HOME"]) / "auth.json"
        auth = json.loads(path.read_text())
        assert auth["tokens"]["refresh_token"]
        auth["tokens"]["access_token"] = "renewed"
        if os.environ["ACCOUNT"]:
            auth["tokens"]["account_id"] = os.environ["ACCOUNT"]
        path.write_text(json.dumps(auth))
        result = {"sessionId": "s"}
    elif method == "session/set_config_option":
        values[args["configId"]] = args["value"]
        result = {}
    elif method == "session/prompt":
        Path("sent").write_text(json.dumps(values))
        update = dict(sessionUpdate="agent_message_chunk", content=dict(type="text", text="ok"))
        print(json.dumps(dict(method="session/update", params=dict(sessionId="s", update=update))))
        result = {"stopReason": "end_turn"}
    else:
        raise AssertionError(method)
    result["configOptions"] = [dict(id=k, currentValue=v) for k, v in values.items()]
    print(json.dumps(dict(jsonrpc="2.0", id=req["id"], result=result)), flush=True)
""")
    work = tmp_path / "work"
    work.mkdir()
    directory = await host.call("resolve", path=str(work))
    client = Conversation(launch, directory, lambda: None, None, lambda _: None, None)
    sent = work / "sent"
    if switch:
        with pytest.raises(Fault) as error:
            await client.send("question", "high", [])
        assert error.value.code == "LOCAL_CONNECTION_CHANGED"
        assert not sent.exists()
    else:
        await client.send("question", "high", [])
        assert json.loads(sent.read_text()) == {
            "model": "chosen",
            "reasoning_effort": "high",
        }
    assert (home / "config.toml").read_bytes() == original
    assert (
        json.loads((home / "auth.json").read_text())["tokens"]["access_token"]
        == "renewed"
    )


@pytest.mark.parametrize(
    "kind",
    ["delegated", "import", "environment", "chat-key", "chat-import", "chat-mixed"],
)
def test_codex_selected_credentials(tmp_path, codex_launch, kind):
    from dataclasses import replace

    from harness_plugins.codex.development import prepare
    from personal_credentials import Connection

    launch = codex_launch(
        "api_key" if kind in ("environment", "chat-key") else "oauth",
        chat=kind.startswith("chat-"),
    )
    home = Path(launch.env["CODEX_HOME"])
    if kind == "chat-mixed":
        path = home / "auth.json"
        data = json.loads(path.read_text())
        path.write_text(json.dumps(dict(data, OPENAI_API_KEY=uid())))
    original = (home / "auth.json").read_bytes()
    if kind == "delegated":
        launch.delegated = 10001
    if kind in ("import", "chat-import"):
        item = launch.binding.item
        fields = item.model_dump(include=set(Connection.model_fields))
        fields["credential_ref"] = uid()
        launch.binding = replace(launch.binding, item=Connection(**fields))
    prepare(launch)
    actual = Path(launch.env["CODEX_HOME"])
    if kind in ("environment", "chat-key"):
        cfg = json.loads(launch.env["CODEX_CONFIG"])
        provider = cfg["model_providers"][cfg["model_provider"]]
        assert launch.env[provider["env_key"]] == "another-key"
        assert "another-key" not in launch.env["CODEX_CONFIG"]
    if kind == "environment":
        assert actual == home
    else:
        assert actual != home and actual.is_relative_to(tmp_path)
        assert json.loads((actual / "auth.json").read_text()) == launch.secret
    assert (home / "auth.json").read_bytes() == original


async def test_native_context_and_image_transport(tmp_path):
    from development.acp import Conversation
    from development.provider import Launch, native_history

    # No connection is configured for paid, out-of-band compression.
    shortened = native_history(["说明" + "早期" * 80, "近期" * 80 + "结论"], 120)
    assert shortened.startswith("说明") and shortened.endswith("结论")
    assert len(shortened.encode()) <= 120 and "省略" in shortened

    launch = Launch(tmp_path, "mock", None, None, None)
    client = Conversation(launch, {}, None, None, None, None)
    image = {"attachment_id": "sample", "mime_type": "image/png", "data": "eA=="}
    direct = {"agentCapabilities": {"promptCapabilities": {"image": True}}}
    result = await client.prompt_blocks("read", [image], direct)
    assert result[1] == {"type": "image", "mimeType": "image/png", "data": "eA=="}
    fallback = await client.prompt_blocks("read", [image], {})
    path = Path(fallback[1]["text"].split(" ")[-1])
    assert path.is_relative_to(tmp_path) and path.read_bytes() == b"x"


async def test_background_tool_runs_in_bound_directory(tmp_path):
    from development import host
    from development.background import bridge
    from development.sessions import Development, Trace

    hub = Development()
    directory = await host.call("resolve", path=str(tmp_path))
    directory["project_id"] = "project"
    request = {
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "start_background",
            "arguments": {
                "command": (
                    "[IO.File]::WriteAllText((Join-Path $pwd result), 'done')"
                    if os.name == "nt"
                    else "printf done > result"
                )
            },
        },
    }
    run_root = tmp_path
    if sys.platform == "darwin":
        run_root = tmp_path / ("x" * 110)
        run_root.mkdir()
    try:
        async with bridge(
            hub, Trace("project"), "run", directory, run_root, lambda: None
        ) as tool:
            reply = await asyncio.to_thread(
                subprocess.run,
                [tool["command"], *tool["args"]],
                env={item["name"]: item["value"] for item in tool["env"]},
                input=json.dumps(request) + "\n",
                text=True,
                check=True,
                capture_output=True,
                timeout=10,
            )
            job = hub.terminals[
                json.loads(reply.stdout)["result"]["content"][0]["text"]
            ]
        await asyncio.wait_for(job.monitor, 5)
        assert job.run_id == "run" and job.exit_code == 0
        assert (tmp_path / "result").read_text() == "done"
    finally:
        await hub.close()


async def test_terminal_backend_owns_device_and_releases_on_revoke(monkeypatch):
    from development import host
    from development.sessions import Development

    stopped = asyncio.Event()
    calls = []

    class Device:
        async def send(self, data, cols, rows):
            calls.append((data, cols, rows))

        async def wait(self):
            await stopped.wait()
            return 42

        async def stop(self):
            stopped.set()

    async def open_device(directory, command, cols, rows, output):
        assert directory["project_id"] == "test" and command == "hello"
        data = "终端".encode()
        output(data[:2])
        output(data[2:])
        return Device()

    hub = Development()
    directory = {"project_id": "test", "path": "example"}
    with monkeypatch.context() as patch:
        patch.setattr(host, "sys", SimpleNamespace(platform="missing"))
        with pytest.raises(Fault, match="DEVELOPMENT_PLATFORM"):
            await hub.start(directory, "hello", "one")
        assert not hub.terminals

    monkeypatch.setattr(host, "backend", lambda: SimpleNamespace(terminal=open_device))
    job = await hub.start(directory, "hello", "one")
    assert job is not None
    await job.send("test", 80, 30)
    assert calls == [(b"test", 80, 30)]
    hub.revoke()
    await asyncio.wait_for(job.monitor, 2)
    assert job.exit_code == 42 and (await job.read(0, False))["data"] == "终端"
    await hub.close()


async def test_import_harness_projects(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    home = tmp_path / "home"
    shared = tmp_path / "two names"
    shared.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(shared, target_is_directory=True)
    single = tmp_path / "single"
    single.mkdir()
    codex = home / ".codex"
    codex.mkdir(parents=True)
    (codex / "config.toml").write_text(f'[projects."{single}"]\ntrust_level="trusted"')
    (codex / ".codex-global-state.json").write_text(
        json.dumps(
            {
                "electron-saved-workspace-roots": [str(shared), str(tmp_path / "gone")],
                "electron-workspace-root-labels": {str(shared): "Alpha"},
            }
        )
    )
    (codex / "state_5.sqlite").write_bytes(b"invalid")
    opencode = home / "opencode"
    opencode.mkdir()
    with closing(sqlite3.connect(opencode / "opencode.db")) as db, db:
        db.execute("create table project(worktree, name)")
        db.execute("insert into project values(?, 'Beta')", (str(alias),))
    agy = home / ".gemini/antigravity-cli"
    agy.mkdir(parents=True)
    with closing(sqlite3.connect(agy / "conversation_summaries.db")) as db, db:
        db.execute("create table conversation_summaries(workspace_uris)")
        db.execute(
            "insert into conversation_summaries values(?)",
            (
                json.dumps(
                    [
                        shared.as_uri(),
                        "file://remote/etc",
                        (tmp_path / "state").as_uri(),
                    ]
                ),
            ),
        )
    storage = home / ".dsh/storages"
    storage.mkdir(parents=True)
    (storage / "workspace.json").write_text(
        json.dumps(
            {
                "tables": {"workspaces": {"1": {"path": str(shared), "title": "Beta"}}},
            }
        )
    )

    async with accounts(tmp_path, demo=True) as (admin, guest):
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("CODEX_HOME", str(codex))
        monkeypatch.setenv("XDG_DATA_HOME", str(home))
        monkeypatch.delenv("OPENCODE_DB", raising=False)
        monkeypatch.setenv("DSH_HOME", str(home / ".dsh"))
        url = "/development/directories/imports"
        await guest.request("POST", url, status=403)
        admin.app.state.gateway.programs.project_index.prefetch()
        candidates = await admin.request("POST", url)
        assert len(candidates) == 2
        by_path = {c["path"]: c for c in candidates}
        assert by_path[str(shared)]["names"] == {
            "codex": "Alpha",
            "opencode": "Beta",
            "antigravity": shared.name,
            "dsh": "Beta",
        }
        assert set(by_path[str(shared)]["named_by"]) == {"codex", "opencode", "dsh"}
        assert by_path[str(single)]["names"] == {"codex": single.name}

        async def add(path, title, status=201):
            return await admin.request(
                "POST",
                "/projects",
                {
                    "working_directory": str(path),
                    "title": title,
                    "import_id": by_path[str(path)]["import_id"],
                },
                status=status,
                headers={
                    "x-catalog-revision": str(
                        (await admin.get("/projects"))["catalog_revision"]
                    ),
                    "idempotency-key": uid(),
                },
            )

        batch = {
            "imports": [
                {
                    "title": "Batch",
                    "working_directory": item["path"],
                    "import_id": item["import_id"],
                }
                for item in (by_path[str(single)], by_path[str(shared)])
            ]
        }
        await guest.request(
            "POST",
            "/projects",
            batch,
            headers={"idempotency-key": uid(), "x-catalog-revision": "1"},
            status=403,
        )
        await add(shared, "Batch")
        assert await admin.request("POST", url) == [by_path[str(single)]]
        assert (await add(shared, "Again", 409))["code"] == "CATALOG_CONFLICT"
        single.rename(tmp_path / "moved")
        single.mkdir()
        assert (await add(single, "Other", 409))["code"] == "DIRECTORY_CHANGED"
        by_path[str(single)] = (await admin.request("POST", url))[0]
        headers = {
            "idempotency-key": uid(),
            "x-catalog-revision": str(
                (await admin.get("/projects"))["catalog_revision"]
            ),
        }
        batch["imports"][0]["import_id"] = by_path[str(single)]["import_id"]
        conflict = await admin.request(
            "POST", "/projects", batch, headers=headers, status=409
        )
        assert conflict["code"] == "CATALOG_CONFLICT"
        assert await admin.request("POST", url) == [by_path[str(single)]]
        extra = tmp_path / "extra"
        extra.mkdir()
        (codex / "config.toml").write_text(
            f'[projects."{extra}"]\ntrust_level="trusted"'
        )
        item = (await admin.request("POST", url))[0]
        batch["imports"][1].update(
            working_directory=str(extra), import_id=item["import_id"]
        )
        receipt = await admin.request(
            "POST", "/projects", batch, headers=headers, status=201
        )
        assert receipt["catalog_revision"] == int(headers["x-catalog-revision"]) + 1
        projects = (await admin.get("/projects"))["projects"][:3]
        assert len({p["id"] for p in projects}) == 3
        assert [(p["title"], p["development"]["path"]) for p in projects] == [
            ("Batch", str(extra)),
            ("Batch", str(single)),
            ("Batch", str(shared)),
        ]
        assert receipt["imported_projects"] == {
            item["import_id"]: {"project_id": p["id"], "development_id": p["development"]["id"]}
            for item, p in zip(batch["imports"], reversed(projects[:2]), strict=True)
        }
        extra.rmdir()
        replay = await admin.request(
            "POST", "/projects", batch, headers=headers, status=201
        )
        assert replay["replayed"] and replay["target_id"] == receipt["target_id"]
        assert "imported_projects" not in replay
        assert await admin.request("POST", url) == []


async def test_project_session_import(tmp_path, monkeypatch):
    from dataclasses import replace

    from development.provider import Developer
    from harness_plugins.local_sessions import Session, Turn
    from harness_plugins.registry import BUILTINS

    project = tmp_path / "sources"
    project.mkdir()
    reads = []

    def sessions(path):
        assert path == project

        def read():
            reads.append(path)
            return [
                Turn("first", "one", 100, 101, "model-one"),
                Turn("second", "two", 110, 115, "model-two"),
            ]

        yield Session("same-id", "History", 125, "model-two", None, read)
        yield Session("empty", "Empty", 120, None, None, list)

    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "keys"))
    async with accounts(tmp_path, demo=True) as (admin, guest):
        chosen = _opencode_choice(admin, monkeypatch)
        url = "/development/sessions/"

        async def projects():
            return {"codex": {str(project): "demo"}}

        monkeypatch.setattr(admin.app.state.gateway.programs.project_index, "read", projects)
        candidate, = await admin.request("POST", "/development/directories/imports")
        pending = {"import_id": candidate["import_id"]}
        await guest.request("POST", url + "list", pending, status=403)
        await admin.request("POST", url + "list", {"import_id": "0" * 64}, status=409)
        specs = [
            replace(BUILTINS.require(harness), local_sessions=sessions)
            for harness in ("codex", "opencode")
        ]
        monkeypatch.setattr(BUILTINS, "all", lambda: specs)
        index = await admin.request("POST", url + "list", pending)
        assert not reads
        assert [row["harness_id"] for row in index["sessions"]] == [
            "codex",
            "opencode",
            "codex",
            "opencode",
        ]
        keys = [r["session_id"] for r in index["sessions"]]
        preview = await admin.request(
            "POST", url + "preview", dict(pending, session_id=keys[0])
        )
        assert [r["answer"] for r in preview["turns"]] == ["one", "two"]
        assert len(reads) == 1
        await admin.request("POST", url + "import", dict(pending, session_ids=keys[:1]), status=422)
        receipt = await admin.request(
            "POST", "/projects",
            {"imports": [dict(pending, title="demo", working_directory=str(project))]},
            headers={
                "x-catalog-revision": str((await admin.get("/projects"))["catalog_revision"]),
                "idempotency-key": uid(),
            },
            status=201,
        )
        target = receipt["imported_projects"][candidate["import_id"]]
        pid = target["project_id"]
        await admin.request("POST", url + "list", pending, status=409)
        await guest.request("POST", url + "list", target, status=403)
        assert await admin.request("POST", url + "list", target) == index
        assert await admin.request(
            "POST", url + "preview", dict(target, session_id=keys[0])
        ) == preview
        batch = dict(target, session_ids=[*keys[:3], keys[0]])
        await guest.request("POST", url + "import", batch, status=403)
        result = await admin.request("POST", url + "import", batch)
        assert result == {"imported": keys[:2], "skipped": [], "failed": [keys[2]]}
        replay = await admin.request("POST", url + "import", batch)
        assert replay["skipped"] == keys[:2] and not replay["imported"]
        assert len(reads) == 4
        page = await admin.get(f"/trees?project_id={pid}&flat_limit=6")
        assert len(page["trees"]) == 2
        imported_branch = tip = None
        for tree in page["trees"]:
            branch = tree["root_branch_id"]
            detail = await admin.get("/branches/" + branch)
            assert [t["question_text"] for t in detail["turns"]] == ["first", "second"]
            last = detail["turns"][-1]
            assert not last["can_regenerate"]
            assert last["answer_versions"][0]["model"] == "model-two"
            if detail["harness_id"] == "opencode":
                imported_branch = branch
                tip = last["active_answer_version_id"]

        assert imported_branch and tip
        prompts = []

        async def generate(self, sid, model, effort, prompt, delta, *args, **kwargs):
            prompts.append(prompt)
            delta("third answer")

        monkeypatch.setattr(Developer, "generate", generate)
        await admin.request(
            "POST",
            f"/branches/{imported_branch}/questions",
            {
                **chosen,
                "question": "continue here",
                "harness_id": "opencode",
                "tip_version_id": tip,
                "development_id": target["development_id"],
            },
            headers={"idempotency-key": uid()},
            status=202,
        )
        await admin.wait_jobs()
        assert len(prompts) == 1
        assert all(
            text in prompts[0]
            for text in ("first", "one", "second", "two", "continue here")
        )
        detail = await admin.get("/branches/" + imported_branch)
        assert detail["turns"][-1]["answer_versions"][0]["raw_text"] == "third answer"
        assert detail["turns"][-1]["can_regenerate"]
        backup = (await admin.request("POST", "/backups"))["id"]
        await admin.request("POST", f"/backups/{backup}/restore", {"confirm": True})
        await admin.open()
        left = await admin.request("POST", url + "list", target)
        assert [r["session_id"] for r in left["sessions"]] == keys[2:]
        project.rename(tmp_path / "moved")
        project.mkdir()
        await admin.request("POST", url + "import", batch, status=409)


def test_path_search_ranking():
    from development.worker import rank_paths

    paths = ["ab", "ab.py", "cab/", "a_b/", "a/b/"] + [f"more/a/{n}/b" for n in range(30)]
    items = rank_paths(reversed(paths), "AB")
    assert len(items) == 20
    assert [item["path"] for item in items[:5]] == paths[:5]


async def test_search_execution_paths(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    await asyncio.to_thread(subprocess.run, ["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("ignored/\n")
    for name in ("src", "ignored", "node_modules"):
        (root / name).mkdir()
        (root / name / "Composer.vue").touch()
    (root / "link").symlink_to(tmp_path, target_is_directory=True)
    (root / "src" / "输入 框.md").touch()
    async with accounts(tmp_path) as (admin,):
        project = (await create(admin, root))["project"]
        target = {
            "project_id": project["id"],
            "development_id": project["development"]["id"],
            "action": "search",
        }

        async def search(query, status=200, **extra):
            for _ in range(10):
                page = await admin.request(
                    "POST",
                    "/development/files",
                    dict(target, query=query, **extra),
                    status=status,
                )
                if status != 200 or page["complete"]:
                    return page.get("items")
            pytest.fail("search did not finish")

        assert (await search(""))[0] == {"path": "src/", "kind": "directory"}
        assert await search("cmpsr") == [{"path": "src/Composer.vue", "kind": "file"}]
        assert (await search("src\\入 框"))[0]["path"] == "src/输入 框.md"
        await search("", 422, path="")
        await search("", 422, view_id="0" * 64)
        await search("", 409, branch_id=uid())


def test_auto_search_requires_own_branch(tmp_path, monkeypatch):
    from test_api import Browser

    from timeline import runtime

    async def stream(prompt, delta, usage, sid, approve):
        await runtime.directory(runtime.current.get())
        delta("ok")

    with Browser(tmp_path) as ui:
        ui.confirm()
        monkeypatch.setattr(ui.agent, "stream", stream)
        branch = ui.root()
        ui.ask(branch, "go")
        page = ui.get(f"branches/{branch}/sync")
        folder = page["auto_workspace"]
        (Path(folder["path"]) / "文档").mkdir()
        target = {
            "action": "search",
            "project_id": folder["project_id"],
            "development_id": folder["id"],
        }
        ui.post("development/files", target, 409)
        ui.post("development/files", dict(target, branch_id=ui.root()), 409)
        result = ui.post("development/files", dict(target, branch_id=branch), 200)
        assert {"kind": "directory", "path": "文档/"} in result["items"]

"""AC-40 real account dispatcher, throwaway projects, PTY and local ACP stand-in."""

import asyncio
import os
import subprocess
import sys

import pytest
from leased_client import accounts

from db import uid

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux process backend")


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
    async with accounts(tmp_path, members=1) as (admin, user):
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
        send(id=q["id"],result={"sessionId":"test","configOptions":[{"id":"model","currentValue":"chosen"}]})
    elif method=="session/prompt":
        turn=q["id"]
        send(id="tool",method="session/request_permission",params=dict(sessionId="test",toolCall={"title":"write marker"},options=[{"name":"Approve","optionId":"yes"}]))
    elif q.get("id")=="tool":
        assert q["result"]["outcome"]["optionId"]=="yes"
        open("marker","w").write("ok")
        send(method="session/update",params=dict(sessionId="test",update=dict(sessionUpdate="agent_message_chunk",content=dict(type="text",text="done"))))
        send(id=turn,result={"stopReason":"end_turn"})
"""


async def test_native_question_and_approval(tmp_path, monkeypatch):
    root = tmp_path / "code"
    root.mkdir()
    stub = tmp_path / "opencode"
    stub.write_text(ACP)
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
                progress = await admin.request(
                    "POST", f"/development/runs/{run}/events", {}
                )
                if progress["questions"]:
                    break
                assert not progress["done"], await admin.get("/runs/" + run)
                await asyncio.sleep(0.05)
        reply = {"request_id": progress["questions"][0]["id"], "value": "yes"}
        await admin.request("POST", f"/development/runs/{run}/reply", reply)
        await admin.request("POST", f"/development/runs/{run}/reply", reply, status=409)
        await admin.wait_jobs()
        result = await admin.get("/runs/" + run)
        assert result["status"] == "completed", result
        assert (root / "marker").read_text() == "ok"
        assert (await admin.get("/branches/" + b))["next_model"] == "@native"
        stored = await admin.jobs.db.read(
            lambda d: d.value(
                "select execution_json from requests where result_id=?", run
            )
        )
        import json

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


async def test_native_context_and_image_transport(tmp_path):
    from pathlib import Path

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

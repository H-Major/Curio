"""MU-03/04/05/06/08. Exercise the real boundary, dispatcher and independent files."""

import asyncio
import re

from account_client import API
from leased_client import accounts

from db import uid
from route_access import SYSTEM, WORKSPACE, Audience


async def test_global_reenable_changes_only_the_acting_admin(tmp_path):
    async with accounts(tmp_path) as (admin, a, b):
        page = "/connection/fake"
        for actor in (admin, a):
            await actor.request(
                "PATCH",
                page + "/activation",
                {"enabled": False},
                headers={"if-match": '"1"'},
            )
        before = [await actor.get(page) for actor in (admin, a, b)]
        path = "/admin/harnesses/fake"
        revision = (await admin.get("/admin/policy"))["revision"]
        off = await admin.request(
            "PATCH", path, {"enabled": False}, headers={"if-match": f'"{revision}"'}
        )
        assert [await actor.get(page) for actor in (admin, a, b)] == before
        await admin.request(
            "PATCH",
            path,
            {"enabled": True},
            headers={"if-match": f'"{revision}"'},
            status=409,
        )
        assert await admin.get(page) == before[0]
        await admin.request(
            "PATCH",
            path,
            {"enabled": True},
            headers={"if-match": f'"{off["revision"]}"'},
        )
        assert (await admin.get("/capabilities"))["harnesses"][0]["available"]
        assert [await actor.get(page) for actor in (a, b)] == before[1:]
        assert not before[1]["enabled"] and before[2]["enabled"]


async def test_owner_admin_are_peers_for_private_content(tmp_path):
    async with accounts(tmp_path) as (admin, a, b):
        one, two = await asyncio.gather(
            a.tree(key="common-tree"), b.tree(key="common-tree")
        )
        assert one != two and a.library != b.library and a.project != b.project
        aa, bb = await asyncio.gather(
            a.submit(one[1], "isolated-one", key="same-submit"),
            b.submit(two[1], "isolated-two", key="same-submit"),
        )
        await asyncio.gather(a.wait_jobs(), b.wait_jobs())
        assert aa["run_id"] != bb["run_id"]
        for owner, other, (tree, branch), run, mine, foreign in (
            (a, b, one, aa, "isolated-one", "isolated-two"),
            (b, a, two, bb, "isolated-two", "isolated-one"),
        ):
            assert (await owner.get("/runs/" + run["run_id"]))["status"] == "completed"
            assert (await owner.submit(branch, mine, key="same-submit")) == run
            draft = await owner.draft(branch)
            upload, attachment = await owner.upload(draft, mine.encode())
            content = (
                f"/branches/{branch}/attachments/{attachment}/content?draft_id={draft}"
            )
            assert (await owner.send("GET", content)).content == mine.encode()
            backup = await owner.request("POST", "/backups")
            data = await owner.send("GET", f"/projects/{owner.project}/export")
            assert (
                data.status_code == 200
                and mine in data.text
                and foreign not in data.text
            )
            assert not list((owner.workspace.cfg.data / "exports").iterdir())
            for reader in (admin, other):
                for url in (
                    f"/trees?project_id={owner.project}",
                    f"/trees?project_id={owner.project}&flat_limit=6&flat_target={branch}",
                    f"/projects/{owner.project}/impact?action=delete_project",
                    f"/projects/{owner.project}/export",
                    f"/trees/{tree}",
                    f"/trees/{tree}/legacy-titles",
                    f"/trees/{tree}/child-drafts",
                    f"/trees/{tree}/impact?action=delete_tree",
                    f"/branches/{branch}",
                    f"/branches/{branch}/sync",
                    f"/branches/{branch}/preview",
                    f"/branches/{branch}/usage",
                    f"/branches/{branch}/drafts",
                    f"/branches/{branch}/attachments",
                    "/runs/" + run["run_id"],
                    "/versions/" + run["answer_version_id"],
                    f"/drafts/{draft}",
                    content,
                ):
                    error = await reader.get(url, status=404)
                    assert error["code"] == "NOT_FOUND" and mine not in str(error)
                for method, url, body in (
                    ("DELETE", upload, {}),
                    ("POST", f"/branches/{branch}/receipt",
                     {"operation": "questions", "close_if_missing": True}),
                    (
                        "POST",
                        f"/branches/{branch}/questions",
                        {"tip_version_id": None, "question": "x"},
                    ),
                    ("POST", f"/backups/{backup['id']}/restore", {"confirm": True}),
                    ("POST", f"/runs/{run['run_id']}/cancel", {"displayed_seq": 0}),
                    ("POST", f"/runs/{run['run_id']}/retry", {}),
                    (
                        "POST",
                        f"/messages/{run['question_message_id']}/regenerate",
                        {"answer_version_id": run["answer_version_id"]},
                    ),
                    (
                        "POST",
                        "/trees",
                        {"project_id": owner.project, "title": "forbidden", "harness_id": "fake"},
                    ),
                    (
                        "PUT",
                        "/projects/order",
                        {"project_ids": [reader.project, owner.project]},
                    ),
                ):
                    error = await reader.request(
                        method,
                        url,
                        body,
                        status=404,
                        headers={
                            "idempotency-key": "same-submit",
                            "x-catalog-revision": "1",
                        },
                    )
                    assert error["code"] == "NOT_FOUND"
                assert (
                    await reader.get(
                        "/projects", headers={"x-library-id": owner.library}, status=409
                    )
                )["code"] == "LIBRARY_CHANGED"
                assert all(
                    x["id"] != backup["id"] for x in await reader.get("/backups")
                )
            assert (await owner.send("GET", content)).content == mine.encode()
            assert (await owner.get("/drafts/" + draft))["uploads"][0][
                "state"
            ] == "ready"
        assert len(await admin.get("/backups")) == 0


async def test_roles_and_library_required_before_payload(tmp_path):
    async with accounts(tmp_path, members=1) as (admin, member):
        for (method, template), rule in (SYSTEM | WORKSPACE).items():
            if rule.audience not in (Audience.ADMIN, Audience.HOST):
                continue
            url = re.sub(r"\{[^{}]+\}", uid(), template.removeprefix(API))
            assert (await member.send(method, url)).status_code == 403, (method, url)
        assert (
            await member.send("GET", "/projects?user_id=" + admin.id)
        ).status_code == 422
        assert (
            await member.send(
                "GET",
                "/projects",
                headers={"x-session-id": admin.view["session"]["id"]},
            )
        ).status_code == 401
        assert (
            await member.send(
                "PATCH",
                "/settings",
                {"search_enabled": False},
                headers={"x-csrf-token": admin.view["csrf_token"]},
            )
        ).status_code == 403
        assert (await member.get("/settings"))["first_use_confirmed"]
        assert (
            await member.send(
                "POST",
                "/trees",
                content=b'{"invalid"',
                headers={"x-library-id": admin.library},
            )
        ).status_code == 409
        library = member.library
        member.library = None
        assert (
            await member.request(
                "PATCH", "/settings", {"search_enabled": False}, status=409
            )
        )["code"] == "LIBRARY_CHANGED"
        assert (await member.get("/settings"))["first_use_confirmed"]
        for (method, template), rule in WORKSPACE.items():
            if method == "WS" or not rule.library:
                continue
            url = re.sub(r"\{[^{}]+\}", uid(), template.removeprefix(API))
            # A role rejection precedes library checks. Exercise those routes
            # with an authorized caller which also omits its library header.
            caller = admin if rule.audience == Audience.ADMIN else member
            original = caller.library
            caller.library = None
            try:
                assert (await caller.request(method, url, status=409))[
                    "code"
                ] == "LIBRARY_CHANGED"
            finally:
                caller.library = original
        member.library = library
        assert (await member.get("/projects"))["catalog_revision"] == 1


async def test_personal_patch_and_global_controls(tmp_path):
    async with accounts(tmp_path, members=1) as (admin, member):
        for actor in (admin, member):
            for disallowed in (
                "codex_path",
                "acp_adapter_path",
                "lan_access_enabled",
                "auth_mode",
                "host_login_available",
                "owner_id",
                "user_id",
            ):
                data = await actor.request(
                    "PATCH",
                    "/settings",
                    {"search_enabled": False, disallowed: "hidden"},
                    status=422,
                )
                assert "hidden" not in str(data)
                assert disallowed not in await actor.get("/settings")
                assert (await actor.get("/settings"))["first_use_confirmed"]
            caps = await actor.get("/capabilities")
            for name in (
                "lan_enabled",
                "lan_urls",
                "host_login_available",
                "auth_mode",
            ):
                assert name not in str(caps)
            assert caps["harnesses"][0]["available"] and caps["harnesses"][0]["models"]
            assert all(
                not item["available"] and not item["models"]
                for item in caps["harnesses"]
                if item["harness_id"] != "fake"
            )
        await member.patch_settings({"response_verbosity": "concise"})
        assert (await admin.get("/settings"))["response_verbosity"] == "balanced"
        page = "/connection/fake"
        state = await member.get(page)
        assert state["enabled"] and not state["connections"]
        version = {"if-match": f'"{state["revision"]}"'}
        changed = await member.request(
            "PATCH", page + "/activation", {"enabled": False}, headers=version
        )
        assert not changed["enabled"] and changed["revision"] == state["revision"] + 1
        await member.request(
            "PATCH",
            page + "/activation",
            {"enabled": True},
            headers=version,
            status=409,
        )
        caps = (await member.get("/capabilities"))["harnesses"][0]
        assert not caps["available"] and caps["reason"] == "PERSONAL_DISABLED"
        assert (await admin.get("/capabilities"))["harnesses"][0]["available"]
        policy = await admin.get("/admin/policy")
        await admin.request(
            "PATCH",
            "/admin/harnesses/fake",
            {"enabled": False},
            headers={"if-match": f'"{policy["revision"]}"'},
        )
        assert not (await admin.get("/capabilities"))["harnesses"][0]["available"]
        await member.request(
            "PATCH",
            page + "/activation",
            {"enabled": True},
            status=403,
            headers={"if-match": f'"{changed["revision"]}"'},
        )

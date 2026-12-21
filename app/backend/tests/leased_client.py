"""Real site, signed-in devices and private requests on one event loop."""

import asyncio
from contextlib import asynccontextmanager

from account_client import API, LOCAL, application
from test_identity_races import devices, initialize, pair

from db import uid
from identity.security import token

COMBO = {"model": "gpt-6-luna", "effort": "low"}


class Actor:
    def __init__(self, app, device):
        self.app = app
        self.device = device
        self.client = device.client
        self.view = device.view
        self.id = self.view["user"]["id"]
        self.library = None

    @property
    def workspace(self):
        return self.app.state.workspaces.registry.slots[self.id].future.result()

    @property
    def jobs(self):
        return self.workspace.app.state.jobs

    @property
    def headers(self):
        result = {
            "origin": LOCAL,
            "x-harness-contract": "2",
            "x-session-id": self.view["session"]["id"],
            "x-csrf-token": self.view["csrf_token"],
        }
        if self.library:
            result["x-library-id"] = self.library
        return result

    async def send(self, method, url, body=None, **options):
        headers = self.headers | options.pop("headers", {})
        if method in ("POST", "PUT", "PATCH") and "content" not in options:
            options["json"] = body or {}
        return await self.client.request(method, API + url, headers=headers, **options)

    async def request(self, method, url, body=None, *, status=200, **options):
        response = await self.send(method, url, body, **options)
        assert response.status_code == status, (
            url,
            response.status_code,
            response.text[:500],
        )
        return response.json() if response.content else {}

    async def get(self, url, **options):
        return await self.request("GET", url, **options)

    async def open(self):
        self.library = None
        current = await self.get("/projects")
        self.library = current["library_id"]
        self.project = current["projects"][0]["id"]
        return self

    async def patch_settings(self, changes):
        current = await self.get("/settings")
        return await self.request(
            "PATCH",
            "/settings",
            changes,
            headers={"if-match": f'"{current["settings_revision"]}"'},
        )

    async def tree(self, title="同名对话", *, key=None):
        current = await self.get("/projects")
        data = await self.request(
            "POST",
            "/trees",
            {"project_id": self.project, "title": title, "harness_id": "fake"},
            status=201,
            headers={
                "idempotency-key": key or uid(),
                "x-catalog-revision": str(current["catalog_revision"]),
            },
        )
        return data["tree"]["id"], data["root_branch"]["id"]

    async def submit(self, branch, text, *, key=None, tip=None, status=202):
        return await self.request(
            "POST",
            f"/branches/{branch}/questions",
            {"question": text, "tip_version_id": tip, "harness_id": "fake", **COMBO},
            status=status,
            headers={"idempotency-key": key or uid()},
        )

    async def wait_jobs(self):
        async with asyncio.timeout(8):
            while self.app.state.gateway.tasks.busy(self.jobs):
                work = [
                    *self.jobs.jobs.values(),
                    *[t for _, t in self.jobs.preparing.values()],
                    *self.jobs.title_tasks.values(),
                    *self.jobs.retiring,
                ]
                if work:
                    await asyncio.wait(work)
                else:
                    await self.app.state.gateway.tasks.drain(self.jobs)
                    await asyncio.sleep(0)

    async def draft(self, branch):
        return (
            await self.request(
                "POST", f"/branches/{branch}/drafts", {"kind": "question"}, status=201
            )
        )["draft_id"]

    async def reserve(self, draft, size, name="private.txt"):
        path = f"/drafts/{draft}/uploads/{uid()}"
        await self.request("PUT", path, {"name": name, "size_bytes": size}, status=201)
        return path

    async def upload(self, draft, data):
        path = await self.reserve(draft, len(data))
        result = await self.request(
            "PUT",
            path + "/content",
            content=data,
            headers={"content-type": "application/octet-stream"},
        )
        return path, result["attachment"]["attachment_id"]


@asynccontextmanager
async def accounts(tmp_path, *, members=2, member_passwords=None, **kwargs):
    assert member_passwords is None or len(member_passwords) == members
    codes = []
    app = application(tmp_path, display_setup=codes.append, **kwargs)
    async with app.router.lifespan_context(app), devices(app, members + 1) as browsers:
        admin = browsers[0]
        await initialize(admin, codes[0])
        actors = []
        for i, device in enumerate(browsers):
            if i:
                secret = member_passwords[i - 1] if member_passwords else token()
                email = f"test{i}@example.test"
                invite = (await admin.invite())["code"]
                response = await device.send(
                    "/auth/register",
                    {"email": email, "invite_code": invite, **pair(secret)},
                )
                assert response.status_code == 201
                assert (await device.login(email, secret)).status_code == 200
            actor = await Actor(app, device).open()
            await actor.request(
                "PATCH",
                "/settings",
                {"confirm_selection": {"harness_id": "fake", **COMBO}},
                headers={"if-match": '"1"'},
            )
            actors.append(actor)
        yield actors

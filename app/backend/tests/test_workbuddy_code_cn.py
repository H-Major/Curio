"""CN desktop SDK contract, using a minimal synthetic SDK and no real credentials."""

import asyncio
import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from account_programs import inventory
from account_programs.models import Program
from acp_proxy import managed
from db import Fault, uid
from harness_plugins.workbuddy_code_cn import account, desktop
from harness_plugins.workbuddy_code_cn.spec import ID, SPEC
from isolation import workbuddy_code_cn as driver
from isolation.turn import Turn
from personal_connections.driver import Operation, Result
from personal_connections.native_sources import scan

VERSION = "5.1.1"


def package(root):
    manifest = desktop.entry(root)
    base = manifest.parent / desktop.GENIE
    sdk = base / "harness" / desktop.SDK
    (sdk / "lib").mkdir(parents=True)
    (sdk / "cli").mkdir()
    manifest.write_text(
        json.dumps(
            {
                "applicationName": "buddycn",
                "urlProtocol": "codebuddycn",
                "genieVersion": VERSION,
            }
        )
    )
    (base / "product.json").write_text(json.dumps(product()))
    (sdk / "package.json").write_text(
        '{"type":"module","name":"@tencent-ai/agent-harness"}'
    )
    (sdk / "cli/server.cjs").write_text("")
    (sdk / "lib/public.js").write_text(STUB)
    return manifest


def product():
    return {
        "productName": "CodeBuddy",
        "productVersion": VERSION,
        "commit": "same",
        "platform": "CodeBuddyIDE",
        "deploymentType": "SaaS",
        "endpoint": account.ORIGIN,
        "authentication": {
            "id": account.AUTH_ID,
            "attributes": {"sharedAuthFileScope": "codebuddycn", "platform": "ide"},
        },
        "agents": [{"name": "cli", "models": ["a", "b"]}],
        "config": {},
        "productFeatures": {},
        "models": [
            {"id": "a"},
            {
                "id": "b",
                "maxInputTokens": 12345,
                "reasoning": {"defaultEffort": "high", "supportedEfforts": ["high"]},
            },
        ],
    }


def shared(tmp_path, monkeypatch):
    base = tmp_path / "IDE"
    monkeypatch.setattr(account, "shared", lambda: base)
    marker = base / "auth" / f"{account.AUTH_ID}@{account.SCHEME}.info"
    marker.parent.mkdir(parents=True)
    marker.touch()
    doc = base / "codebuddy-terminal/product/resolved-product-1-current.json"
    doc.parent.mkdir(parents=True)
    doc.write_text(
        json.dumps({"kind": "resolved", "schemaVersion": 1, "configuration": product()})
    )
    return marker


@pytest.mark.parametrize(
    "platform,folder",
    [
        ("win32", "AppData/Local"),
        ("darwin", "Library/Application Support"),
        ("linux", ".local/share"),
    ],
)
def test_layout(platform, folder, monkeypatch, tmp_path):
    for module in (desktop, account):
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert account.shared() == tmp_path / folder / "CodeBuddyExtension/Data/Public"
    root = tmp_path / ("WorkBuddy Code CN.app" if platform == "darwin" else "buddycn")
    manifest = package(root)
    assert desktop.resolve(root) == manifest
    assert ("Contents" in manifest.parts) == (platform == "darwin")
    assert desktop.project_sdk(root)[2] == VERSION
    manifest.write_text('{"applicationName":"buddy","urlProtocol":"codebuddy"}')
    with pytest.raises(Fault):
        desktop.project_sdk(root)


def test_sdk_snapshot(tmp_path, monkeypatch):
    root = tmp_path / "installer"
    manifest = package(root)
    copy = tmp_path / "snapshot"
    _, digest, version = desktop.project_sdk(root, target=copy)
    assert desktop.project_sdk(copy, snapshot=True)[1:] == (digest, version)
    (copy / "extra.js").write_text("unexpected")
    with pytest.raises(Fault):
        desktop.project_sdk(copy, snapshot=True)
    (
        manifest.parent / desktop.GENIE / "harness" / desktop.SDK / "lib/public.js"
    ).write_text("changed")
    assert desktop.project_sdk(root)[1] != digest
    item = product()
    item["authentication"]["attributes"]["sharedAuthFileScope"] = "codebuddy"
    assert not account.matches(item, VERSION)


STUB = """
import {writeFileSync} from 'node:fs';
export function createHarness(){return {async close(){}}}
export function createClient(){
 const callbacks={};
 const configOptions=[['mode',['default']],['model',['a','b']],['thought_level',['low','high']]]
   .map(([configId,values])=>({configId, currentValue:values[0],options:values.map(value=>({value}))}));
 const emit=u=>callbacks['session/update']({sessionId:'one',update:u});
 const respond=(text,full=false)=>emit({messageId:'m',sessionUpdate:full?'agent_message':'agent_message_chunk',content:{type:'text',text}});
 return {
  on(k,v){callbacks[k]=v}, async connect(){}, async close(){},
  auth:{async status(){return {authenticated:true}}},
  account:{async read(){return {state:'authenticated',mode:'managed',account:{id:'synthetic'}}}},
  product:{async read(){return {state:'ready',productName:'CodeBuddy',productVersion:'5.1.1',deploymentType:'saas',networkEnvironment:'internal'}}},
  session:{
   async new({mcpServers}){
    if(mcpServers.some(server=>server.type!=='stdio'))throw Error('Invalid MCP transport');
    return {sessionId:'one',configOptions};
   },
   async setConfigOption({configId,value}){configOptions.find(o=>o.configId===configId).currentValue=value;return {configOptions}},
   async prompt({prompt}) {
    if(configOptions[1].currentValue!=='b'||configOptions[2].currentValue!=='high') throw Error();
    console.log('ignored SDK diagnostic');
    respond('first');
    if(prompt[0].text==='tool'){
      const choice=await callbacks['session/request_permission']({sessionId:'one',toolCall:{title:'Read'},options:[{kind:'allow_once',optionId:'once'}]});
      if(choice.outcome.optionId!=='once')throw Error();
      emit({sessionUpdate:'tool_call',toolCallId:'a',kind:'read',title:'Read',status:'in_progress'});
      emit({sessionUpdate:'tool_call_update',toolCallId:'a',status:'completed'});
    }
    if(prompt[0].text!=='wait')setTimeout(()=>{
      respond('first second',true);
      emit({sessionUpdate:'state_update',state:'idle',stopReason:prompt[0].text==='fail'?'error':'end_turn'});
    },20);
    return {messageId:'accepted'};
   },
   async cancel(){writeFileSync(process.env.CODEBUDDY_AUTH_FILE_PATH+'.cancelled','ok');emit({sessionUpdate:'state_update',state:'idle',stopReason:'cancelled'})},
  }
 }
}
"""


async def test_managed_roundtrip(tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the desktop SDK fixture")
    marker = shared(tmp_path, monkeypatch)
    owner = uid()
    found, failed = scan(owner, ID)
    assert not failed
    (source,) = found.values()
    assert source.secret is None
    manifest = package(tmp_path / "bin")
    folder = tmp_path / "copy"
    desktop.project_sdk(manifest, target=folder)
    p = Program(
        ID,
        Path(node),
        node=Path(node),
        version=VERSION,
        fingerprint="a" * 64,
        script=folder / SPEC.program.script_entry,
        dependencies=(folder,),
        permits=lambda _: True,
    )
    ctx = Operation(
        owner, ID, p, source.connection(owner, ID), None, False, lambda: None
    )
    details = await managed.manage(ID, "inspect", ctx.authorize, ctx, None)
    assert isinstance(details, Result) and details.models
    assert details.identity and details.secret is None
    item = source.connection(owner, ID, details.identity).model_copy(
        update={"models": details.models}
    )
    ctx = replace(ctx, profile=item, connection=item)
    m = details.models[1]
    assert m.id == "b" and m.context_window == 12345 and m.efforts == ["high"]
    output = []
    started = asyncio.Event()

    def delta(s):
        output.append(s)
        started.set()

    turn = Turn(m, "high", False, "go", delta, lambda *_: None, None)
    await managed.generate(ctx, None, turn)
    assert output == ["first", " second"]
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from development.sessions import Development
    from development.worker import identity
    from timeline.reducer import Execution, current

    ticket = SimpleNamespace(
        run=uid(),
        request_id=uid(),
        targets=(turn.target,),
        grant=SimpleNamespace(role="admin", user_id=owner),
        check=ctx.authorize,
        jobs=SimpleNamespace(
            development=Development(),
            cfg=SimpleNamespace(approval_timeout=2),
            flush_ticket=AsyncMock(),
        ),
    )
    active = Execution(ticket, uid(), ID)
    active.directory = {
        "project_id": uid(),
        "identity": identity(tmp_path),
        "path": str(tmp_path),
    }
    token = current.set(active)
    try:
        async with asyncio.timeout(8):
            await driver.generate(
                ctx,
                None,
                replace(turn, owner_native=True, prompt="tool", delta=active.append),
            )
        assert active.text == "first second"
        assert active.items["tool", "a"]["body"]["state"] == "completed"
        assert not active.questions
    finally:
        current.reset(token)
    with pytest.raises(Fault, match="UNCONFIRMED_COMPLETION"):
        await managed.generate(ctx, None, replace(turn, prompt="fail"))
    started.clear()
    task = asyncio.create_task(
        managed.generate(ctx, None, replace(turn, prompt="wait"))
    )
    async with asyncio.timeout(10):
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert marker.with_suffix(".info.cancelled").exists()
    changed = item.model_copy(update={"identity": "e" * 64})
    with pytest.raises(Fault, match="LOCAL_CONNECTION_CHANGED"):
        await managed.generate(
            replace(ctx, connection=changed, profile=changed), None, turn
        )
    marker.with_suffix(".info.logged-out").touch()
    assert scan(owner, ID) == ({}, 0)
    with pytest.raises(Fault, match="LOGIN_REQUIRED"):
        await driver.inspect(ctx, None)


def test_automatic_native_account(tmp_path, monkeypatch):
    from account_client import application, browser, call, initialize
    from test_account_programs import SECRET, select_test_runtime

    from db import Settings
    from isolation import process
    from personal_credentials import Vault

    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the desktop SDK fixture")
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "keys.json"))
    manifest = package(tmp_path / "installation")
    marker = shared(tmp_path, monkeypatch)
    monkeypatch.setattr(desktop, "installed", lambda: (manifest,))
    monkeypatch.setattr(desktop, "verify_source", lambda p: None)
    original = inventory.locations
    monkeypatch.setattr(
        inventory, "locations", lambda h: original(h) if h == ID else ()
    )
    monkeypatch.setattr(inventory, "node", lambda *_: Path(node).resolve())
    build = process.build()
    assert build is not None
    select_test_runtime(
        monkeypatch,
        inventory.digest(Path(node).resolve()),
        package=build.package,
    )
    cfg = Settings(
        data=tmp_path / "state", provider="registered", require_harness_acceptance=False
    )
    app = application(tmp_path, settings=cfg)
    gateway = app.state.gateway
    programs = gateway.programs
    with browser(app) as client:
        view = initialize(client, SECRET)

        async def settle():
            async with asyncio.timeout(16):
                await asyncio.gather(*programs.automatic.work.values())
                owner = programs.automatic.admin
                await gateway.connections.refresh.join(owner, ID, None)

        assert client.portal
        client.portal.call(settle)
        assert programs.get(ID) and programs.readiness(ID) == "ready", (
            programs.automatic.status(ID)
        )
        owner = programs.automatic.admin
        state = Vault(programs.instance, owner).list(ID)
        assert state.enabled and not state.connections
        path = f"/connection/{ID}"
        page = call(client, view, "GET", path).json()
        assert not any(
            page[k] for k in ("login_supported", "key_supported", "local_supported")
        )

        def refresh():
            return call(client, view, "POST", path + "/native/refresh", {}).json()

        rows = call(client, view, "GET", path + "/native").json()["listing"]
        assert rows["items"][0]["state"] == "ready", rows
        assert rows["items"][0]["models"] == 2
        caps = call(
            client, view, "GET", "/capabilities", **{"X-Harness-Contract": "2"}
        ).json()
        row = next(r for r in caps["harnesses"] if r["harness_id"] == ID)
        assert row["available"] and [m["native_id"] for m in row["models"]] == [
            "a",
            "b",
        ]
        import time

        projects = call(client, view, "GET", "/projects").json()

        def post(url, body, **extra):
            response = call(
                client,
                view,
                "POST",
                url,
                body,
                **{
                    "X-Library-Id": projects["library_id"],
                    "X-Harness-Contract": "2",
                    "Idempotency-Key": uid(),
                    **extra,
                },
            )
            assert response.is_success, response.text
            return response.json()

        tree = post(
            "/trees",
            {
                "project_id": projects["projects"][0]["id"],
                "title": "fixture",
                "harness_id": ID,
            },
            **{"X-Catalog-Revision": str(projects["catalog_revision"])},
        )
        task = post(
            "/branches/" + tree["root_branch"]["id"] + "/questions",
            {
                "question": "go",
                "tip_version_id": None,
                "harness_id": ID,
                "model": row["models"][1]["id"],
                "effort": "high",
            },
        )
        answer = {}
        for _ in range(80):
            answer = call(
                client,
                view,
                "GET",
                "/runs/" + task["run_id"],
                **{"X-Library-Id": projects["library_id"]},
            ).json()
            if answer.get("status") not in {"queued", "running"}:
                break
            time.sleep(0.05)
        assert answer.get("status") == "completed" and "first second" in str(answer), (
            answer
        )
        marker.with_suffix(".info.logged-out").touch()
        assert not any(i["state"] == "ready" for i in refresh()["items"])

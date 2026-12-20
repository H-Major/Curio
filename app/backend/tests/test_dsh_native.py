"""Opt-in real dsh integration with loopback models only. No user credentials."""

import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_api import Browser

BASE = "connection/dsh"
pytestmark = pytest.mark.skipif(
    not os.getenv("CURIOTREE_DSH_TEST_PROGRAM"),
    reason="requires explicit dsh test entry",
)


@pytest.fixture(autouse=True)
def channels(monkeypatch):
    from native_loopback import install

    from dsh_cli import runtime

    yield from install(monkeypatch, runtime)


@pytest.fixture
def gateway(channels):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers, data))
            if self.path.startswith("/redirect/"):
                self.send_response(307)
                self.send_header("Location", "/other/endpoint")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            def send(payload):
                prefix = f"event: {payload['type']}\n" if "type" in payload else ""
                self.wfile.write(
                    (prefix + "data: " + json.dumps(payload) + "\n\n").encode()
                )
                self.wfile.flush()

            if self.path in ("/v1/messages", "/v1/messages?beta=true"):
                send(
                    {
                        "type": "message_start",
                        "message": {
                            "id": "m1",
                            "type": "message",
                            "role": "assistant",
                            "model": data["model"],
                            "content": [],
                            "usage": {"input_tokens": 123, "output_tokens": 0},
                        },
                    }
                )
                send(
                    {
                        "type": "content_block_start",
                        "index": 0,
                        "content_block": {"type": "text", "text": ""},
                    }
                )
                for content in ["hello", " world"]:
                    send(
                        {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "text_delta", "text": content},
                        }
                    )
                    time.sleep(0.2)
                send({"type": "content_block_stop", "index": 0})
                send(
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": "end_turn"},
                        "usage": {"output_tokens": 2},
                    }
                )
                send({"type": "message_stop"})
            else:
                parts = ["hello", " world", None]
                if data.get("tools") and len(seen) <= 2:
                    text = json.dumps(data["messages"], ensure_ascii=False)
                    aid = re.search(r"#ct-file/([a-f0-9-]+)\?", text)
                    assert aid
                    if not any(m["role"] == "tool" for m in data["messages"]):
                        call = {
                            "index": 0,
                            "id": "call1",
                            "type": "function",
                            "function": {
                                "name": data["tools"][0]["function"]["name"],
                                "arguments": json.dumps({"attachment_id": aid[1]}),
                            },
                        }
                        for delta in [{"role": "assistant", "tool_calls": [call]}, {}]:
                            send(
                                {
                                    "id": "m1",
                                    "object": "chat.completion.chunk",
                                    "model": data["model"],
                                    "created": 1,
                                    "choices": [
                                        {
                                            "index": 0,
                                            "delta": delta,
                                            "finish_reason": "tool_calls"
                                            if not delta
                                            else None,
                                        }
                                    ],
                                }
                            )
                        parts = []
                    else:
                        marker = re.search(r"资料编号 ([0-9a-f]{12})", text)
                        parts = [
                            f"{marker[1] if marker else 'unknown'} 2023-10-02 [发布记录](#ct-file/{aid[1]}?line_start=1&line_end=2)",
                            None,
                        ]
                for content in parts:
                    send(
                        {
                            "id": "m1",
                            "object": "chat.completion.chunk",
                            "model": data["model"],
                            "created": 1,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"role": "assistant", "content": content}
                                    if content
                                    else {},
                                    "finish_reason": "stop" if not content else None,
                                }
                            ],
                        }
                    )
                    time.sleep(0.2)
                self.wfile.write(b"data: [DONE]\n\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    channels(server)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def models(ui):
    return next(
        h["models"]
        for h in ui.get("capabilities")["harnesses"]
        if h["harness_id"] == "dsh"
    )


def ask(ui, branch, combo):
    task = ui.post(
        f"branches/{branch}/questions",
        {
            "question": "test",
            "tip_version_id": ui.branch(branch)["current_tip_version_id"],
            **combo,
        },
    )
    texts = []
    snap = {}
    for _ in range(400):
        snap = ui.get("runs/" + task["run_id"])
        texts.append(snap["text"])
        if snap["status"] not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert snap["status"] == "completed", snap
    assert snap["text"] == "hello world" and "hello" in texts
    return snap


@pytest.mark.parametrize(
    ("protocol", "key"),
    [
        ("openai_chat", "synthetic-only"),
        ("anthropic_messages", "synthetic-messages"),
        ("openai_chat", None),
        ("anthropic_messages", None),
    ],
)
def test_dsh_loopback(tmp_path, monkeypatch, gateway, protocol, key):
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "external"))
    url, seen = gateway
    chat = protocol == "openai_chat"
    with Browser(tmp_path) as ui:
        pg = ui.http.patch(
            BASE + "/program",
            json={
                "path": str(Path(os.environ["CURIOTREE_DSH_TEST_PROGRAM"]).absolute())
            },
        )
        assert pg.is_success, pg.text
        if expected := os.getenv("CURIOTREE_DSH_TEST_VERSION"):
            assert pg.json()["program"]["version"] == expected
        route = {
            "kind": "custom",
            "alias": "本地测试",
            "base_url": url + ("/v1" if chat else ""),
            "protocol": protocol,
            "models": [{"id": "ct-test", **({"context_window": 32768} if key else {})}],
        }
        if key:
            route["key"] = key
        state = ui.post(BASE + "/connections", route, 200)
        assert not seen and (not key or key not in json.dumps(state))
        m = models(ui)[0]
        combo = {
            "model": m["id"],
            "effort": m["efforts"][0]["value"] if m["efforts"] else None,
        }
        assert not m["search_available"] and not m["files"]["readable_extensions"]
        b = ui.root()
        result = ui.http.patch(
            f"branches/{b}/preferences",
            json={"harness_id": "dsh", "preference_revision": 1, **combo},
        )
        assert result.is_success, result.text
        for _ in range(2):
            ask(ui, b, combo)
        assert len(seen) == 2
        for path, headers, data in seen:
            assert path == (
                "/v1/chat/completions" if chat else "/v1/messages?beta=true"
            )
            if key:
                assert key in str(headers)
            else:
                assert not headers.get("Authorization") and not headers.get("x-api-key")
            assert data["model"] == "ct-test" and not data.get("tools")
    with Browser(tmp_path) as ui:
        assert models(ui)[0]["id"] == m["id"]
        ask(ui, b, combo)
        assert len(seen) == 3


def test_dsh_real_reader(tmp_path, monkeypatch, gateway):
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "external"))
    url, seen = gateway
    with Browser(tmp_path) as ui:
        pg = ui.http.patch(
            BASE + "/program",
            json={
                "path": str(Path(os.environ["CURIOTREE_DSH_TEST_PROGRAM"]).absolute())
            },
        )
        assert pg.is_success, pg.text
        if expected := os.getenv("CURIOTREE_DSH_TEST_VERSION"):
            assert pg.json()["program"]["version"] == expected
        if not pg.json()["reader_ready"]:
            pytest.skip("reader not installed")
        route = {
            "kind": "custom",
            "alias": "测试",
            "base_url": url + "/v1",
            "protocol": "openai_chat",
            "models": [{"id": "ct-test"}],
        }
        ui.post(BASE + "/connections", route, 200)
        m = models(ui)[0]
        res = ui.http.post(
            BASE + "/models/verify",
            json={"model": m["id"], "confirmed": True, "read": True, "search": False},
        )
        assert res.is_success, (
            res.text,
            len(seen),
            [(x["role"], str(x.get("content"))[:160]) for x in seen[-1][-1]["messages"]]
            if seen
            else [],
        )
        assert res.json() == {
            "text": True,
            "read": True,
            "search": False,
            "read_search": False,
        }
        assert len(seen) == 2
        assert [x["function"]["name"] for x in seen[0][-1]["tools"]] == [
            "mcp__curiotree-attachments__read_attachment"
        ]
        assert models(ui)[0]["files"]["readable_extensions"]


@pytest.fixture
def official_fixture(tmp_path, monkeypatch):
    """Inject synthetic transport before any official request. No real grant or key."""
    from dsh_cli import runtime

    monkeypatch.setenv("DSH_HOME", str(tmp_path / "external"))
    bridge = tmp_path / "test.mjs"
    source = runtime.BRIDGE.read_text()
    mock = """
    const local=globalThis.fetch
    const originalFetch=async (input,init)=>{
        const url=new URL(input instanceof Request?input.url:input)
        const ok=biz_data=>Response.json({code:0,data:{biz_code:0,biz_data}})
        if(url.pathname.endsWith('/auth_init')){
            const {state,redirect_uri,code_challenge_method}=JSON.parse(init.body)
            if(code_challenge_method!=='S256'||!redirect_uri.startsWith('http://127.0.0.1:'))throw Error()
            setTimeout(()=>local(redirect_uri+'?code=synthetic&state='+encodeURIComponent(state),{redirect:'manual'}).catch(()=>{}),900)
            return ok({authorize_id:'test',expires_in:120,authorize_url:'https://platform.deepseek.com/dsh/authorize?synthetic'})
        }
        if(url.pathname.endsWith('/auth_exchange'))return ok({token:'synthetic-grant',authorized_url:'https://platform.deepseek.com/dsh/authorized'})
        if(url.pathname.endsWith('/current'))return ok({id:'a1',email:'test@example.test'})
        if(url.pathname.endsWith('/get_user_summary'))return ok({normal_wallets:[{currency:'CNY',balance:'42.00'}],bonus_wallets:[]})
        if(url.pathname.endsWith('/models'))return Response.json({object:'list',data:[{id:'deepseek-flash',object:'model',created:0,owned_by:'deepseek',api_capabilities:{anthropic_messages:{}}}]})
        if(url.pathname.endsWith('/tools/search')){
          if(JSON.parse(init.body).ori_question)throw Error('unexpected question')
          return Response.json({results:[{title:'Release',url:'https://www.python.org/downloads/release/python-3130/',date:null,snippet:'2024-10-07 test-result-3130'}]})
        }
        if(url.pathname.endsWith('/messages')){
          const data=JSON.parse(init.body),messages=JSON.stringify(data.messages)
          const aid=messages.match(/#ct-file\\/([a-f0-9-]+)/)?.[1]
          const marker=messages.match(/资料编号 ([0-9a-f]{12})/)?.[1]
          const n=(messages.match(/"type":"tool_result"/g)??[]).length
          const complete=n>=2
          const text=marker+' 2023-10-02 [发布记录](#ct-file/'+aid+'?line_start=1&line_end=2) '+(messages.includes('test-result-3130')?'2024-10-07 [Python](https://www.python.org/downloads/release/python-3130/)':'no evidence')
          const name=n===0?'mcp__curiotree-attachments__read_attachment':'web_search'
          const args=n===0?{attachment_id:aid}:{queries:['Python 3.13.0 release']}
          const block=complete?{type:'text',text:''}:{type:'tool_use',id:'tool-'+n,name,input:{}}
          const delta=complete?{type:'text_delta',text}:{type:'input_json_delta',partial_json:JSON.stringify(args)}
          const events=[
            {type:'message_start',message:{id:'m'+n,model:data.model,type:'message',role:'assistant',content:[],usage:{input_tokens:32,output_tokens:0}}},
            {type:'content_block_start',index:0,content_block:block},
            {type:'content_block_delta',index:0,delta},
            {type:'content_block_stop',index:0},
            {type:'message_delta',delta:{stop_reason:complete?'end_turn':'tool_use'},usage:{output_tokens:15}},
            {type:'message_stop'},
          ]
          return new Response(events.map(e=>'event: '+e.type+'\\ndata: '+JSON.stringify(e)+'\\n\\n').join(''),{headers:{'Content-Type':'text/event-stream'}})
        }
        throw Error('offline fake')
    }
    """
    assert source.count("const originalFetch = globalThis.fetch") == 1
    bridge.write_text(source.replace("const originalFetch = globalThis.fetch", mock))
    monkeypatch.setattr(runtime, "BRIDGE", bridge)
    with Browser(tmp_path) as ui:
        pg = ui.http.patch(
            BASE + "/program",
            json={
                "path": str(Path(os.environ["CURIOTREE_DSH_TEST_PROGRAM"]).absolute())
            },
        )
        assert pg.is_success, pg.text
        yield ui


def test_dsh_account_mock_callback(official_fixture):
    ui = official_fixture
    state = ui.post(BASE + "/login/start", {"alias": "测试"}, 200)
    url = None
    for _ in range(280):
        state = ui.get(BASE)
        url = url or state["login"]["url"]
        if state["login"]["state"] != "pending":
            break
        time.sleep(0.05)
    login = state["login"]
    assert url == "https://platform.deepseek.com/dsh/authorize?synthetic", login
    assert login["state"] == "ready" and login["masked_identity"] == "t***st", login
    assert not models(ui)
    page = ui.post(BASE + "/login/complete", {"login_id": login["login_id"]}, 200)
    assert page["connections"][0]["balance"]["currency"] == "CNY"
    assert "synthetic-grant" not in str(page)
    assert models(ui)[0]["source"] == "account"


def test_dsh_api_key_mock_catalog(official_fixture):
    ui = official_fixture
    page = ui.post(
        BASE + "/connections",
        {"kind": "api_key", "key": "synthetic-key", "alias": "工作"},
        200,
    )
    assert page["connections"][0]["auth_status"] == "unknown"
    assert models(ui)[0]["source"] == "api_key"


def test_dsh_api_key_mock_read_search(official_fixture):
    ui = official_fixture
    page = ui.post(
        BASE + "/connections",
        {"kind": "api_key", "key": "synthetic-key", "alias": "工作"},
        200,
    )
    if not page["reader_ready"]:
        pytest.skip("reader not installed")
    ui.http.patch("settings", json={"search_enabled": True}).raise_for_status()
    payload = {
        "model": models(ui)[0]["id"],
        "confirmed": True,
        "read": True,
        "search": True,
    }
    result = ui.post(BASE + "/models/verify", payload, 200)
    assert result == {"text": True, "read": True, "search": True, "read_search": True}
    assert models(ui)[0]["read_search_available"]


@pytest.mark.parametrize("protocol", ["openai_chat", "anthropic_messages"])
def test_custom_does_not_forward_credentials_or_retry_on_redirect(
    tmp_path, monkeypatch, gateway, protocol
):
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "external"))
    url, seen = gateway
    with Browser(tmp_path) as ui:
        pg = ui.http.patch(
            BASE + "/program",
            json={
                "path": str(Path(os.environ["CURIOTREE_DSH_TEST_PROGRAM"]).absolute())
            },
        )
        assert pg.is_success, pg.text
        route = {
            "kind": "custom",
            "alias": "测试",
            "base_url": url + "/redirect",
            "protocol": protocol,
            "models": [{"id": "ct-test"}],
            "key": "synthetic-only",
        }
        ui.post(BASE + "/connections", route, 200)
        m = models(ui)[0]
        response = ui.http.post(
            BASE + "/models/verify",
            json={"model": m["id"], "confirmed": True, "read": False, "search": False},
        )
        assert not response.is_success and "synthetic-only" not in response.text
        assert [x[0] for x in seen] == [
            "/redirect/chat/completions"
            if protocol == "openai_chat"
            else "/redirect/v1/messages?beta=true"
        ]

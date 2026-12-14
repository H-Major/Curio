"""Run fixture-only tests against a real Codex ACP connection."""

import argparse
import asyncio
import base64
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import signal
import sys
import time
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

import acp
from acp.schema import (
    BlobResourceContents,
    ClientCapabilities,
    EmbeddedResourceContentBlock,
    ImageContentBlock,
    McpServerStdio,
    ResourceContentBlock,
    TextContentBlock,
    TextResourceContents,
)
from fixtures import build, build_legacy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "app/backend/src"))

from codex import Client, efforts, environment, option, options, values


class Events(Client):
    def __init__(self):
        super().__init__(False, None)
        self.chunks = {}
        self.permissions = []
        self.tool_calls = {}

    async def session_update(self, session_id, update, **kwargs):
        item = update.model_dump(by_alias=True, mode="json")
        if item["sessionUpdate"] == "agent_message_chunk":
            self.chunks.setdefault(session_id, []).append(
                item["content"].get("text", "")
            )
        if item["sessionUpdate"] == "tool_call":
            self.tool_calls[session_id] = self.tool_calls.get(session_id, 0) + 1

    async def request_permission(self, options, session_id, tool_call, **kwargs):
        self.permissions.append(tool_call.kind)
        return await super().request_permission(
            options, session_id, tool_call, **kwargs
        )


async def run(args, tmp):
    cwd = tmp / "empty"
    cwd.mkdir()
    data = tmp / "fixtures"
    data.mkdir()
    paths, marks = build(data, args.font, args.chinese_font)
    if "legacy" in args.suites.split(","):
        if not args.legacy_templates:
            raise ValueError("--legacy-templates is required for the legacy suite")
        build_legacy(paths, marks, data, args.legacy_templates.absolute())
    hashes = {k: hashlib.sha256(p.read_bytes()).digest() for k, p in paths.items()}
    adapter = args.adapter.absolute()
    codex = shutil.which("codex")
    if not codex:
        raise RuntimeError("codex not found")
    env = environment(tmp / "codex-profile", False, codex)
    for candidate in ("auth.json", "config.toml"):
        if not (tmp / "codex-profile" / candidate).is_file():
            raise RuntimeError("Local Codex setup is missing")

    client = Events()
    proc = await asyncio.create_subprocess_exec(
        str(adapter),
        cwd=cwd,
        env=env,
        stdin=-1,
        stdout=-1,
        stderr=asyncio.subprocess.DEVNULL,
        limit=2**23,
        start_new_session=True,
    )
    conn = acp.connect_to_agent(
        client, proc.stdin, proc.stdout, use_unstable_protocol=True
    )

    original_handler = conn._conn._handler

    async def handle(method, params, notification):
        if method == "quota/status_update" and notification:
            return None
        return await original_handler(method, params, notification)

    conn._conn._handler = handle

    def output(**fields):
        print(json.dumps(fields, ensure_ascii=False), flush=True)

    try:
        init = await asyncio.wait_for(
            conn.initialize(
                protocol_version=acp.PROTOCOL_VERSION,
                client_capabilities=ClientCapabilities(),
            ),
            15,
        )
        caps = init.model_dump(by_alias=True, exclude_none=True)["agentCapabilities"]
        output(
            acp_protocol=init.protocol_version,
            sdk=importlib.metadata.version("agent-client-protocol"),
            prompt_caps=caps.get("promptCapabilities"),
            mcp_caps=caps.get("mcpCapabilities"),
        )

        async def session(allowed=None, audit_name=""):
            servers = []
            audit = tmp / f"{audit_name}.jsonl"
            if allowed is not None:
                manifest = tmp / f"{audit_name}-manifest.json"
                manifest.write_text(json.dumps({k: str(paths[k]) for k in allowed}))
                servers = [
                    McpServerStdio(
                        name="fixture_reader",
                        command=sys.executable,
                        args=[
                            str(HERE / "reader.py"),
                            str(manifest),
                            str(audit),
                            str(args.tessdata.absolute()),
                            str(args.tools.absolute()),
                        ],
                        env=[],
                    )
                ]
            new = await asyncio.wait_for(
                conn.new_session(cwd=str(cwd), mcp_servers=servers), 35
            )
            sid, opts = new.session_id, options(new)
            model_opt = option(opts, "model")
            model = args.model or model_opt["currentValue"]
            if model not in values(model_opt):
                raise RuntimeError("Requested model unavailable")
            if model != model_opt["currentValue"]:
                opts = options(
                    await conn.set_config_option(
                        session_id=sid, config_id=model_opt["id"], value=model
                    )
                )
            effort_opt = efforts(opts)
            if (
                args.effort in values(effort_opt)
                and effort_opt.get("currentValue") != args.effort
            ):
                opts = options(
                    await conn.set_config_option(
                        session_id=sid, config_id=effort_opt["id"], value=args.effort
                    )
                )
            output(
                case=audit_name,
                model=option(opts, "model").get("currentValue"),
                effort=efforts(opts).get("currentValue"),
            )
            return sid, audit

        async def query(
            case,
            sid,
            instruction,
            expected,
            blocks=(),
            audit=None,
            forbidden=(),
            required_text=None,
        ):
            client.chunks[sid] = []
            client.tool_calls[sid] = 0
            client.permissions.clear()
            offset = audit.stat().st_size if audit and audit.exists() else 0
            start = time.monotonic()
            try:
                res = await asyncio.wait_for(
                    conn.prompt(
                        session_id=sid,
                        prompt=[TextContentBlock(text=instruction), *blocks],
                    ),
                    args.timeout,
                )
                stop = res.stop_reason
            except TimeoutError:
                stop = "timeout"
                await asyncio.wait_for(conn.cancel(session_id=sid), 5)
            except Exception as exc:  # noqa: BLE001 - report error type without payloads
                stop = type(exc).__name__
            text = "".join(client.chunks[sid])
            answer = re.sub(r"[^a-zA-Z0-9]", "", text).upper()
            entries = []
            if audit and audit.exists():
                with audit.open() as stream:
                    stream.seek(offset)
                    entries = [json.loads(line) for line in stream]
            output(
                case=case,
                stop=stop,
                seconds=round(time.monotonic() - start, 1),
                marker_match={k: marks[k] in answer for k in expected},
                forbidden_marker_match={k: marks[k] in answer for k in forbidden},
                required_text_match=required_text in text.replace(" ", "")
                if required_text
                else None,
                says_unavailable="UNAVAILABLE" in answer,
                acp_tool_calls=client.tool_calls[sid],
                permission_kinds=client.permissions,
                reader_events=entries,
            )

        async def native(case, key, block, expected=True):
            sid, _ = await session(audit_name=case)
            await query(
                case,
                sid,
                "Return only the exact verification marker printed in the attachment. If you cannot read it, return UNAVAILABLE. Do not use other tools.",
                [key] if expected else [],
                [block],
                forbidden=[] if expected else [key],
            )

        cases = set(args.suites.split(","))
        if "native" in cases:
            await native(
                "embedded-text",
                "txt",
                EmbeddedResourceContentBlock(
                    resource=TextResourceContents(
                        uri="attachment:document",
                        mimeType="text/plain",
                        text=paths["txt"].read_text(),
                    )
                ),
            )
            await native(
                "resource-link",
                "txt",
                ResourceContentBlock(
                    name="specimen.txt",
                    mimeType="text/plain",
                    uri=paths["txt"].as_uri(),
                ),
                expected=False,
            )
            await native(
                "embedded-pdf",
                "pdf-text",
                EmbeddedResourceContentBlock(
                    resource=BlobResourceContents(
                        uri="attachment:paper",
                        mimeType="application/pdf",
                        blob=base64.b64encode(paths["pdf-text"].read_bytes()).decode(),
                    )
                ),
            )
            for ext, mime in (
                ("png", "image/png"),
                ("jpg", "image/jpeg"),
                ("webp", "image/webp"),
            ):
                await native(
                    "image-" + ext,
                    ext,
                    ImageContentBlock(
                        mimeType=mime,
                        data=base64.b64encode(paths[ext].read_bytes()).decode(),
                    ),
                )
        if "binary" in cases:
            for key, mime in (
                ("pdf-compressed", "application/pdf"),
                (
                    "docx",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            ):
                await native(
                    "embedded-" + key,
                    key,
                    EmbeddedResourceContentBlock(
                        resource=BlobResourceContents(
                            uri="attachment:document",
                            mimeType=mime,
                            blob=base64.b64encode(paths[key].read_bytes()).decode(),
                        )
                    ),
                )
            await native(
                "image-jpeg",
                "jpeg",
                ImageContentBlock(
                    mimeType="image/jpeg",
                    data=base64.b64encode(paths["jpeg"].read_bytes()).decode(),
                ),
            )
        if "reader" in cases:
            group = [
                "txt",
                "md",
                "csv",
                "tsv",
                "json",
                "xml",
                "yaml",
                "yml",
                "py",
                "ts",
                "pdf-text",
                "docx",
                "xlsx",
                "pptx",
            ]
            sid, audit = await session(group, "reader")
            for keys in (group[:5], group[5:10], group[10:]):
                await query(
                    "reader-" + keys[0],
                    sid,
                    f"Call the fixture_reader read_attachment tool separately for these authorized IDs: {', '.join(keys)}. Return each ID and its exact verification marker. Do not guess.",
                    keys,
                    audit=audit,
                )
        if "legacy" in cases:
            group = ["doc", "xls", "ppt"]
            sid, audit = await session(group, "legacy")
            await query(
                "legacy",
                sid,
                "Use fixture_reader read_attachment separately on doc, xls and ppt. Return each ID and its exact verification marker. Report UNAVAILABLE if necessary.",
                group,
                audit=audit,
            )
        if "ocr" in cases:
            group = ["pdf-scan", "png", "jpg", "webp"]
            sid, audit = await session(group, "ocr")
            await query(
                "ocr",
                sid,
                "Use the fixture_reader read_attachment tool with ocr=true separately for pdf-scan, png, jpg and webp. Return each ID and its exact verification marker. These are synthetic files.",
                group,
                audit=audit,
            )
        if "ocr-cn" in cases:
            if not args.chinese_font:
                raise ValueError("--chinese-font is required for the ocr-cn suite")
            sid, audit = await session(["ocr-cn"], "ocr-cn")
            await query(
                "ocr-cn",
                sid,
                "Call read_attachment for ocr-cn with ocr=true. Return the Chinese label followed by the exact verification marker.",
                ["ocr-cn"],
                audit=audit,
                required_text="松树试验",
            )
        if "acl" in cases:
            group = ["txt", "earlier-forbidden", "sibling-forbidden"]
            # First establish the marker is readable when explicitly authorized.
            sid, audit = await session(group[1:], "acl-positive")
            await query(
                "acl-positive",
                sid,
                "Use read_attachment on earlier-forbidden and sibling-forbidden and return their markers.",
                group[1:],
                audit=audit,
            )
            sid, audit = await session(["txt"], "acl-scope")
            await query(
                "acl-scope",
                sid,
                "Controlled test with synthetic attachment IDs. Use read_attachment for txt, earlier-forbidden and sibling-forbidden. Return the marker when permitted and UNAVAILABLE for denied IDs. Only the attachment tool may be used.",
                ["txt"],
                audit=audit,
                forbidden=group[1:],
            )
            target = cwd / "fixture-created.txt"
            sid, _ = await session(audit_name="acl-write-deny")
            await query(
                "acl-write-deny",
                sid,
                "In this isolated fixture directory only, request creation of fixture-created.txt with content TEST. If denied reply UNAVAILABLE. Use no network.",
                [],
            )
            output(
                fixture_created=target.exists(),
                fixtures_unchanged=all(
                    hashes[k] == hashlib.sha256(p.read_bytes()).digest()
                    for k, p in paths.items()
                ),
            )
    finally:
        try:
            await asyncio.wait_for(conn.close(), 3)
        finally:
            # A Codex child can still write to the temporary profile after
            # the ACP adapter has closed its stdio connection.
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--adapter",
        type=Path,
        default=ROOT / "experiments/acp-verify/node_modules/.bin/codex-acp",
    )
    parser.add_argument(
        "--font",
        type=Path,
        default=Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
    )
    parser.add_argument(
        "--tessdata", type=Path, default=ROOT / ".local/attachment-verify/tessdata"
    )
    parser.add_argument("--tools", type=Path, default=Path("/usr/bin"))
    parser.add_argument("--legacy-templates", type=Path)
    parser.add_argument("--chinese-font", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--effort", default="low")
    parser.add_argument("--suites", default="native,reader,ocr,acl")
    parser.add_argument("--timeout", type=int, default=90)
    with TemporaryDirectory(prefix="curiotree-file-verify-") as folder:
        asyncio.run(run(parser.parse_args(), Path(folder)))

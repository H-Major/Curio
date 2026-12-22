"""A one-use, synthetic text attachment for optional tool verification."""

import asyncio
import hashlib
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from attachments import BlobStore, ToolEnv
from db import Settings, require, uid
from reader_broker import AuthorizedBlob, ReaderBroker


@asynccontextmanager
async def sample_attachment(turn, aid):
    if not aid:
        yield
        return
    with TemporaryDirectory(prefix="ct-check-") as folder:
        cfg = Settings(data=Path(folder), owner_id=None)
        store = BlobStore(cfg)
        marker = secrets.token_hex(8)
        content = f"资料编号 {marker}\nPython 3.12.0 正式发布日期 2023-10-02\n".encode()
        store.object_path(aid).write_bytes(content)
        tools = await asyncio.to_thread(ToolEnv.detect, cfg)
        broker = ReaderBroker(store, tools)
        run_id = uid()
        try:
            await broker.start()
            require(broker.ready, "FILE_READER_UNAVAILABLE", 422)
            turn.reader = broker.sock_path
            turn.broker = broker
            turn.token = broker.register_run(
                run_id,
                run_id,
                1,
                [
                    AuthorizedBlob(
                        aid,
                        aid,
                        hashlib.sha256(content).hexdigest(),
                        "txt",
                        "available",
                    )
                ],
            )
            yield
        finally:
            broker.revoke_run(run_id)
            await broker.close()

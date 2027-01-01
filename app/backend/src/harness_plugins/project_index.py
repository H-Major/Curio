"""Short-lived local metadata collected alongside program discovery."""

import asyncio
import logging
import os
from contextvars import Context
from pathlib import Path

from .registry import BUILTINS


def collect():
    result = {}
    for spec in BUILTINS.all():
        if not spec.local_projects:
            continue
        entries = {}
        try:
            for raw, name in spec.local_projects():
                if (
                    not isinstance(raw, str)
                    or not raw
                    or len(raw) > 4096
                    or "\0" in raw
                ):
                    continue
                # Some Windows CLIs persist the extended form of a local drive path.
                if os.name == "nt" and raw.startswith("\\\\?\\") and raw[5:7] == ":\\":
                    raw = raw[4:]
                path = Path(raw)
                if not path.is_absolute() or not path.name.strip() or path.name == "..":
                    continue
                try:
                    raw.encode()
                    title = name.strip() if isinstance(name, str) else ""
                    title.encode()
                except UnicodeError:
                    continue
                if not entries.get(raw):
                    entries[raw] = "" if title == raw or "\0" in title else title
        except (OSError, RuntimeError, ValueError, TypeError):
            logging.getLogger(__name__).debug("无法读取 %s 的本机项目索引", spec.id)
        if entries:
            result[spec.id] = entries
    return result


class ProjectIndex:
    def __init__(self):
        self.pending = None
        self.expiry = None

    def prefetch(self):
        # Never cache the service account's index for a delegated deployment.
        if os.getenv("CURIO_DEVELOPMENT_USER"):
            return
        if self.pending and not self.pending.done():
            return
        self.clear()
        self.pending = asyncio.create_task(
            asyncio.to_thread(collect), context=Context()
        )
        self.expiry = asyncio.get_running_loop().call_later(
            30, self.clear, context=Context()
        )

    def clear(self):
        if self.expiry:
            self.expiry.cancel()
        self.pending = self.expiry = None

    async def read(self):
        # Consume a recent discovery once. Reopening settings picks up new projects.
        if os.getenv("CURIO_DEVELOPMENT_USER"):
            from development import host

            if host.backend().delegated_account() is not None:
                return (await host.delegated_import())["projects"]
            return await asyncio.to_thread(collect)
        if not self.pending:
            self.prefetch()
        task = self.pending
        assert task is not None
        try:
            return await asyncio.shield(task)
        finally:
            if self.pending is task and task.done():
                self.clear()

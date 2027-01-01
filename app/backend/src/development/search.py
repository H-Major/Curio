"""Small per-workspace LRU. Only the delegated worker enumerates paths."""

import asyncio
from collections import OrderedDict

from . import host, worker


class Search:
    def __init__(self):
        self.cache = OrderedDict()

    def invalidate(self, key):
        if entry := self.cache.pop(key, None):
            entry[0].cancel()
            entry[1].cancel()

    async def find(self, directory, query):
        if not query:
            result = await host.call("search", directory=directory, query="")
            return dict(result, complete=True)
        key = (directory["id"], directory["identity"])
        loop = asyncio.get_running_loop()
        if key in self.cache:
            await host.call("check", directory=directory)
        entry = self.cache.get(key)
        if not entry:
            if len(self.cache) >= 4:
                self.invalidate(next(iter(self.cache)))
            task = asyncio.create_task(
                host.call("search", directory=directory, query=query)
            )
            # Consume faults even if the user closed the picker during traversal.
            task.add_done_callback(lambda t: None if t.cancelled() else t.exception())
            self.cache[key] = (task, loop.call_later(3, self.invalidate, key), query)
        else:
            task, timer, original = entry
            self.cache.move_to_end(key)
            if not task.done():
                timer.cancel()
                self.cache[key] = (
                    task,
                    loop.call_later(3, self.invalidate, key),
                    original,
                )
        done, _ = await asyncio.wait([task], timeout=0.18)
        if (
            not done
            or task.cancelled()
            or key not in self.cache
            or self.cache[key][0] is not task
        ):
            return {"items": [], "complete": False}
        if task.exception():
            self.invalidate(key)
        result = task.result()
        if "paths" in result:
            items = await asyncio.to_thread(worker.rank_paths, result["paths"], query)
            if key in self.cache and self.cache[key][0] is task:
                return {"items": items, "complete": True}
            return {"items": [], "complete": False}
        original = self.cache[key][2]
        self.invalidate(key)
        if original != query:
            return await self.find(directory, query)
        return dict(result, complete=True)

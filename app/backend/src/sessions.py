from db import now, uid
from records import generation


def bind(d, b, sid, tip, search):
    n = generation(d, b) + 1
    d.execute("update sessions set state='stale' where branch_id=?", b)
    d.insert(
        "sessions",
        id=uid(),
        branch_id=b,
        provider_session_id=sid,
        path_tip_id=tip,
        state="active",
        generation=n,
        search_enabled=search,
        created_at=now(),
    )
    return n


class Sessions:
    def __init__(self, provider, emit):
        self.provider = provider
        self.emit = emit
        self.live = {}
        self.context = {}
        self.quota = {
            "pool_id": "codex",
            "seq": 0,
            "five_hour_percent": None,
            "week_percent": None,
        }
        provider.on_quota = self.update_quota

    def attach(self, b, sid, gen):
        self.live[b] = sid
        self.context[b] = {"seq": 0, "remaining_percent": None, "generation": gen}
        self.push(b)

    def usage(self, b, gen):
        ctx = self.context.get(b, {})
        return {
            "branch_id": b,
            "generation": gen,
            "context": {
                "seq": ctx.get("seq", 0),
                "remaining_percent": ctx.get("remaining_percent")
                if ctx.get("generation") == gen
                else None,
            },
            "quota": self.quota,
        }

    def push(self, b):
        self.emit(
            dict(type="usage.updated", **self.usage(b, self.context[b]["generation"]))
        )

    def update_context(self, b, sid, used, size):
        if self.live.get(b) != sid:
            return
        ctx = self.context[b]
        ctx["seq"] += 1
        ctx["remaining_percent"] = (
            round(max(0, min(100, (1 - used / size) * 100)))
            if size and used is not None
            else None
        )
        self.push(b)

    def update_quota(self, pool, h, w):
        self.quota = {
            "pool_id": pool,
            "seq": self.quota["seq"] + 1,
            "five_hour_percent": h,
            "week_percent": w,
        }
        for b in self.context:
            self.push(b)

    async def drop(self, b):
        sid = self.live.pop(b, None)
        if sid:
            self.context[b].update(
                seq=self.context[b]["seq"] + 1, remaining_percent=None
            )
            self.push(b)
            await self.provider.release(sid)

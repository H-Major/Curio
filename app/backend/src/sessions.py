import hashlib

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
        harness_id=d.get("branches", b)["harness_id"],
        path_tip_id=tip,
        state="active",
        generation=n,
        search_enabled=search,
        created_at=now(),
    )
    return n


class Sessions:
    def __init__(self, provider, emit, *, allowed=None):
        self.provider = provider
        self.emit = emit
        self.allowed = allowed
        self.live = {}
        self.scopes = {}
        self.auth_sigs = {}
        self.session_tokens = {}
        self.context = {}
        self.selected = {}
        self.quota = {
            "pool_id": provider.harness_id + ":pending",
            "supported_usage_fields": provider.caps.get("supported_usage_fields"),
            "seq": 0,
            "five_hour_percent": None,
            "week_percent": None,
        }
        provider.on_quota = self.update_quota
        provider.on_usage = self.refresh_pools

    def refresh_pools(self):
        if self.allowed and not self.allowed():
            return
        for b in self.context:
            self.push(b)

    def select(self, b, model):
        self.selected[b] = model
        if b in self.context:
            self.push(b)

    def attach(
        self,
        b,
        sid,
        gen,
        auth_sig=frozenset(),
        session_token=None,
        model=None,
        scope=None,
    ):
        self.live[b] = sid
        self.scopes[b] = scope
        self.selected.setdefault(b, model)
        self.auth_sigs[b] = auth_sig
        if session_token is not None:
            self.session_tokens[b] = session_token
        else:
            self.session_tokens.pop(b, None)
        self.context[b] = {
            "seq": 0,
            "remaining_percent": None,
            "generation": gen,
            "account": self.provider.caps.get("auth_account"),
            "model": model,
        }
        self.push(b)

    def snapshot(self, d, b):
        self.selected[b] = d.get("branches", b)["next_model"]
        gen = generation(d, b)
        if b not in self.context:
            last = d.value(
                "select last_remaining_percent from sessions where branch_id=? and generation=?",
                b,
                gen,
            )
            self.context[b] = {
                "generation": gen,
                "seq": 0,
                "remaining_percent": None,
                "last_remaining_percent": last,
            }
        return self.usage(b, gen)

    def usage(self, b, gen):
        ctx = self.context.get(b, {})
        return {
            "branch_id": b,
            "generation": gen,
            "context": {
                # Only a newly attached session starts full. Restored snapshots also
                # start at seq 0 but need not have a known window.
                "initial": b in self.live
                and ctx.get("generation") == gen
                and ctx.get("seq") == 0,
                "seq": ctx.get("seq", 0),
                "last_remaining_percent": ctx.get("last_remaining_percent")
                if ctx.get("generation") == gen
                else None,
                "remaining_percent": ctx.get("remaining_percent")
                if ctx.get("generation") == gen
                else None,
            },
            "quota": self.provider.quota_for(self.selected.get(b))
            if hasattr(self.provider, "quota_for")
            else self.quota,
        }

    def push(self, b):
        self.emit(
            dict(type="usage.updated", **self.usage(b, self.context[b]["generation"]))
        )

    def update_context(self, b, sid, used, size):
        if self.allowed and not self.allowed():
            return
        if self.live.get(b) != sid or not size or size < 0 or used is None or used < 0:
            return
        ctx = self.context[b]
        ctx["seq"] += 1
        ctx["remaining_percent"] = round(max(0, min(100, (1 - used / size) * 100)))
        ctx["last_remaining_percent"] = ctx["remaining_percent"]
        self.push(b)

    def update_quota(self, pool, h, w):
        if self.allowed and not self.allowed():
            return
        self.quota = {
            "pool_id": self.provider.harness_id
            + ":"
            + hashlib.sha256(
                str((self.provider.caps.get("auth_account"), pool)).encode()
            ).hexdigest()[:24],
            "supported_usage_fields": dict(
                self.provider.caps["supported_usage_fields"]
            ),
            "seq": self.quota["seq"] + 1,
            "five_hour_percent": h,
            "week_percent": w,
        }
        for b in self.context:
            self.push(b)

    async def drop(self, b, broker=None):
        sid = self.live.pop(b, None)
        self.scopes.pop(b, None)
        self.auth_sigs.pop(b, None)
        tok = self.session_tokens.pop(b, None)
        if broker and tok:
            broker.revoke_session_token(tok)
        if sid:
            if b in self.context:
                self.context[b].update(
                    seq=self.context[b]["seq"] + 1, remaining_percent=None
                )
                self.push(b)
            await self.provider.release(sid)

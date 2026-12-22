"""One trusted inspection, with optional hints from the same source and identity."""

import hashlib
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from personal_credentials.safe import encode


@dataclass(slots=True, repr=False)
class Discovery:
    # Durable source metadata is deliberately separate from per-turn observations.
    previous: dict = field(default_factory=dict)
    prior: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)
    identify: Callable[[str], Awaitable[None]] | None = None

    def resume(self, snapshot):
        if snapshot and not snapshot.stale:
            self.previous = snapshot.details
            self.prior = {m.id: m for m in snapshot.rows}

    def conditional(self, headers):
        tag = self.previous.get("etag")
        if tag and self.previous.get("listing"):
            headers["if-none-match"] = tag
            return True
        return False

    def unchanged(self):
        self.details = {**self.previous, "models": {}}
        return self.previous["listing"]

    def remember(self, tag, listing):
        # Only whole-directory validators. Never reuse a validator for page one.
        if tag and re.fullmatch(r'(?:W/)?"[!#-~]{1,256}"', tag):
            self.details.update(etag=tag, listing=listing)

    def source(self, name, row):
        # Hash relevant metadata, never write an upstream object to disk.
        fields = {
            k: row[k]
            for k in (
                "version",
                "revision",
                "updated_at",
                "api_capabilities",
                "context_window",
                "inputTokenLimit",
                "outputTokenLimit",
                "supportedGenerationMethods",
                "thinking",
                "reasoning_efforts",
                "supported_reasoning_levels",
                "default_reasoning_level",
                "supported_reasoning_efforts",
                "default_reasoning_effort",
                "efforts",
                "capabilities",
                "pricing",
                "billing",
                "source",
            )
            if k in row
        }
        if fields:
            self.details.setdefault("sources", {})[name] = hashlib.sha256(
                encode(fields)
            ).hexdigest()

    def reuse(self, name, agent, *metadata, source=None):
        value = self.details.get("sources", {}).get(source or name)
        signature = hashlib.sha256(encode([agent, value, metadata])).hexdigest()
        self.details.setdefault("models", {})[name] = signature
        row = self.prior.get(name)
        if (
            row
            and row.agent == agent
            and self.previous.get("models", {}).get(name) == signature
        ):
            return row
        return None


def discovery(ctx):
    # Small protocol probes may supply a minimal operation without a prior snapshot.
    current = getattr(ctx, "discovery", None)
    return current if current is not None else Discovery()

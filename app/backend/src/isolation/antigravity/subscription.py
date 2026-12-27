"""Antigravity's subscription API. Bind every request to this worker's directory."""

from dataclasses import replace

from harness_plugins import activity as clock
from harness_plugins import experience
from harness_plugins.catalog import valid
from harness_plugins.protocol import strip_annotations
from personal_connections.incremental import discovery
from personal_credentials.safe import decode, encode

from ..egress import Forward, Local, allow
from ..turn import refusals
from . import gemini, google
from .transcript import digest, text

LOAD = "/v1internal:loadCodeAssist"
MODELS = "/v1internal:fetchAvailableModels"
STREAM = "/v1internal:streamGenerateContent"
SEARCH = "/v1internal:generateContent"
NO_TITLE = Local(
    200,
    b'data: {"response":{"candidates":[{"content":{"role":"model","parts":[{"text":"Curio"}]},"finishReason":"STOP"}]}}\n\n',
    "text/event-stream",
)


class Subscription(google.Routes):
    def __init__(self, ctx, turn, history):
        super().__init__(ctx)
        self.turn = turn
        self.history = history
        self.project = None
        self.loaded = False
        self.models = {}
        self.groups: dict[str, dict[str, str]] = {}
        self.search_models = set()
        self.sent = set()
        self.answered = False

    def invalidate(self):
        self.models.clear()
        self.groups.clear()
        self.search_models.clear()

    def options(self):
        """Candidates for ACP selection, separate from the wire allowlist."""
        names = self.models.copy()
        for name, levels in self.groups.items():
            if levels:
                names[name] = True
            else:
                names.pop(name, None)
        return names

    @property
    def effort(self):
        if self.turn.effort is None and self.turn.model.id in self.groups:
            return self.turn.model.default_effort
        return self.turn.effort

    def target(self):
        name = self.turn.model.id
        if name in self.groups:
            effort = self.effort
            return self.groups[name].get(effort) if effort is not None else None
        return name if name in self.models else None

    def grouped_models(self, groups, blocked):
        # agy advertises a base ID and a separate thought_level. Google lists
        # the actual wire IDs as well as the permitted suffixes for that base.
        if not isinstance(groups, dict):
            return
        for name, group in groups.items():
            if not valid(name) or name in blocked:
                continue
            # Never fall back to a bare ID for a disabled or malformed group.
            variants = self.groups[name] = {}
            if not isinstance(group, dict) or group.get("disabled"):
                continue
            levels = group.get("supportedThinkingLevels")
            if not isinstance(levels, list):
                continue
            for level in levels:
                if not isinstance(level, dict) or level.get("disabled"):
                    continue
                suffix = level.get("thinkingSuffix")
                if valid(suffix) and (wire := f"{name}-{suffix}") in self.models:
                    variants[suffix] = wire
            if self.turn is None:
                discovery(self.ctx).source(name, {"thinking": variants})

    def load(self, status, raw):
        self.loaded = False
        try:
            if status == 200:
                project = decode(raw)["cloudaicompanionProject"]
                allow(valid(project) and self.project in (None, project))
                self.project = project
                self.loaded = True
        finally:
            if not self.loaded:
                self.invalidate()
        return raw

    def catalog(self, status, raw):
        self.invalidate()
        if status == 200:
            self.check_tokens()
            allow(self.loaded)
            data = decode(raw)
            rows = data["models"]
            retired = data.get("deprecatedModelIds", {})
            allow(isinstance(rows, dict) and isinstance(retired, dict))
            # Only a fresh account directory grants access. ACP may also
            # advertise options from its built-in fallback list.
            blocked = set(retired)
            for name, entry in rows.items():
                if not isinstance(entry, dict) or entry.get("disabled"):
                    blocked.add(name)
                elif valid(name) and name not in blocked:
                    self.models[name] = True
                    if self.turn is None:
                        discovery(self.ctx).source(name, entry)
            self.grouped_models(data.get("groupedModels"), blocked)
            search = data.get("webSearchModelIds")
            self.search_models = (
                {n for n in search if valid(n) and n not in blocked}
                if isinstance(search, list)
                else set()
            )
        return raw

    def directory(self, r):
        self.ctx.authorize()
        if r.path in (STREAM, SEARCH):
            allow(self.turn is not None and r.method == "POST")
            return self.generate(r)
        message = super().directory(r)
        assert isinstance(message, Forward)
        if r.path == LOAD:
            self.loaded = False
            return replace(message, transform=self.load)
        allow(self.loaded and decode(r.body)["project"] == self.project)
        if r.path == MODELS:
            self.invalidate()
            return replace(message, transform=self.catalog)
        return message

    def observe(self, event):
        # The subscription API wraps Gemini events. Never display an ACP
        # diagnostic as an answer when no model text reached this process.
        if "error" in event:
            return
        response = event.get("response", {})
        if not isinstance(response, dict) or "error" in response:
            return
        for row in response.get("candidates") or []:
            if not isinstance(row, dict) or not isinstance(row.get("content"), dict):
                continue
            for part in row["content"].get("parts") or []:
                if (
                    isinstance(part, dict)
                    and isinstance(part.get("text"), str)
                    and part["text"]
                ):
                    clock.progress("model")
                    if not part.get("thought"):
                        self.answered = True

    def generate(self, r):
        turn = self.turn
        envelope = decode(r.body)
        allow(isinstance(envelope, dict) and isinstance(envelope.get("request"), dict))
        strip_annotations(envelope)
        self.check_tokens()
        allow(
            self.loaded
            and envelope.get("project") == self.project
            and envelope.get("userAgent") == "antigravity"
            and set(envelope)
            <= {"project", "model", "userAgent", "requestType", "requestId", "request"}
        )
        kind = envelope.get("requestType")
        model = envelope.get("model")
        body = strip_annotations(envelope["request"])
        if r.path == STREAM and r.query == "alt=sse" and kind == "checkpoint":
            return NO_TITLE
        allow(
            body.get("contents")
            and set(body)
            <= {
                "contents",
                "systemInstruction",
                "generationConfig",
                "tools",
                "labels",
                "sessionId",
            }
        )
        gemini.safe_content(body)
        experience.gemini(turn, body)
        headers = self.headers(r)
        if r.path == SEARCH:
            allow(
                kind == "web_search"
                and not r.query
                and self.history.prefix
                and turn.search
                and model in self.search_models
                and len(body["contents"]) == 1
                and body.get("tools")
                in (
                    [{"googleSearch": {}}],
                    [
                        {
                            "googleSearch": {
                                "enhancedContent": {
                                    "imageSearch": {"maxResultCount": 5}
                                }
                            }
                        }
                    ],
                )
            )
            query = text(body["contents"][0])
            return self.history.search(
                self.ctx,
                query,
                Forward(SEARCH, headers, encode(envelope)),
                wrapped=True,
            )

        allow(
            kind == "agent"
            and r.query == "alt=sse"
            and model == self.target()
            and model in self.models
            and valid(envelope.get("requestId"))
        )
        gemini.tools(
            body,
            turn,
            self.history,
            search=turn.search and bool(self.search_models),
        )
        fingerprint = digest(body["contents"])
        allow(fingerprint not in self.sent)
        self.history.accept(body["contents"], turn)
        clock.reserve(len(fingerprint) + 160)
        self.sent.add(fingerprint)
        self.answered = False
        return Forward(
            STREAM + "?alt=sse",
            headers,
            encode(envelope),
            generation=True,
            on_event=self.observe,
            on_error=refusals(turn, search="search_web"),
        )

"""Observe semantic provider deltas without storing text or forwarding diagnostics."""

import json

from harness_plugins import activity


def _delta(value) -> bool:
    if isinstance(value, str):
        return bool(value)
    return isinstance(value, dict) and any(
        isinstance(value.get(name), str) and value[name]
        for name in (
            "text",
            "content",
            "thinking",
            "reasoning",
            "reasoning_content",
            "partial_json",
        )
    )


def _advances(event: dict) -> bool:
    kind = event.get("type", "")
    if kind in (
        "response.output_text.delta",
        "response.reasoning_text.delta",
        "response.reasoning_summary_text.delta",
        "response.function_call_arguments.delta",
        "response.refusal.delta",
        "content_block_delta",
    ):
        return _delta(event.get("delta"))
    for choice in event.get("choices") or []:
        if isinstance(choice, dict) and _delta(choice.get("delta")):
            return True
    for item in event.get("candidates") or []:
        if isinstance(item, dict) and any(_delta(p) for p in item["content"]["parts"]):
            return True
    return False


class StreamProgress:
    """Parse complete, bounded SSE data lines only. Heartbeats never renew a turn."""

    def __init__(self, on_event=None):
        self.on_event = on_event
        self.buffer = b""
        self.skip = False
        self.sequence = -1

    def feed(self, part: bytes):
        lines = (self.buffer + part).split(b"\n")
        self.buffer = lines.pop()
        for line in lines:
            if self.skip:
                self.skip = False
                continue
            if not line.startswith(b"data:") or len(line) > 65536:
                continue
            try:
                event = json.loads(line[5:])
                if not isinstance(event, dict):
                    continue
                if self.on_event:
                    self.on_event(event)
                if not _advances(event):
                    continue
                seq = event.get("sequence_number")
                if type(seq) is int:
                    if seq <= self.sequence:
                        continue
                    self.sequence = seq
                activity.progress("model")
            except (ValueError, TypeError, RecursionError, KeyError):
                # Forward bytes unchanged. Malformed data is not a progress signal.
                continue
        if self.skip or len(self.buffer) > 65536:
            self.buffer = b""
            self.skip = True

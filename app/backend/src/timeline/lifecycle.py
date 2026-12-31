"""Elapsed execution time is independent of transports and browser polling."""

from time import monotonic

from db import now

FINAL = {"completed", "failed", "cancelled", "interrupted"}
TICKING = {"starting", "active", "settling", "collecting"}


class Lifetime:
    def __init__(self):
        self.phase = "queued"
        self.started = self.finished = None
        self.since = monotonic()
        self.elapsed = 0.0

    def move(self, phase):
        if self.phase == phase or self.phase == "ended":
            return
        point = monotonic()
        if self.phase in TICKING:
            self.elapsed += point - self.since
        if not self.started and phase in TICKING:
            self.started = now()
        if phase == "ended":
            self.finished = now()
        self.phase, self.since = phase, point

    def fields(self):
        ticking = self.phase in TICKING
        seconds = self.elapsed + (monotonic() - self.since if ticking else 0)
        return {
            "started_at": self.started,
            "finished_at": self.finished,
            "phase": self.phase,
            "duration_ms": int(seconds * 1000),
            "ticking": ticking,
        }

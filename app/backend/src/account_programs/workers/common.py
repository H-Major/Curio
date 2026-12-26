"""Shared persistence and signed envelopes for workers and project tooling."""

import os

from harness_versions import metadata as md

from ..host_files import sync_directory


def ensure(ok):
    if not ok:
        raise ValueError("invalid operation")


def envelope(key, data):
    return {"signed": data, "signature": key.sign(md.canonical(data)).hex()}


def atomic(path, data):
    temp = path.with_suffix(".new")
    with temp.open("wb") as stream:
        stream.write(md.canonical(data))
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)
    sync_directory(path.parent)

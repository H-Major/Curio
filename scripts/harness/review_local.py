"""Explicit maintenance actions for the private development inbox only."""

import argparse
import asyncio
import fcntl
import os
from contextlib import closing

from account_programs.project_review import LOCAL, ProjectReview
from account_programs.workers import binding
from account_programs.workers.common import atomic, ensure
from harness_versions import metadata as md

from . import hq_project as project
from .review_service import DB, HOME, PUBLIC, private


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    for name in ("retest", "approve", "return"):
        command = commands.add_parser(name)
        command.add_argument("digest")
        if name == "approve":
            command.add_argument("--reviewed", required=True)
    options = parser.parse_args()
    os.umask(0o077)
    ensure(DB.is_file())
    with (HOME / "maintenance.lock").open("a") as lock, closing(project.connect(DB)) as db:
        if options.action == "list":
            for item in db.execute("SELECT * FROM submissions ORDER BY updated DESC"):
                print(item["digest"], item["state"], item["payload"])
            return
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        digest = options.digest
        row = db.execute("SELECT * FROM submissions WHERE digest=?", (digest,)).fetchone()
        ensure(row and md.digest(md.strict_json(row["payload"].encode())) == digest)
        path = HOME / (digest + ".json")
        if options.action == "return":
            ensure(row["state"] in ("submitted", "reviewing", "blocked"))
            project.advance(db, digest, row["state"], "returned", reason="withdrawn")
            return
        if options.action == "retest":
            # Only an explicit maintainer command can download or run candidates.
            if row["state"] == "retesting":
                project.advance(db, digest, "retesting", "blocked", reason="test_failed")
            asyncio.run(project.retest(DB, digest, path))
            print(path, md.digest(md.strict_json(path.read_bytes())["signed"]))
            return
        ensure(row["state"] in ("reviewing", "publishing"))
        receipt = md.strict_json(path.read_bytes())
        signed = receipt["signed"]
        ensure(md.digest(signed) == options.reviewed)
        ensure(md.digest(signed["combo"]) == row["execution_id"])
        ensure(md.digest(ProjectReview.outbound(signed["combo"])) == digest)
        key = private("execution")
        public = key.public_key().public_bytes_raw().hex()
        revision = row["revision"]
        if row["state"] == "reviewing":
            trust = binding.read(HOME / binding.DIRECTORY, "project")
            previous = md.strict_json(PUBLIC.read_bytes()) if PUBLIC.exists() else None
            result = project.approve(
                receipt, trust.runner, key, previous, reviewed_digest=options.reviewed
            )
            atomic(PUBLIC, result)
            revision = result["signed"]["revision"]
        asyncio.run(project.readback(DB, digest, public, revision, url=LOCAL + "/execution.json"))


if __name__ == "__main__":
    main()

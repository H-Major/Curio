"""Load all DTOs after injecting the test-only registry in an isolated process."""

import asyncio
import sys
from pathlib import Path

import pytest
from conftest import EXTENDED, SAMPLE

from harness_plugins import registry


def main(folder):
    registry.BUILTINS = EXTENDED
    from scripts.harness import reports
    from test_account_programs import program_site
    from test_programs import (
        test_hp09_no_approved_package,
        test_hp10_atomic_maintenance,
        test_hp11_candidate_archive_rehearsal,
    )
    from test_release import test_hp11_discovery_and_approval
    from version_samples import Samples

    from account_programs import qualification
    from harness_versions import metadata as md

    for operation in ("missing", "managed", "candidate", "release"):
        root = folder / operation
        root.mkdir()
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                qualification, "BUILTIN_ABI", qualification.requirements(SAMPLE.id)
            )
            if operation == "candidate":
                asyncio.run(test_hp11_candidate_archive_rehearsal(SAMPLE, root, patch))
            elif operation == "release":
                patch.delenv("GITHUB_ACTIONS", raising=False)  # Temporary keys only.
                patch.setattr(md, "system", lambda: "linux-x64")
                samples = Samples(patch, root)
                asyncio.run(
                    test_hp11_discovery_and_approval(SAMPLE, samples, root, patch)
                )
                report = reports.Report.read(
                    root / "reports" / SAMPLE.id / "linux-x64.json"
                )
                assert report.results[0].harness == SAMPLE.id
            else:
                if operation == "managed":
                    patch.setenv("CURIO_REQUIRE_HARNESS_ACCEPTANCE", "on")
                with program_site(root, patch) as site:
                    if operation == "missing":
                        test_hp09_no_approved_package(SAMPLE, site, patch, root)
                    else:
                        test_hp10_atomic_maintenance(SAMPLE, site, root, patch)


if __name__ == "__main__":
    main(Path(sys.argv[1]))

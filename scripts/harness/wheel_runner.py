"""Run the wheel protocol suite offline, then test the registered native runner."""


from harness_versions import metadata as md

from .reports import WheelEvidence, check


def accounts(folder, release, run_suite):
    from isolation.process import installed, machine

    check(installed(), "audit: native runner unavailable")
    root = folder / "accounts"
    root.mkdir(mode=0o700)
    env = {
        "HOME": str(root),
        "TMPDIR": str(root),
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "CURIO_MU_REQUIRE_NATIVE": "1",
        "CURIO_CANDIDATE": str(folder),
    }
    cases = run_suite(["check_wheel_accounts.py"], root / "accounts.xml", env, [])
    check(cases is not None, "audit: skipped account isolation check")
    evidence = WheelEvidence.model_validate(
        {
            "machine": machine(),
            "release": md.digest(release.model_dump()),
            "cases": sorted(cases),
        }
    )
    evidence.verify(release)
    return evidence

"""One-shot native exercise, installed alongside the reviewed account fixtures.

Only invoked with -I by the separate Linux runner. This interpreter has a fresh
HOME, an empty system DB, disposable catalogue keys and no signer socket access.
"""

import asyncio
import contextlib
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "app/backend"
sys.path[:0] = [str(BACKEND / "src"), str(BACKEND / "tests"), str(ROOT)]

import check_account_opencode
import check_isolated_accounts
import check_isolated_codex
import check_isolated_opencode
import check_managed_programs
import check_wheel_accounts
import test_isolated_antigravity
import test_isolated_process as boundary
from check_managed_offline import archive_transport
from pytest import MonkeyPatch
from version_samples import Samples

from account_programs import Program, inventory
from account_programs.acceptance import Acceptance
from account_programs.execution import Grant, Resolver, Snapshot, combo
from account_programs.receipts import expected
from harness_plugins.registry import BUILTINS
from harness_versions import layout, storage
from harness_versions import metadata as md
from isolation import ipc, process
from isolation.probe import probe_program

HERE = Path.cwd()


def directory(label):
    path = HERE / label
    path.mkdir(mode=0o700)
    return path


def exercise(release):
    h = release.harness
    machine = process.machine()
    assert __debug__ and process.installed() and release.platform == md.system()
    identity = expected(release, machine)
    key = md.digest(identity)
    start = int(time.time())

    def allowed(p, platform=machine):
        return time.time() < start + 1800 and combo(p, platform) == identity

    async def temporary(service):
        # No credential or trust anchor in the temporary DB survives this process.
        assert service.auth.store.root.is_relative_to(HERE)
        service.instance = service.one("SELECT instance_uuid FROM hq_instance")[0]
        service.resolver = Resolver(
            (
                Snapshot(
                    purpose="curio.execution",
                    format=1,
                    scope="instance",
                    instance_id=service.instance,
                    issuer="0" * 64,
                    generation=1,
                    revision=1,
                    previous_digest=None,
                    issued_at=start,
                    expires_at=start + 1800,
                    grants=[
                        Grant(
                            execution_id=key,
                            combo=identity,
                            evidence_id="0" * 64,
                            valid_until=start + 1800,
                        )
                    ],
                    decisions=[],
                ),
            )
        )

    def binary(component, pkg):
        path = storage.executable(HERE / (pkg.key + ".files"), component)
        assert inventory.digest(path) == pkg.entry
        return path

    entry = binary(BUILTINS.require(h).program.entry, release.program)
    paths = {}
    adapter = release.adapter
    node = inventory.node() if adapter else None
    acp = binary("adapter", adapter) if adapter else None
    if h == "codex":
        paths.update(
            CURIO_TEST_CODEX=entry, CURIO_TEST_NODE=node, CURIO_TEST_CODEX_ACP=acp
        )
    elif h == "antigravity":
        paths["CURIO_ISOLATED_AGY"] = entry
    elif h == "opencode":
        paths["CURIO_TEST_OPENCODE"] = entry
    else:
        paths["CURIO_CANDIDATE"] = HERE
    os.environ.update({k: str(v) for k, v in paths.items()})
    wheel = release.program.wheel
    program = Program(
        h,
        entry,
        acp=acp,
        node=node,
        fingerprint=key,
        version=release.program.version,
        source="managed",
        acp_version=adapter.version if adapter else None,
        adapter_digest=adapter.entry if adapter else None,
        runtime_digest=inventory.digest(node) if node else None,
        dependencies=tuple(entry.parent / name for name in wheel.helpers)
        if wheel
        else (),
        artifact_digest=inventory.digest(entry),
        wheel_package=release.program if wheel else None,
        permits=allowed,
    )
    assert allowed(program)
    if wheel:
        assert {
            p.name: inventory.digest(p) for p in program.dependencies
        } == wheel.helpers
    assert asyncio.run(probe_program(program)) == program.version
    step(1)
    with MonkeyPatch.context() as patch:
        asyncio.run(
            boundary.test_host_file_process_environment_memory_and_namespaces(
                patch, directory("sentinel")
            )
        )
        asyncio.run(boundary.test_tls_proxy_and_exact_egress(patch))
        asyncio.run(boundary.test_concurrent_private_state_and_termination())
    step(2)
    with MonkeyPatch.context() as patch:
        patch.setattr(Acceptance, "start", temporary)
        patch.setattr(check_managed_programs, "approved", allowed)
        patch.setattr(check_wheel_accounts, "approved", allowed)

        def sample(label):
            root = directory(label)
            samples = Samples(patch, root)
            catalog = layout.catalog_path(BUILTINS.require(h).release.catalog_id)
            catalog.write_bytes(
                samples.signed(
                    [release], antigravity=h == "antigravity", dsh=h == "dsh"
                )
            )
            return root

        def wheel_case(label, case, *args):
            root = directory(label)
            with MonkeyPatch.context() as local:
                check_wheel_accounts.wheel.__wrapped__(root, local)
                asyncio.run(case(*args, root, local))

        sample("test-catalog")
        with MonkeyPatch.context() as local:
            if h == "antigravity":
                asyncio.run(
                    test_isolated_antigravity.test_real_isolated_gemini_concurrent_accounts_and_tools(
                        program, local
                    )
                )
            elif h == "opencode":
                asyncio.run(
                    check_isolated_opencode.test_custom_real_reader_and_search(
                        program, local, directory("tools")
                    )
                )
            elif h == "codex":
                local.setattr(check_isolated_codex, "program", lambda: program)
                asyncio.run(
                    check_isolated_codex.test_native_combined_private_attachment_search_and_image(
                        directory("tools"), local, False, "gpt-5.5"
                    )
                )
            elif wheel:
                wheel_case(
                    "tools", check_wheel_accounts.test_account_wheel_tools_and_integrity
                )
            else:
                raise ValueError("unsupported")
        step(3)
        with MonkeyPatch.context() as local:
            if h == "opencode":
                asyncio.run(
                    check_account_opencode.test_two_accounts_and_immediate_withdrawal(
                        directory("accounts"), local
                    )
                )
            elif wheel:
                wheel_case(
                    "accounts",
                    check_wheel_accounts.test_dsh_two_accounts_and_immediate_withdrawal,
                )
                wheel_case(
                    "subscriptions",
                    check_wheel_accounts.test_two_independent_subscriptions_and_loopback_callbacks,
                )
                for proto in ("openai_chat", "anthropic_messages"):
                    wheel_case(
                        proto,
                        check_wheel_accounts.test_custom_shared_destination_keyed_and_anonymous,
                        proto,
                    )
            else:
                asyncio.run(
                    check_isolated_accounts.test_program_to_answer_and_disconnect(
                        directory("accounts"), local, h
                    )
                )
        step(4)
        for route in ["official", "domestic"] if wheel else ["official"]:
            sample("catalog-" + route)
            root = directory("restart-" + route)
            keys = directory("keys-" + route)
            patch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
            with archive_transport(release, HERE, suffix="." + route, route=route):
                check_managed_programs.scenario(
                    root,
                    h,
                    require_approved=True,
                    route="official" if route == "official" else "domestic_first",
                )
        step(5)
    asyncio.run(boundary.test_start_revoke_limits_and_cleanup())
    assert not list(ipc.ROOT.glob(ipc.prefix() + "*"))
    assert allowed(program) and inventory.digest(entry) == release.program.entry


def step(n):
    print(f"HQ-{n:02d}", file=sys.__stdout__, flush=True)


if __name__ == "__main__":
    if not __debug__ or not sys.flags.isolated or os.getuid() == 0:
        raise SystemExit(1)
    with contextlib.redirect_stdout(sys.stderr):
        exercise(md.Release.model_validate_json((HERE / "candidate.json").read_bytes()))

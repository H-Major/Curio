"""One-shot native exercise for the Curio acceptance worker.

Run with -I and a fresh HOME, an empty system DB and disposable catalogue keys.
"""

import asyncio
import contextlib
import inspect
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parents[1]
sys.path[:0] = [str(BACKEND / "src"), str(BACKEND / "tests"), str(ROOT)]

import check_account_dsh
import check_account_opencode
import check_isolated_accounts
import check_isolated_codex
import check_isolated_dsh
import check_isolated_opencode
import check_managed_programs
import check_wheel_accounts
import test_isolated_antigravity
from check_managed_offline import archive_transport
from pytest import MonkeyPatch
from version_samples import Samples

from account_programs import Program, inventory, local_copy
from account_programs.acceptance import Acceptance
from account_programs.execution import Combo, Grant, Resolver, Snapshot, combo
from account_programs.receipts import expected
from harness_plugins.registry import BUILTINS
from harness_versions import layout, storage
from harness_versions import metadata as md
from isolation import platforms, process
from isolation.probe import probe_program

HERE = Path.cwd()


def directory(label):
    path = HERE / label
    path.mkdir(mode=0o700)
    return path


def exercise(release=None, local_data=None):
    machine = process.machine()
    assert __debug__ and process.installed()
    if local_data:
        identity = local_data["combo"]
        h = identity["harness_id"]
    else:
        assert release and release.platform == md.system()
        h = release.harness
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
                            combo=Combo.model_validate(identity),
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

    if local_data:
        program = replace(
            local_copy.restore(HERE, local_data, machine), permits=allowed
        )
        entry, node, acp = program.executable, program.node, program.acp
        wheel = program.wheel_package.wheel if program.wheel_package else None
    else:
        assert release is not None
        entry = binary(BUILTINS.require(h).program.entry, release.program)
        adapter = release.adapter
        node = inventory.node() if adapter else None
        acp = binary("adapter", adapter) if adapter else None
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
    paths = {}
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
    assert allowed(program)
    if wheel:
        assert {
            p.name: inventory.digest(p) for p in program.dependencies
        } == wheel.helpers
    assert asyncio.run(probe_program(program)) == program.version
    step(1)
    with MonkeyPatch.context() as patch:
        if sys.platform == "win32":
            import test_isolation_windows as native

            native.test_private_files_and_account_recovery(directory("files"))
            asyncio.run(
                native.test_windows_tls_and_sandbox(patch, directory("sentinel"))
            )
            asyncio.run(native.test_windows_reader_and_work_files(directory("reader")))
        else:
            import test_isolated_process as boundary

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
                inspect.unwrap(check_wheel_accounts.wheel)(root, local)
                asyncio.run(case(*args, root, local))

        if release:
            sample("test-catalog")
        elif program.acp and program.acp.suffix == ".js":
            # Only this disposable test catalog may recognize the exact ACP
            # digest before it appears in a published Curio install catalog.
            samples = Samples(patch, directory("test-catalog"))
            assert (
                program.acp_version
                and program.artifact_digest
                and program.adapter_digest
            )
            candidate = samples.codex(program.version, program.acp_version)
            assert candidate.adapter
            candidate.program.entry = program.artifact_digest
            candidate.adapter.entry = program.adapter_digest
            md.EMBEDDED.write_bytes(samples.signed([candidate]))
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
            elif local_data and h == "dsh":
                asyncio.run(check_isolated_dsh.scenario(program))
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
            elif local_data and h == "dsh":
                if wheel or program.electron:
                    # Use the same private runtime and helpers without synthesizing
                    # an install archive or changing the production catalog.
                    async def select_program(admin):
                        service = admin.app.state.gateway.programs
                        assert service.auth.store.root.is_relative_to(HERE)

                        async def matches(name, original):
                            return name == h and original == local_copy.restore(
                                HERE, local_data, machine
                            )

                        local.setattr(service, "_matches", matches)
                        service.current[h] = program
                        return program

                    local.setattr(check_account_dsh, "select_program", select_program)
                else:
                    local.setenv("CURIO_TEST_DSH", str(program.script))
                    local.setattr(check_account_dsh, "approved", allowed)
                asyncio.run(
                    check_account_dsh.test_dsh_two_accounts_and_immediate_withdrawal(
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
        if local_data:
            reopened = local_copy.restore(HERE, local_data, machine)
            assert (
                reopened == program
                and asyncio.run(probe_program(reopened)) == program.version
            )
        for route in (
            [] if local_data else ["official", "domestic"] if wheel else ["official"]
        ):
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
    if sys.platform == "win32":
        with MonkeyPatch.context() as patch:
            asyncio.run(native.test_windows_revoke_concurrent_jobs(patch))
    else:
        asyncio.run(boundary.test_start_revoke_limits_and_cleanup())
    assert platforms.required().supervisor.exercise_clean()
    assert allowed(program)
    if local_data:
        assert local_copy.restore(HERE, local_data, machine) == program
    else:
        assert release and inventory.digest(entry) == release.program.entry


def step(n):
    assert sys.__stdout__ is not None
    sys.__stdout__.buffer.write(f"HQ-{n:02d}\n".encode())
    sys.__stdout__.buffer.flush()


if __name__ == "__main__":
    if not __debug__ or not sys.flags.isolated:
        raise SystemExit(1)
    platforms.required().supervisor.begin_exercise(HERE, int(sys.argv[1]))
    with contextlib.redirect_stdout(sys.stderr):
        if (HERE / "local.json").is_file():
            exercise(local_data=md.strict_json((HERE / "local.json").read_bytes()))
        else:
            exercise(
                md.Release.model_validate_json((HERE / "candidate.json").read_bytes())
            )

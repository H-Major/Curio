"""Run relevant offline checks from the repository root. See CONTRIBUTING.md."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACK = "app/backend"
FRONT = "app/frontend"


@dataclass(frozen=True)
class Suite:
    # Relative to tests/. Backend names may include a glob or a pytest node.
    backend: str = ""
    frontend: str = ""
    packaging: bool = False


ACTIVATION = Suite(
    "account_programs::test_activation_works_without_global_switch "
    "account_programs::test_activation_rolls_back_on_failed_audit_or_personal_write "
    "account_programs::test_activation_verifies_content_outside_policy_lock "
    "account_programs::test_activation_rechecks_at_commit workspace_gateway "
    "workspace_transfers::test_failed_security_audit_blocks_activation_and_backup "
    "workspace_transfers::test_idempotent_global_enable_does_not_change_execution_authority "
    "account_workspaces::test_pending_demo_retries_same_id_without_personal_connections",
    "stores/identity stores/personalConnections components/personalConnections components/accountPrograms",
)
AUTH_UI = "stores/identity components/accessPage components/identityShell components/accountSettings"
CONNECTION_UI = (
    "stores/personalConnections components/personalConnections components/harnessModels"
)
HARNESS_UI = "harnessContract/account components/accountPrograms " + CONNECTION_UI
GROUPS = {
    "packaging": Suite(packaging=True),
    "activation": ACTIVATION,
    "auth": Suite(
        "identity_api identity_races identity_security identity_storage demo entry listeners "
        "workspace_gateway realtime_entry task_authority",
        AUTH_UI,
    ),
    "policy": Suite(
        ACTIVATION.backend
        + " identity_api identity_races entry *_connections isolation_egress egress_proxy",
        ACTIVATION.frontend + " components/accountSettings",
    ),
    "credentials": Suite(
        "personal_credentials *_connections personal_concurrency connection_timing "
        "isolated_authority workspace_gateway",
        CONNECTION_UI,
    ),
    "isolation": Suite(
        "isolated_* isolation_* personal_chat egress_proxy *_search task_authority reader_and_isolation local_programs",
    ),
    "recovery": Suite(
        "backup_v2 owned_library owned_backups account_workspaces workspace_transfers "
        "offline_drill personal_upgrade site_recovery",
    ),
    "storage": Suite(
        "db attachments_db records catalog identity_storage owned_library owned_backups "
        "account_workspaces personal_upgrade backup_v2 harness_contract/migration "
        "workspace_transfers site_recovery",
    ),
    "harness": Suite(
        "harness_contract/ setup_preflight harness_maintenance account_programs automatic desktop_programs",
        HARNESS_UI,
    ),
    "launcher": Suite(
        "frontend run_modes desktop_client listeners local_https setup_preflight entry",
        "launcherBundle.test.mjs launcherUpdates developmentReload viteProxy components/identityShell",
    ),
}

# Patterns within the respective src/ trees. All matching rules contribute.
BACK_RULES = {
    "identity/policy.py identity/demo.py": GROUPS["policy"],
    "workspaces/retirement.py": GROUPS["storage"],
    "identity/demo.py workspaces/demo.py": GROUPS["auth"],
    "workspaces/demo.py": GROUPS["credentials"],
    "identity/security.py identity/accounts.py identity/admin.py identity/contracts.py identity/common.py identity/core.py manage_identity.py entry.py": GROUPS[
        "auth"
    ],
    "identity/storage.py db.py owned_library.py workspaces/paths.py workspaces/provision.py workspaces/upgrade.py": GROUPS[
        "storage"
    ],
    "speech/*": Suite("speech"),
    "account_programs/*": Suite(
        "account_programs automatic desktop_programs harness_contract/programs workspace_gateway",
        "components/accountPrograms",
    ),
    "personal_credentials/* personal_connections/* private_files.py": GROUPS[
        "credentials"
    ],
    "personal_credentials/vault.py": ACTIVATION,
    "site_recovery/* owned_backups.py maintenance.py backfill_titles.py": GROUPS[
        "recovery"
    ],
    "isolation/* local_programs.py reader_*.py windows_files.py": GROUPS["isolation"],
    "isolation/codex/*": Suite("*_connections", "components/personalConnections"),
    "isolation/opencode/*": Suite("opencode_transcript *_connections"),
    "harness_plugins/* harness_versions/* prepare_harnesses.py": GROUPS["harness"],
    "harness_versions/*": Suite("harness_versions antigravity_versions dsh_versions"),
    "workspaces/authorization.py workspaces/gateway.py workspaces/tasks.py workspaces/provider.py": Suite(
        "workspace_gateway workspace_transfers task_authority isolated_authority workspace_pressure realtime_entry"
    ),
    "workspaces/capacity.py": Suite("workspace_capacity workspace_pressure"),
    "workspaces/registry.py workspaces/service.py workspaces/study.py workspaces/runtime.py workspaces/personal.py": Suite(
        "account_workspaces workspace_gateway workspace_transfers workspace_capacity task_authority"
    ),
    "workspaces/realtime.py workspaces/meters.py workspaces/usage_watch.py": Suite(
        "realtime realtime_entry task_authority"
    ),
    "node_runtime.py frontend_build.py": GROUPS["launcher"],
    "main.py desktop_launcher.py development*.py frontend.py lifecycle.py listeners.py local_*.py": GROUPS[
        "launcher"
    ],
    "branch_sync.py": Suite(
        "branch_sync branch_history",
        "engine/branchSync stores/branchSync components/branchPaging",
    ),
    "attachments.py drafts.py answer_files.py": Suite(
        "answer_files attachments_api attachments_db attachment_search reader_and_isolation workspace_transfers",
        "components/fileHandling",
    ),
    "selectable.py": Suite(
        "answer_anchors records",
        "engine/textModelAndSelection engine/anchorAndHighlights",
    ),
    "commands.py records.py context.py scheduler.py sessions.py titles.py providers.py tool_activity.py": Suite(
        "api records jobs harness task_authority realtime branch_history"
    ),
    "preview.py": Suite("preview", "components/panoramaOverlay"),
    "catalog.py chat_groups.py project_export.py": Suite(
        "catalog backup_v2 workspace_gateway", "stores/catalog"
    ),
    "http_compression.py": Suite("http_compression"),
    "public_domains.py": Suite(
        "public_domains entry listeners", "components/accountSettings viteProxy"
    ),
    "codex.py codex_programs/* credentials.py prepare_codex.py": Suite(
        "adapter codex_tools codex_install codex_programs credentials",
        CONNECTION_UI,
    ),
    "opencode/*": Suite(
        "opencode opencode_desktop opencode_install opencode_transcript",
        CONNECTION_UI,
    ),
    "antigravity_cli/*": Suite(
        "antigravity antigravity_versions public_domains", CONNECTION_UI
    ),
    "dsh_cli/*": Suite("dsh dsh_versions public_domains", CONNECTION_UI),
    "model_settings.py": Suite(
        "harness api harness_contract/runtime",
        "components/harnessModels harnessContract/account",
    ),
}

FRONT_RULES = {
    "components/settings/VoiceInputSettings.vue components/workspace/VoiceInputStatus.vue composables/useVoiceInput.ts lib/speech/*": "components/voiceInput",
    "components/intro/Intro*.vue components/intro/previewTour.ts components/intro/author.jpg components/intro/*Showcase.vue components/intro/*Preview.vue components/intro/Demo*.vue components/intro/*ModelDemo.vue components/intro/*Intro.vue components/intro/shared/*": "components/demoWorkspace",
    "brand.css components/intro/DeploymentLink.vue lib/projectLinks.ts components/intro/DemoWorkspace.vue components/views/IntroductionPage.vue lib/experience.ts": "components/demoWorkspace components/identityShell",
    "components/settings/Demo*.vue api/mock/experience.ts api/mock/bootstrap.ts": "components/accountSettings stores/identity",
    "components/settings/Acceptance*.vue components/settings/VersionCheck.vue composables/useAcceptance*.ts": "components/accountPrograms components/accountSettings",
    "components/auth/* stores/auth.ts api/auth.ts api/admin.ts api/mock/identity.ts types/auth.ts router/* lib/authForms.ts": AUTH_UI,
    "components/settings/AccountHarnessPanel.vue api/mock/identity.ts": ACTIVATION.frontend,
    "components/settings/ProgramPanel.vue components/settings/HostProgramPicker.vue composables/usePrograms.ts": "components/accountPrograms components/personalConnections",
    "components/settings/connections/* api/personal.ts api/admin.ts api/mock/personal.ts lib/personal.ts composables/useConnectionSettings.ts types/auth.ts lib/authForms.ts components/settings/accountActions.ts": CONNECTION_UI,
    "components/settings/HarnessSection.vue components/settings/PreferenceConflict.vue lib/harness* api/mock/accountHarness.ts components/workspace/HarnessPicker.vue components/workspace/ModelEffortPicker.vue": HARNESS_UI,
    "components/settings/*Account* components/settings/*Actions* components/settings/*Panel.vue components/settings/DemoSettings.vue components/settings/PublicAccess.vue components/settings/DemoPreview.vue components/settings/SettingRow.vue": "components/accountSettings",
    "components/modals/SettingsModal.vue components/settings/SettingsLayout.vue composables/useSettingsNavigation.ts": "components/settingsPage components/accountSettings components/personalConnections components/appearance",
    "components/modals/opencode/* lib/opencode.ts": CONNECTION_UI,
    "components/modals/*Model* components/modals/Harness* components/modals/BranchSummarySettings.vue": "components/harnessModels harnessContract/account",
    "components/modals/Program* lib/versions.ts api/mock/versions.ts types/versions.ts": "components/accountPrograms",
    "lib/publicDomains.ts": "components/accountSettings viteProxy",
    "components/workspace/FirstQuestionLayout.vue components/views/* composables/useSessionOpening.ts": "components/homeWorkspace components/dualLayerView components/sessionLatency stores/sessionLifecycle",
    "components/workspace/BranchPane.vue components/workspace/SourceQuote.vue components/workspace/AnchorBranchesPopover.vue composables/useBranchCommands.ts": "components/answerBranches components/dualLayerView components/uiCompliance",
    "components/workspace/OpeningFeedback.vue components/workspace/CommandFeedback.vue composables/useWaitPhase.ts composables/workspaceNavigation.ts": "components/navigationLatency components/sessionLatency components/sendLatency",
    "components/workspace/ApprovalCard.vue components/workspace/VerbosityPicker.vue components/workspace/CompressionProgress.vue": "components/uiCompliance components/streamLatency",
    "components/workspace/HistoricalBanner.vue composables/useReadingGutter.ts api/mock/branchHistory.ts": "components/branchPaging components/messageScroll stores/branchSync",
    "lib/devicePreferences.ts": "stores/devicePreferences components/accountSettings components/appearance",
    "style.css": "components/appearance components/uiCompliance architectureGuard",
    "lib/*Theme.ts lib/appVersion.ts components/layout/BrandBadge.vue": "components/appearance",
    "components/layout/* components/workspace/*Breadcrumb* components/workspace/WorkspaceHeader.vue composables/useSidebar*": "components/uiCompliance components/sidebarPreview components/settingsPage components/dualLayerView",
    "components/layout/ChatProjectMenu.vue components/layout/TreeSelector.vue components/layout/BranchTree* components/layout/NodeMenu.vue components/layout/SidebarListActions.vue composables/useSidebarLists.ts stores/project.ts engine/catalog.ts": "components/projectSidebar",
    "components/workspace/*Usage* components/workspace/ContextRemainingBadge.vue stores/usage.ts": "components/usage stores/protocolAndStores",
    "components/workspace/Composer* components/workspace/*Writing.vue composables/useQuestionDraftSync.ts": "components/composer components/sendLatency components/sessionLatency components/uiCompliance",
    "components/workspace/Answer* components/workspace/MessageBubble.vue": "components/answerActions components/answerBranches components/retryAnswer components/uiCompliance",
    "components/workspace/MessageList.vue composables/useMessagePages.ts composables/useVersionView.ts": "components/messageScroll components/branchPaging stores/branchSync",
    "components/panorama/* engine/panorama* lib/panorama*": "components/panoramaOverlay",
    "components/attachments/* lib/attachmentHelpers.ts engine/attachmentRules.ts api/mock/mockAttachments.ts": "engine/attachmentRules stores/attachmentsAndDrafts components/fileHandling components/uiCompliance",
    "engine/markdown.ts engine/textModel.ts engine/anchor* engine/selection.ts engine/highlight* engine/domHighlighter.ts": "engine/markdown engine/textModelAndSelection engine/anchorAndHighlights components/answerBranches",
    "engine/branchSync.ts composables/useBranchSync.ts api/mock/branchSync.ts tests/branchSyncFixture.ts": "engine/branchSync stores/branchSync components/branchPaging",
    "engine/throttledRenderer.ts stores/run.ts api/ws.ts types/ws.ts": "engine/streamLatency components/streamLatency components/sendLatency stores/realtime stores/protocolAndStores",
    "stores/branch.ts composables/useChildDrafts.ts components/workspace/ChildPane.vue": "stores/branchSync stores/childDrafts stores/attachmentsAndDrafts components/answerBranches components/dualLayerView components/branchPaging",
    "stores/project.ts stores/tree.ts engine/catalog.ts api/mock/catalog.ts composables/useCatalog* composables/useProject*": "stores/catalog components/uiCompliance components/homeWorkspace components/sidebarPreview",
    "lib/development*.ts composables/useLauncherUpdates.ts": "developmentReload launcherUpdates",
    "lib/floatingPosition.ts lib/layerTransition.ts components/ui/Tooltip.vue components/workspace/SelectionPopover.vue": "components/uiCompliance components/dualLayerView",
}


def changes(base: str | None, root: Path = ROOT) -> set[str]:
    """Include both sides of renames, staged edits, local edits and untracked files."""

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=root)

    start = git("merge-base", "HEAD", "--", base).decode().strip() if base else "HEAD"
    names = set()
    for args in (
        ("diff", "--cached", "--no-renames", "--name-only", start),
        ("diff", "--no-renames", "--name-only"),
        ("ls-files", "--others", "--exclude-standard"),
    ):
        raw = git(*args, "-z", "--", ".", ":(exclude)TODO.md")
        names.update(os.fsdecode(p) for p in raw.split(b"\0") if p)
    return names


def matches(path: str, patterns: str) -> bool:
    return any(fnmatchcase(path, pattern) for pattern in patterns.split())


@dataclass
class Plan:
    backend: set[str] = field(default_factory=set)
    frontend: set[str] = field(default_factory=set)
    notes: set[str] = field(default_factory=set)
    packaging: bool = False

    def add(self, suite: Suite):
        self.packaging |= suite.packaging
        for spec in suite.backend.split():
            name, sep, node = spec.partition("::")
            folder, _, stem = name.rpartition("/")
            path = Path("tests", folder, f"test_{stem}.py" if stem else "")
            if "*" in stem:
                files = list((ROOT / BACK / path.parent).glob(path.name))
                if not files:
                    raise FileNotFoundError(f"选测规则没有匹配文件 {path}")
                self.backend.update(
                    p.relative_to(ROOT / BACK).as_posix() for p in files
                )
            else:
                self.backend.add(path.as_posix() + sep + node)
        for name in suite.frontend.split():
            self.frontend.add(
                "tests/" + name + ("" if name.endswith(".test.mjs") else ".test.ts")
            )

    def select(self, path: str):
        if path.endswith((".md", ".rst")) or path.startswith(("docs/", "license/")):
            return
        if path.startswith("packaging/") or path in (
            ".github/workflows/release.yml", BACK + "/src/frontend_build.py",
        ):
            self.add(GROUPS["packaging"])
            if path != BACK + "/src/frontend_build.py":
                return
        if path.startswith(("tests/", BACK + "/tests/check_")):
            self.notes.add(f"{path} 需按对应环境单独验收，未自动启动外部程序。")
            return
        if path.startswith("scripts/harness/") or path in (
            ".github/workflows/harness-versions.yml",
            FRONT + "/generate_harness_index.py",
        ):
            self.add(GROUPS["harness"])
            return
        if path.startswith("app/desktop/"):
            self.add(GROUPS["launcher"])
            self.notes.add("桌面客户端需另按 DW-01～16 核对对应平台的原生窗口。")
            return
        if path.startswith(("scripts/linux/", "scripts/macos/", "scripts/windows/")):
            self.add(GROUPS["launcher"])
            return
        if path == "scripts/check.py":
            self.add(Suite("check"))
            return

        if path.startswith(BACK + "/"):
            relative = path.removeprefix(BACK + "/")
            if relative == "tests/check_acceptance.py":
                self.add(Suite("account_programs isolated_process"))
                return
            if (
                re.fullmatch(r"tests/(?:harness_contract/)?test_\w+\.py", relative)
                and (ROOT / path).is_file()
            ):
                self.backend.add(relative)
                return
            if relative.startswith(("migrations/", "system_migrations/")):
                self.add(GROUPS["storage"])
                return
            if relative.startswith("src/"):
                rules = [
                    s
                    for pattern, s in BACK_RULES.items()
                    if matches(relative[4:], pattern)
                ]
                if rules:
                    for suite in rules:
                        self.add(suite)
                    return
            self.backend.add("*")
            if relative in (
                "src/contracts.py",
                "src/schema.py",
                "src/route_access.py",
                "src/api.py",
            ):
                self.frontend.add("*")
        elif path.startswith(FRONT + "/"):
            relative = path.removeprefix(FRONT + "/")
            if relative.startswith(("src/components/", "src/engine/", "src/stores/")):
                self.add(Suite(frontend="architectureGuard"))
            if (
                re.fullmatch(r"tests/[\w/-]+\.test\.(ts|mjs)", relative)
                and (ROOT / path).is_file()
            ):
                self.frontend.add(relative)
                return
            if matches(
                relative,
                "vite.config.ts vitePublicDomains.ts pageShell.mjs launcherBundle.mjs *-launcher.mjs dev*.mjs productionReceipt.ts watchBundle.mjs",
            ):
                self.add(GROUPS["launcher"])
                return
            if relative in ("public/favicon.svg", "index.html"):
                self.add(
                    Suite(frontend="components/appearance launcherBundle.test.mjs")
                )
                return
            rules = [
                s
                for pattern, s in FRONT_RULES.items()
                if matches(relative.removeprefix("src/"), pattern)
            ]
            if rules:
                self.add(Suite(frontend=" ".join(rules)))
                return
            self.frontend.add("*")
        else:
            self.backend.add("*")
            self.frontend.add("*")
        self.notes.add(f"{path} 涉及公共入口或未映射，扩大到对应端完整回归。")

    def commands(self):
        if self.packaging:
            yield ".", ["uv", "run", "--python", "3.12", "python", "-B",
                        "-m", "unittest", "discover", "-s", "packaging/tests", "-v"]
        for folder, targets, command in (
            (BACK, self.backend, ["uv", "run", "--frozen", "pytest", "-q", "-rs"]),
            (FRONT, self.frontend, ["pnpm", "test"]),
        ):
            if not targets:
                continue
            if "*" not in targets:
                for target in sorted(targets):
                    path = target.partition("::")[0]
                    if ("::" in target and path in targets) or Path(
                        path
                    ).parent.as_posix() in targets:
                        continue
                    if not (ROOT / folder / path).exists():
                        raise FileNotFoundError(f"请更新选测映射 {folder}/{path}")
                    command.append(target)
            yield folder, command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="按改动运行离线回归，默认检查当前工作区。"
    )
    parser.add_argument("--plan", action="store_true", help="仅打印命令")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--base", help="从与指定提交的共同祖先起计算改动")
    mode.add_argument("--full", action="store_true", help="完整前后端和打包离线回归")
    mode.add_argument("--group", choices=sorted(GROUPS), help="仅运行指定专项")
    parser.add_argument("files", nargs="*", help="仅考虑这些仓库相对路径")
    args = parser.parse_args(argv)
    if args.files and (args.base or args.full or args.group):
        parser.error("指定文件时不能同时选择其他模式")
    plan = Plan()
    if args.full:
        plan.add(GROUPS["packaging"])
        plan.backend.add("*")
        plan.frontend.add("*")
    elif args.group:
        plan.add(GROUPS[args.group])
    else:
        for path in sorted(args.files or changes(args.base)):
            plan.select(Path(path.replace("\\", "/")).as_posix())
    commands = list(plan.commands())
    for note in sorted(plan.notes):
        print(note, flush=True)
    if not commands:
        print("本次没有需要自动运行的测试。")
    status = 0
    for folder, cmd in commands:
        print(f"[{folder}] {subprocess.list2cmdline(cmd)}", flush=True)
        if not args.plan:
            cmd[0] = shutil.which(cmd[0]) or cmd[0]
            result = subprocess.run(cmd, cwd=ROOT / folder, check=False)
            status = status or result.returncode
    return status


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(
            f"无法执行验证，请检查 Git 基线、依赖和选测映射。{exc}"
        ) from None

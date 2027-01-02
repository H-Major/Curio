"""Offline M4 release-gate, signing and recovery cases."""

import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import release_tools
from ci_tools import MANIFEST, load_tools
from github_release import preflight, upload_release
from macos.verify import verify_dmg
from release_tools import NOTES, assemble, check_meta, package_names
from runtime_assets import BuildError
from signing import APPLE_KEYS, WINDOWS_KEYS, AppleSigning, WindowsSigning, configuration

VERSION = "1.2.3"
COMMIT = "a" * 40
CHANGE = "## [1.2.3] - 2026-12-28\r\n\r\n### 新增\r\n\r\n- 保留更新正文。\r\n\r\n"


class ReleaseFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "CHANGELOG.md"
        self.log.write_bytes(("# Curio\r\n" + CHANGE + "## [1.2.2]\r\n- 旧版\r\n").encode())
        self.english = self.root / "CHANGELOG.en.md"
        self.english.write_text("## [1.2.3] - 2026-12-28\n\nEnglish changes.\n")
        self.inputs = tuple(self.root / name for name in ("windows", "linux", "macos", "linux-arm64", "windows-arm64"))
        for folder, names in zip(self.inputs, package_names(VERSION), strict=True):
            folder.mkdir()
            for name in names:
                (folder / name).write_bytes(name.encode())

    def assemble(self, **overrides):
        out = self.root / "release"
        flags = dict(windows_signed=False, macos_notarized=False, macos_released=False) | overrides
        assemble(VERSION, self.inputs, self.log, out, **flags)
        return out

    def test_check_meta_uses_both_macos_release_gates_and_exact_tag(self):
        version = self.root / "package.json"
        version.write_text(json.dumps({"version": VERSION}))
        flags = [self.root / f"flag{index}.py" for index in range(2)]
        for flag in flags:
            flag.write_text("raise RuntimeError('read only')\nMACOS_RELEASED = True\n")
        with patch.object(release_tools, "MACOS_FLAGS", flags):
            self.assertEqual(check_meta(version, self.log, "v1.2.3"), {
                "version": "1.2.3", "tag": "v1.2.3", "macos_released": "true",
            })
            flags[1].write_text("MACOS_RELEASED = False\n")
            self.assertEqual(check_meta(version, self.log, None)["macos_released"], "false")
            for tag in ("", "1.2.3", "v1.2.4"):
                with self.subTest(tag=tag), self.assertRaises(BuildError):
                    check_meta(version, self.log, tag)
            for invalid in ("## [1.2.2]\n- No", "## [1.2.3]\n\n", CHANGE * 2):
                self.log.write_text(invalid)
                with self.subTest(log=invalid), self.assertRaises(BuildError):
                    check_meta(version, self.log, None)
            flags[1].write_text("MACOS_RELEASED = bool('false')\n")
            self.log.write_bytes(CHANGE.encode())
            with self.assertRaises(BuildError):
                check_meta(version, self.log, None)
            version.write_text('{"version": "1.2.3-rc.1"}')
            with self.assertRaises(BuildError):
                check_meta(version, self.log, None)

    def test_assemble_checks_eleven_packages_and_preserves_changelog(self):
        with patch.dict("os.environ", GITHUB_REPOSITORY="example/Curio"):
            out = self.assemble()
        names = [name for group in package_names(VERSION) for name in group]
        self.assertEqual({p.name for p in out.iterdir()}, {*names, NOTES})
        notes = (out / NOTES).read_bytes()
        self.assertIn(CHANGE.encode(), notes)
        self.assertTrue(notes.endswith(self.english.read_bytes()))
        self.assertEqual(notes.count(b"Curio is applying to SignPath Foundation for code signing."), 1)
        self.assertIn(b"Windows packages are unsigned", notes)
        self.assertIn(b"has not been notarized", notes)
        self.assertNotIn(b"SHA256SUMS", notes)
        for name in names:
            self.assertEqual((out / name).read_bytes(), name.encode())
            link = f"](https://github.com/example/Curio/releases/download/v{VERSION}/{name})"
            self.assertEqual(notes.count(link.encode()), 2)
        self.assertIn("未知发布者".encode(), notes)
        self.assertIn("尚未通过 Apple 公证".encode(), notes)
        self.assertIn("预览版".encode(), notes)
        shutil.rmtree(out)
        notes = (self.assemble(macos_released=True) / NOTES).read_text()
        self.assertNotIn("预览版", notes)
        self.assertIn("尚未通过 Apple 公证", notes)
        shutil.rmtree(out)
        self.assertIn("已通过 Apple 公证".encode(), (self.assemble(macos_notarized=True) / NOTES).read_bytes())
        shutil.rmtree(out)
        notes = (self.assemble(windows_signed=True, macos_notarized=True, macos_released=True) / NOTES).read_text()
        self.assertNotIn("预览版", notes)
        self.assertNotIn("未知发布者", notes)
        self.assertNotIn("Windows packages are unsigned", notes)
        self.assertIn("notarized by Apple", notes)

    def test_missing_english_version(self):
        self.english.write_text("## [1.2.2]\nOlder changes.")
        with self.assertRaisesRegex(BuildError, "CHANGELOG.en.md"):
            self.assemble()

    def test_assemble_rejects_wrong_platform_extra_file_empty_file_and_link(self):
        windows, linux, _, arm, _ = self.inputs
        archive = arm / f"Curio-{VERSION}-linux-arm64.tar.gz"
        archive.rename(linux / archive.name)
        with self.assertRaises(BuildError):
            self.assemble()
        (linux / archive.name).rename(archive)
        product = windows / package_names(VERSION)[0][0]
        original = product.read_bytes()
        product.rename(linux / product.name)
        with self.assertRaises(BuildError):
            self.assemble()
        (linux / product.name).rename(product)
        (linux / "unknown").touch()
        with self.assertRaises(BuildError):
            self.assemble()
        (linux / "unknown").unlink()

        product.write_bytes(b"")
        with self.assertRaises(BuildError):
            self.assemble()
        product.unlink()
        original_path = self.root / "unsuitable"
        original_path.write_bytes(original)
        product.symlink_to(original_path)
        with self.assertRaises(BuildError):
            self.assemble()
        self.assertFalse((self.root / "release").exists())

    def test_read_only_preflight_checks_published_release_and_commit(self):
        api = MemoryGitHub()
        preflight(api, VERSION, COMMIT)
        api.commit = COMMIT
        preflight(api, VERSION, COMMIT)
        api.commit = "b" * 40
        with self.assertRaises(BuildError):
            preflight(api, VERSION, COMMIT)
        api.commit = COMMIT
        api.release = {"draft": False}
        with self.assertRaises(BuildError):
            preflight(api, VERSION, COMMIT)
        self.assertFalse(api.mutations)

    def test_publication_requires_the_actual_tag_to_match(self):
        api = MemoryGitHub()
        api.published_commit = "b" * 40
        with self.assertRaisesRegex(BuildError, "公开"):
            upload_release(api, VERSION, COMMIT, self.assemble(), draft=False, prerelease=True)
        self.assertFalse(api.release["draft"])

    def test_published_release_and_conflicting_target_are_read_only(self):
        out = self.assemble()
        api = MemoryGitHub()
        upload_release(api, VERSION, COMMIT, out, draft=False, prerelease=False)
        requests = len(api.mutations)
        with self.assertRaises(BuildError):
            upload_release(api, VERSION, COMMIT, out, draft=True, prerelease=False)
        self.assertEqual(len(api.mutations), requests)

        api = MemoryGitHub()
        api.commit = "b" * 40
        with self.assertRaises(BuildError):
            upload_release(api, VERSION, COMMIT, out, draft=True, prerelease=False)
        self.assertFalse(api.mutations)

    def test_untagged_draft_can_follow_a_new_commit_after_assets_are_verified(self):
        out = self.assemble()
        api = MemoryGitHub()
        previous = "b" * 40
        upload_release(api, VERSION, previous, out, draft=True, prerelease=False)
        api.fail_at = api.next_id
        with self.assertRaises(BuildError):
            upload_release(api, VERSION, COMMIT, out, draft=False, prerelease=False)
        self.assertEqual(api.release["target_commitish"], previous)
        api.fail_at = None
        updated = upload_release(api, VERSION, COMMIT, out, draft=False, prerelease=False)
        self.assertEqual(updated["target_commitish"], COMMIT)
        self.assertFalse(updated["draft"])

    def test_interrupted_upload_resumes_and_publishes_only_verified_assets(self):
        out = self.assemble()
        api = MemoryGitHub()
        api.fail_at = 3
        with self.assertRaises(BuildError):
            upload_release(api, VERSION, COMMIT, out, draft=False, prerelease=True)
        self.assertTrue(api.release["draft"])
        self.assertEqual(len(api.assets), 2)
        api.fail_at = None
        api.assets[0]["size"] = 0
        retained = api.assets[1].copy()
        release = upload_release(api, VERSION, COMMIT, out, draft=False, prerelease=True)
        self.assertFalse(release["draft"])
        self.assertTrue(release["prerelease"])
        self.assertEqual(len(api.assets), 11)
        self.assertTrue(all(asset["size"] for asset in api.assets))
        self.assertIn(retained, api.assets)
        self.assertEqual(api.mutations[-1], ("PATCH", "releases/1"))

    def test_unexpected_draft_assets_block_update(self):
        api = MemoryGitHub()
        out = self.assemble()
        upload_release(api, VERSION, COMMIT, out, draft=True, prerelease=False)
        self.assertTrue(api.release["draft"])
        api.assets.append({"name": "unexpected.zip"})
        api.mutations.clear()
        with self.assertRaises(BuildError):
            upload_release(api, VERSION, COMMIT, out, draft=True, prerelease=False)
        self.assertFalse(api.mutations)


class MemoryGitHub:
    def __init__(self):
        self.release = None
        self.commit = None
        self.published_commit = None
        self.assets = []
        self.mutations = []
        self.fail_at = None
        self.next_id = 1

    def list(self, path):
        return ([self.release] if self.release else []) if path == "releases" else list(self.assets)

    def tag_commit(self, tag):
        return self.commit

    def request(self, method, path, fields=None, *, file=None, optional=False):
        if method == "GET" and path == f"releases/tags/v{VERSION}":
            assert optional
            return self.release
        if method == "GET":
            return self.release.copy()
        self.mutations.append((method, path))
        if method == "POST" and path == "releases":
            assert fields["draft"]
            self.release = fields | {"id": 1}
            return self.release.copy()
        if method == "DELETE":
            self.assets[:] = [asset for asset in self.assets if str(asset["id"]) != path.rsplit("/", 1)[1]]
        if method == "POST" and file:
            if self.fail_at == self.next_id:
                raise BuildError("interrupted upload")
            asset = {"id": self.next_id, "name": file.name, "size": file.stat().st_size,
                     "state": "uploaded"}
            self.assets.append(asset)
            self.next_id += 1
            return asset.copy()
        if method == "PATCH":
            assert len(self.assets) == 11
            self.release.update(fields)
            if not self.release["draft"]:
                self.commit = self.published_commit or self.commit or self.release["target_commitish"]
            return self.release.copy()
        return None


class SigningAndToolsTests(unittest.TestCase):
    def test_signing_requires_complete_credentials(self):
        for keys in (WINDOWS_KEYS, APPLE_KEYS):
            self.assertIsNone(configuration({}, keys))
            self.assertIsNone(configuration(dict.fromkeys(keys, ""), keys))
            with self.assertRaises(BuildError) as error:
                configuration({keys[0]: "secret value"}, keys)
            self.assertIn(keys[1], str(error.exception))
            self.assertNotIn("secret value", str(error.exception))
            self.assertEqual(configuration(dict.fromkeys(keys, "test"), keys), dict.fromkeys(keys, "test"))

    def test_windows_signing_verifies_and_removes_certificate_even_on_failure(self):
        values = {WINDOWS_KEYS[0]: base64.b64encode(b"certificate").decode(), WINDOWS_KEYS[1]: "secret"}
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        with patch("signing.shutil.which", return_value="signtool.exe"), patch("signing.subprocess.run", runner):
            signing = WindowsSigning(values, {}, {})
            signing.sign(Path("Curio.exe"))
            sign, verify = [call.args[0] for call in runner.call_args_list]
            self.assertIn("/tr", sign)
            self.assertEqual(verify[1:3], ["verify", "/pa"])
            self.assertFalse(sign[3].exists())
            runner.side_effect = subprocess.TimeoutExpired(sign, 1)
            with self.assertRaises(BuildError) as error:
                signing.sign(Path("setup.exe"))
            self.assertNotIn("secret", str(error.exception))
            self.assertFalse(runner.call_args.args[0][3].exists())

    def test_apple_signed_inside_out_and_notarized_before_output(self):
        values = dict.fromkeys(APPLE_KEYS, "secret")
        for key in (APPLE_KEYS[0], APPLE_KEYS[3]):
            values[key] = base64.b64encode(b"credential").decode()
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            if command[1] == "create-keychain":
                Path(command[-1]).touch()
            receipt = b'{"status":"Accepted"}' if command[1] == "notarytool" else b""
            if command == ["security", "list-keychains", "-d", "user"]:
                receipt = b'    "/Users/runner/Library/Keychains/login.keychain-db"\n'
            return subprocess.CompletedProcess(command, 0, stdout=receipt)

        with tempfile.TemporaryDirectory() as tmp, patch("signing.subprocess.run", side_effect=run):
            app = Path(tmp) / "Curio.app"
            library = app / "Contents/Resources/library.so"
            library.parent.mkdir(parents=True)
            library.write_bytes(bytes.fromhex("cffaedfe"))
            node = app / "Contents/Resources/runtime/node/node"
            node.parent.mkdir(parents=True)
            node.write_bytes(bytes.fromhex("cffaedfe"))
            with AppleSigning(values, {"GITHUB_ACTIONS": "true"}).session("codesign") as session:
                private = session.key.parent
                search = ["security", "list-keychains", "-d", "user", "-s"]
                original = "/Users/runner/Library/Keychains/login.keychain-db"
                self.assertIn([*search, private / "curio.keychain-db", original], calls)
                session.sign_app(app)
                session.notarize(Path(tmp) / "Curio.dmg")
                signed = [cmd[-1] for cmd in calls if cmd[:2] == ["codesign", "--force"]]
                self.assertIn(["codesign", "--verify", "--strict", node], calls)
                self.assertEqual(signed, [
                    library,
                    app / "Contents/MacOS/Curio",
                    app / "Contents/Helpers/Curio.app/Contents/MacOS/CurioWindow",
                    app / "Contents/Helpers/Curio.app",
                    app,
                    Path(tmp) / "Curio.dmg",
                ])
                self.assertEqual([cmd[1:3] for cmd in calls if cmd[0] == "xcrun"],
                                 [["notarytool", "submit"], ["stapler", "staple"], ["stapler", "validate"]])
            self.assertEqual(calls[-2], [*search, original])
            self.assertEqual(calls[-1][1], "delete-keychain")
            self.assertFalse(private.exists())

    def test_final_image_is_detached_on_validation_failure(self):
        with patch("macos.verify.subprocess.run") as run:
            with self.assertRaises(BuildError):
                verify_dmg(Path("Curio.dmg"), VERSION, "0" * 64,
                           {"hdiutil": "hdiutil", "codesign": "codesign"}, {})
        attach, detach = [call.args[0] for call in run.call_args_list]
        self.assertIn("-readonly", attach)
        self.assertEqual(detach, ["hdiutil", "detach", attach[attach.index("-mountpoint") + 1]])

    def test_tool_manifest_rejects_unverified_or_insecure_sources_and_old_inno(self):
        for target in ("linux-x64", "linux-arm64", "windows-x64"):
            self.assertTrue(load_tools(target))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tools.json"
            for field, value in (("version", "6.6.0"), ("sha256", "unknown"),
                                 ("urls", ["http://insecure.invalid/tool"])):
                manifest = json.loads(MANIFEST.read_bytes())
                manifest["windows-x64"]["inno"][field] = value
                path.write_text(json.dumps(manifest))
                with self.subTest(field=field), self.assertRaises(BuildError):
                    load_tools("windows-x64", path)


if __name__ == "__main__":
    unittest.main()

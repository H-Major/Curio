"""Directed PK-21–25 and PK-30 checks; package smoke uses the native build command."""

import contextlib
import importlib.util
import io
import json
import os
import plistlib
import struct
import sys
import tarfile
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app/backend/src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from build import (
    arguments,
    desktop_build_constraints,
    desktop_build_only,
    materialize_python,
    publish,
    trim_runtime,
    write_metadata,
)
from frontend_build import load_build
from macos.dmg import layout
from package_formats import MAC_DESKTOP_APP, mac_bundle
from runtime_assets import (
    BuildError,
    Download,
    HTTPSRedirects,
    cached_download,
    digest,
    download_file,
    extract_python,
    load_manifest,
    node_download,
)

PACKAGING = Path(__file__).resolve().parents[1]


class PackagingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def file(self, path, data=b"content"):
        result = self.root / path
        result.parent.mkdir(parents=True, exist_ok=True)
        result.write_bytes(data)
        return result

    def test_pinned_manifest_and_reviewed_node(self):
        manifest = PACKAGING / "runtimes.json"
        for target in ("linux-x64", "linux-arm64", "windows-x64", "windows-arm64", "macos-arm64"):
            with self.subTest(target=target):
                version, python, webview = load_manifest(manifest, target, True)
                self.assertIn(version, python.filename)
                self.assertNotEqual(python.urls[0], load_manifest(manifest, target, False)[1].urls[0])
                self.assertEqual(len(python.checksum), 64)
                self.assertIsNone(webview.checksum)
                node, member, expected = node_download(PACKAGING.parent / "app/backend/src", target, False)
                self.assertEqual(len(expected), 64)
                self.assertNotEqual(node.checksum, expected)
                self.assertTrue(member.endswith("/node.exe" if target.startswith("windows-") else "/bin/node"))
        doc = json.loads(manifest.read_bytes())
        doc["python"]["linux-x64"]["cn_urls"] = ["http://mirror.example/python"]
        bad = self.file("bad-manifest.json", json.dumps(doc).encode())
        with self.assertRaises(BuildError):
            load_manifest(bad, "linux-x64", False)

    def test_verified_cache_reuse_and_mirror_fallback(self):
        payload = self.file("trusted", b"trusted")
        source = Download("archive.gz", ("https://mirror.example/a", "https://official.example/a"),
                          digest(payload), 12)
        cache = self.root / "cache"
        self.file("cache/archive.gz", b"corrupt")

        def fetch(url, dest, limit):
            dest.write_bytes(b"bad digest" if "mirror" in url else payload.read_bytes())

        with patch("runtime_assets.download_file", side_effect=fetch) as mocked:
            self.assertEqual(cached_download(source, cache).read_bytes(), b"trusted")
            self.assertEqual([call.args[0] for call in mocked.call_args_list], list(source.urls))
            mocked.reset_mock()
            self.assertEqual(cached_download(source, cache).read_bytes(), b"trusted")
            mocked.assert_not_called()
        with patch("runtime_assets.download_file", side_effect=OSError("no network")):
            bare = self.root / "empty"
            with self.assertRaises(BuildError):
                cached_download(source, bare)
            self.assertFalse(list(bare.iterdir()))

    def test_download_rejects_downgrade_and_oversize(self):
        handler = HTTPSRedirects()
        req = urllib.request.Request("https://official.example/a")
        with self.assertRaises(BuildError):
            handler.redirect_request(req, None, 302, "", {}, "http://mirror.example/a")

        class Response(io.BytesIO):
            def geturl(self):
                return "https://official.example/a"

        with patch("urllib.request.build_opener") as client:
            client.return_value.open.return_value = Response(b"1234")
            with self.assertRaises(BuildError):
                download_file(req.full_url, self.root / "staged", limit=3)

    def test_archive_boundary(self):
        for name, link in (("/python/out", ""), ("python/../out", ""), ("python/bad", "../../out")):
            with self.subTest(name=name, link=link):
                archive = self.root / "python.tar.gz"
                with tarfile.open(archive, "w:gz") as file:
                    member = tarfile.TarInfo(name)
                    if link:
                        member.type, member.linkname = tarfile.SYMTYPE, link
                    file.addfile(member)
                dest = self.root / "extracted"
                dest.mkdir(exist_ok=True)
                with self.assertRaises((BuildError, tarfile.TarError)):
                    extract_python(archive, dest)
                self.assertFalse((dest / "out").exists())

    @unittest.skipIf(os.name == "nt", "POSIX Python alias and permissions")
    def test_python_materialization_and_trim_preserve_runtime(self):
        versioned = self.file("python/bin/python3.12")
        versioned.with_name("python3").symlink_to(versioned.name)
        python = materialize_python(self.root, "linux-x64")
        self.assertFalse(python.is_symlink())
        self.assertEqual(python.stat().st_nlink, 1)
        self.assertEqual(python.stat().st_mode & 0o777, 0o755)
        generated = self.file("python/bin/uvicorn", b"#!/build/host/python\n")
        idle = self.file("python/lib/python3.12/idlelib/idle.py")
        test = self.file("python/lib/python3.12/site-packages/numpy/_core/tests/test_case.py")
        cert = self.file("python/lib/python3.12/site-packages/certifi/cacert.pem")
        metadata = self.file("python/lib/python3.12/site-packages/uvicorn.dist-info/METADATA")
        native = self.file("python/lib/libpython3.12.so.1.0")
        trim_runtime(self.root, windows=False)
        for path in (generated, idle, test):
            self.assertFalse(path.exists(), path)
        for path in (python, cert, metadata, native):
            self.assertTrue(path.is_file(), path)

    def test_frontend_receipt_and_macos_metadata(self):
        html = self.file("dist/index.html", b"<!doctype html>")
        js = self.file("dist/assets/main.js", b"void 0")
        folder = html.parent
        mapping = {"index.html": digest(html), "assets/main.js": digest(js)}
        for name in ("notosanssc-OFL.txt", "resource-han-rounded-OFL.txt"):
            mapping[name] = digest(self.file(f"dist/{name}", b"Font license"))
        metadata = {"version": "1.2.3", "mock": False, "assets": mapping}
        receipt = self.file("dist/curio-build.json", json.dumps(metadata).encode())
        self.assertEqual(load_build(folder, "1.2.3")[1]["assets/main.js"], b"void 0")
        for changes in ({"version": "0.0.1"}, {"mock": True}, {"assets": mapping | {"assets/main.js": "f" * 64}}):
            receipt.write_text(json.dumps(metadata | changes))
            with self.assertRaises(ValueError):
                load_build(folder, "1.2.3")
        receipt.unlink()
        with self.assertRaises(OSError):
            load_build(folder, "1.2.3")

        self.file("stage/Curio")
        self.file("stage/CurioDock", b"Dock launcher")
        self.file("stage/assets/Curio.icns", b"Curio icon")
        self.file("stage/python/bin/python3", b"Bundled Python")
        stage = self.root / "stage"
        write_metadata(stage, {"version": "1.2.3"}, "dmg")
        app = self.root / "Curio.app"
        resources, launcher = mac_bundle(stage, app, "1.2.3")
        self.assertEqual(launcher, app / "Contents/MacOS/Curio")
        self.assertEqual(json.loads((resources / "curio-package.json").read_bytes())["format"], "dmg")
        info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"], "org.curiotree.desktop")
        self.assertIs(info["LSUIElement"], True)
        self.assertEqual(info["LSMinimumSystemVersion"], "14.0")
        self.assertEqual(set(info["NSAppTransportSecurity"]["NSExceptionDomains"]),
                         {"localhost", "curio-dev.localhost"})
        desktop = app / MAC_DESKTOP_APP / "Contents"
        desktop_info = plistlib.loads((desktop / "Info.plist").read_bytes())
        self.assertEqual(desktop_info["CFBundleIdentifier"], "org.curiotree.desktop.window")
        self.assertEqual(desktop_info["CFBundleDisplayName"], "Curio")
        self.assertNotIn("LSUIElement", desktop_info)
        self.assertEqual((desktop / "Resources/Curio.icns").read_bytes(),
                         (resources / "Curio.icns").read_bytes())
        self.assertEqual(desktop_info["CFBundleExecutable"], "Curio")
        self.assertEqual((desktop / "MacOS/Curio").read_bytes(), b"Dock launcher")
        self.assertEqual((desktop / "MacOS/CurioWindow").read_bytes(), b"Bundled Python")
        self.assertTrue((desktop / "MacOS/CurioWindow._pth").is_file())

        finder = layout(app)
        self.assertEqual(finder["symlinks"], {"Applications": "/Applications"})
        self.assertTrue(Path(finder["icon"]).is_file())
        width, height = finder["window_rect"][1]
        left, right = (finder["icon_locations"][name] for name in (app.name, "Applications"))
        self.assertLess(left[0] + finder["icon_size"], right[0])
        self.assertEqual(left[1], right[1])
        background = Path(finder["background"])
        for image, scale in ((background, 1), (background.with_stem(background.stem + "@2x"), 2)):
            with image.open("rb") as stream:
                self.assertEqual(struct.unpack(">II", stream.read(24)[16:]), (width * scale, height * scale))

    def test_desktop_build_only_closure(self):
        lockfile = PACKAGING.parent / "app/desktop/uv.lock"
        excluded = desktop_build_only(lockfile)
        self.assertTrue({"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "macholib"} <= set(excluded))
        self.assertNotIn("pywebview", excluded)
        self.assertNotIn("pyobjc-framework-webkit", excluded)
        constraints = desktop_build_constraints(lockfile, self.root).read_text()
        self.assertRegex(constraints, r"^setuptools==[0-9.]+ --hash=sha256:[0-9a-f]{64}")

    def test_parameters_and_atomic_package_output(self):
        with patch("build.host_target", return_value="linux-x64"), contextlib.redirect_stderr(io.StringIO()):
            for args in (["--target", "windows-x64"], ["--formats", "dmg"], ["--formats", "deb,deb"]):
                with self.assertRaises(SystemExit) as raised:
                    arguments(args)
                self.assertEqual(raised.exception.code, 2)
            self.assertEqual(arguments(["--formats", "tar-gz"]).formats, ("tar-gz",))
            with patch.dict(os.environ, {"CI": "true"}), self.assertRaises(SystemExit):
                arguments(["--skip-smoke"])
        product = self.file("staged/Curio.tar.gz")
        expected = product.read_bytes()
        out = self.root / "out"
        out.mkdir()
        publish(out, product.parent, [product])
        self.assertEqual(list(out.iterdir()), [out / product.name])
        self.assertEqual((out / product.name).read_bytes(), expected)

        replacement = self.file("staged/Curio.tar.gz", b"updated")
        conflict = self.file("staged/conflict.tar.gz")
        (out / conflict.name).mkdir()
        with self.assertRaises(BuildError):
            publish(out, replacement.parent, [replacement, conflict])
        self.assertEqual((out / product.name).read_bytes(), expected)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "requires Pillow")
    def test_rounded_desktop_icons(self):
        from PIL import Image

        spec = importlib.util.spec_from_file_location(
            "curio_install", PACKAGING.parent / "app/desktop/install.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        source = PACKAGING.parent / "app/frontend/public/icon-512.png"
        dest = self.root / "assets"
        mod.write_desktop_icons(source, dest, macos=True)

        with Image.open(dest / "curio.png") as png:
            self.assertEqual((png.size, png.mode), ((192, 192), "RGBA"))
            self.assertEqual(png.getpixel((0, 0))[3], 0)
            self.assertEqual(png.getpixel((96, 96))[3], 255)

        ico_bytes = (dest / "curio.ico").read_bytes()
        _, kind, count = struct.unpack_from("<HHH", ico_bytes, 0)
        self.assertEqual((kind, count), (1, 6))
        with Image.open(dest / "curio.ico") as ico:
            for px in (16, 32, 256):
                ico.size = (px, px)
                ico.load()
                rgba = ico.convert("RGBA")
                self.assertEqual(rgba.getpixel((0, 0))[3], 0)
                self.assertEqual(rgba.getpixel((px // 2, px // 2))[3], 255)

        with Image.open(dest / "Curio.icns") as icns:
            self.assertEqual(icns.size, (1024, 1024))
            self.assertEqual(icns.getbbox(), (100, 100, 924, 924))
            self.assertEqual(icns.getpixel((100, 100))[3], 0)
            self.assertEqual(icns.getpixel((512, 512))[3], 255)

        with Image.open(PACKAGING / "launcher/curio.png") as embedded:
            self.assertEqual((embedded.size, embedded.mode), ((32, 32), "RGBA"))
            self.assertEqual(embedded.tobytes(), mod.rounded_icon(source, 32).tobytes())

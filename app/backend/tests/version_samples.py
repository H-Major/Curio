"""Signed tiny archives. No developer credentials or network calls."""

import base64
import hashlib
import io
import tarfile
import time
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from codex_programs.paths import CLI, TRIPLE
from harness_versions import files
from harness_versions import metadata as md
from opencode.installer import EXE


class Samples:
    def __init__(self, monkeypatch, folder: Path):
        self.root = Ed25519PrivateKey.generate()
        self.signer = Ed25519PrivateKey.generate()
        self.public = self.root.public_key().public_bytes_raw()
        self.data: dict[str, bytes] = {}
        self.now = int(time.time())
        monkeypatch.setattr(md, "PUBLIC", folder / "root.pub")
        monkeypatch.setattr(md, "EMBEDDED", folder / "test-catalog.json")
        monkeypatch.setattr(md, "ANTIGRAVITY", folder / "test-antigravity.json")
        md.PUBLIC.write_text(self.public.hex())
        self.initial = [self.codex(), self.oc()]
        md.EMBEDDED.write_bytes(self.signed(self.initial))

    def signed(
        self,
        releases=None,
        revision=1,
        revoked=None,
        generation=1,
        expires=None,
        issued=None,
        antigravity=False,
        dsh=False,
    ):
        signer = md.Signer(
            generation=generation,
            public=self.signer.public_key().public_bytes_raw().hex(),
            expires=self.now + 86400 * 90,
        )
        manifest = md.Manifest(
            format=3 if dsh else 2 if antigravity else 1,
            revision=revision,
            revoked=revoked or [],
            issued=issued or self.now - 120,
            expires=expires or self.now + 86400 * 30,
            releases=self.initial if releases is None else releases,
        )
        return md.canonical(
            md.Envelope(
                signer=signer,
                signed=manifest,
                authorization=self.root.sign(
                    md.KEY_DOMAIN + md.canonical(signer.model_dump())
                ).hex(),
                signature=self.signer.sign(
                    md.LIST_DOMAIN + md.canonical(manifest.model_dump())
                ).hex(),
            ).model_dump()
        )

    def package(self, component: md.Component, version):
        entry = {
            "cli": f"vendor/{TRIPLE}/bin/{CLI}",
            "adapter": "dist/index.js",
            "opencode": f"bin/{EXE}",
        }[component]
        binary = (component + " " + version).encode()
        blob = io.BytesIO()
        with tarfile.open(fileobj=blob, mode="w:gz") as tf:
            item = tarfile.TarInfo("package/" + entry)
            item.size = len(binary)
            item.mode = 0o755
            tf.addfile(item, io.BytesIO(binary))
        raw = blob.getvalue()
        package = md.Package(
            version=version,
            origin="npm",
            checksum=base64.b64encode(hashlib.sha512(raw).digest()).decode(),
            size=len(raw),
            entry=hashlib.sha256(binary).hexdigest(),
            mirror=True,
        )
        self.data[package.key] = raw
        return package

    def oc(self, version="2.5.1", data_format=1):
        return md.Release(
            harness="opencode",
            platform=md.system(),
            app_from="0.1.0",
            app_until="1.0.0",
            program=self.package("opencode", version),
            adapter=None,
            capability="opencode-tools-v1",
            data_format=data_format,
        )

    def codex(self, version="0.178.0", adapter="2.14.1", data_format=1):
        return md.Release(
            harness="codex",
            platform=md.system(),
            app_from="0.1.0",
            app_until="1.0.0",
            program=self.package("cli", version),
            adapter=self.package("adapter", adapter),
            capability="codex-acp-v1",
            data_format=data_format,
        )

    def cache(self, root: Path, release: md.Release):
        for key, package in release.components().items():
            with files.open_cache(
                root, files.Artifact(key, package, release.platform)
            ) as stream:
                stream.write(self.data[package.key])
                stream.truncate()

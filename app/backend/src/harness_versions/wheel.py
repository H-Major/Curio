"""Extract only audited native dsh payloads. Never import or execute Python wheel code."""

import hashlib
import shutil
import stat
import zipfile
from pathlib import PurePosixPath

from db import require

from . import metadata as md
from .files import entry_digest
from .metadata import wheel_runtime as runtime


def extract(stream, folder, item):
    wheel = item.package.wheel
    bad = "INSTALL_INTEGRITY"
    require(wheel and item.package.origin == "pypi", bad, 503)
    folder.mkdir(mode=0o700, parents=True)
    name = runtime(item.platform)
    expected = {name: item.package.entry, **wheel.helpers}
    seen = set()
    names = set()
    with zipfile.ZipFile(stream) as z:
        require(
            len(z.infolist()) < 256
            and sum(f.file_size for f in z.infolist()) <= 1024**3,
            bad,
            503,
        )
        for f in z.infolist():
            path = PurePosixPath(f.filename)
            mode = f.external_attr >> 16
            require(
                not path.is_absolute()
                and ".." not in path.parts
                and "\\" not in f.filename
                and ":" not in f.filename
                and path.as_posix() == f.filename
                and f.filename.casefold() not in names
                and stat.S_IFMT(mode) in (0, stat.S_IFREG),
                bad,
                503,
            )
            names.add(f.filename.casefold())
            if (
                path.parent.as_posix() != "deepseek_harness_runtime/runtime"
                or path.name not in expected
            ):
                require(
                    not mode & 0o111
                    and path.suffix in (".json", ".py", ".txt", ".md", ""),
                    bad,
                    503,
                )
                continue
            target = folder / path.name
            with z.open(f) as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
            require(entry_digest(target) == expected[path.name], bad, 503)
            target.chmod(0o500)
            seen.add(path.name)
    require(seen == set(expected), bad, 503)


def measured(archive, item):
    """Derive native digests only after verifying the entire official archive."""
    spec = item.package.wheel
    assert spec
    name = runtime(item.platform)
    prefix = "deepseek_harness_runtime/runtime/"
    with zipfile.ZipFile(archive) as z:
        require(
            len(z.infolist()) < 256
            and sum(f.file_size for f in z.infolist()) <= 1024**3,
            "INSTALL_INTEGRITY",
            503,
        )

        def digest(member):
            with z.open(prefix + member) as stream:
                checksum = hashlib.sha256()
                while block := stream.read(1024**2):
                    checksum.update(block)
                return checksum.hexdigest()

        helpers = {
            f.filename.removeprefix(prefix): digest(f.filename.removeprefix(prefix))
            for f in z.infolist()
            if f.filename.startswith(prefix + name.removesuffix(".exe") + "-")
        }
        require(spec.helpers.keys() <= helpers.keys(), "INSTALL_INTEGRITY", 503)
        wheel = md.Wheel.model_validate({**spec.model_dump(), "helpers": helpers})
        package = md.Package.model_validate(
            {**item.package.model_dump(), "wheel": wheel, "entry": digest(name)}
        )
    return package

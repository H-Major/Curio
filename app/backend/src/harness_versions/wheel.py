"""Extract only audited native dsh payloads. Never import or execute Python wheel code."""

import shutil
import stat
import zipfile
from pathlib import PurePosixPath

from db import require

from .files import entry_digest


def runtime(platform):
    return (
        "deepseek-harness-sdk-runtime-"
        + platform.replace("windows", "win32")
        + (".exe" if platform.startswith("windows") else "")
    )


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

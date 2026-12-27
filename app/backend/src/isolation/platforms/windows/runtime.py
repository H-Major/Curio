"""Stage the trusted Python runtime, without the project, personal site or .pth hooks."""

import io
import shutil
import sys
import zipfile
from functools import cache
from pathlib import Path

from .host import HERE

BASE = Path(sys.base_prefix)
LIB = BASE / "Lib"
SITE = Path(sys.prefix) / "Lib/site-packages"


@cache
def library():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for name in sorted(sys.stdlib_module_names):
            file = LIB / (name + ".py")
            if file.is_file():
                out.write(file, file.name)
            package = LIB / name
            if (package / "__init__.py").is_file():
                for item in package.rglob("*.py"):
                    out.write(item, item.relative_to(LIB))
    return buf.getvalue()


def python(root, *, office=False, packages=None):
    folder = root / "python"
    folder.mkdir()
    for path in [
        BASE / "python.exe",
        *BASE.glob("*.dll"),
        *(BASE / "DLLs").glob("*.pyd"),
        *(BASE / "DLLs").glob("*.dll"),
    ]:
        shutil.copyfile(path, folder / path.name)
    (folder / "stdlib.zip").write_bytes(library())
    (folder / "python312._pth").write_text("stdlib.zip\n.\n", encoding="utf-8")
    if office:
        # Add only the per-answer package directory for credential-free commands.
        if packages:
            # Only the private command interpreter has a site bootstrap. Its
            # prefix is read-only; writable packages are never a site directory.
            shutil.copyfile(HERE / "command_dirs.py", folder / "sitecustomize.py")
            with (folder / "python312._pth").open("a", encoding="utf-8") as out:
                out.write(str(packages) + "\nimport site\n")
            wheels = list((LIB / "ensurepip/_bundled").glob("pip-*.whl"))
            if len(wheels) == 1:
                shutil.copyfile(wheels[0], folder / "pip.zip")
                with (folder / "python312._pth").open("a", encoding="utf-8") as out:
                    out.write("pip.zip\n")
        for name in (
            "openpyxl",
            "et_xmlfile",
            "docx",
            "pptx",
            "lxml",
            "PIL",
            "xlsxwriter",
            "typing_extensions.py",
        ):
            source = SITE / name
            if source.is_file():
                shutil.copyfile(source, folder / name)
            elif source.is_dir():
                shutil.copytree(
                    source,
                    folder / name,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
    return folder / "python.exe"


def tools(root):
    shutil.copyfile(HERE.parents[2] / "reader_mcp.py", root / "reader.py")
    shutil.copyfile(HERE.parent / "agent_mcp.py", root / "tools.py")

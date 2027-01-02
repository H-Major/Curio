"""Validate and assemble the three native package artifacts for GitHub Releases."""

import argparse
import ast
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

from runtime_assets import BuildError, linked, regular

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "app/frontend/package.json"
CHANGELOG = ROOT / "CHANGELOG.md"
MACOS_FLAGS = tuple(ROOT / "app/backend/src" / name for name in (
    "isolation/platforms/__init__.py", "development/host.py",
))
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
NOTES = "RELEASE_NOTES.md"


def check_version(version):
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise BuildError("发布版本须为三段数字。")
    return version


def changelog_section(path, version):
    # Keep the heading and body intact, including nested Markdown headings.
    text = path.read_bytes().decode("utf-8")
    headings = list(re.finditer(r"^#{1,2}[ \t]+[^\r\n]*", text, re.MULTILINE))
    title = re.compile(rf"##[ \t]+\[{re.escape(version)}\](?:[ \t]+.*)?")
    matches = [index for index, heading in enumerate(headings) if title.fullmatch(heading[0])]
    if len(matches) != 1:
        raise BuildError(f"{path.name} 必须有且仅有一个 ## [{version}] 节。")
    index = matches[0]
    heading = headings[index]
    end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
    if not text[heading.end():end].strip():
        raise BuildError(f"{path.name} 的 {version} 节没有正文。")
    return text[heading.start():end]


def release_sections(changelog, version):
    english = changelog.with_name(f"{changelog.stem}.en{changelog.suffix}")
    return changelog_section(changelog, version), changelog_section(english, version)


def macos_flag(path):
    assignments = [
        node.value for node in ast.parse(path.read_bytes()).body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "MACOS_RELEASED"
                for target in node.targets)
    ]
    if (len(assignments) != 1 or not isinstance(assignments[0], ast.Constant)
            or type(assignments[0].value) is not bool):
        raise BuildError(f"{path.name} 须以布尔字面量声明 MACOS_RELEASED。")
    return assignments[0].value


def check_meta(version_file, changelog, tag):
    version = check_version(json.loads(version_file.read_bytes())["version"])
    expected = f"v{version}"
    if tag is not None and tag != expected:
        raise BuildError(f"Git 标签须与发布版本一致（{expected}）。")
    release_sections(changelog, version)
    flags = [macos_flag(path) for path in MACOS_FLAGS]
    return {"version": version, "tag": expected, "macos_released": str(all(flags)).lower()}


def package_names(version):
    return (
        (f"Curio-{version}-windows-x64-setup.exe", f"Curio-{version}-windows-x64-portable.zip"),
        (f"Curio-{version}-linux-x86_64.AppImage", f"Curio-{version}-linux-amd64.deb",
         f"Curio-{version}-linux-x86_64.tar.gz"),
        (f"Curio-{version}-macos-arm64.dmg",),
        (f"Curio-{version}-linux-aarch64.AppImage", f"Curio-{version}-linux-arm64.deb",
         f"Curio-{version}-linux-arm64.tar.gz"),
        (f"Curio-{version}-windows-arm64-setup.exe", f"Curio-{version}-windows-arm64-portable.zip"),
    )


def verify_directory(directory, names, *, extras=()):
    if linked(directory) or not directory.is_dir():
        raise BuildError(f"需要普通产物目录：{directory}")
    expected = {*names, *extras}
    actual = {path.name for path in directory.iterdir()}
    if expected != actual:
        raise BuildError(f"{directory.name} 附件缺失 {sorted(expected - actual)}，多余 {sorted(actual - expected)}。")
    for name in names:
        if not regular(directory / name).st_size:
            raise BuildError(f"产物为空：{name}")


def release_notes(version, section, windows_signed, macos_notarized, macos_released, *, english=False):
    def tr(zh, en):
        return en if english else zh

    windows, linux, macos, linux_arm, windows_arm = package_names(version)
    repository = os.environ.get("GITHUB_REPOSITORY", "H-Major/Curio")
    base = f"https://github.com/{repository}/releases/download/v{version}"

    def button(label, name, color):
        badge = f"https://img.shields.io/badge/{quote(label, safe='')}-{color}"
        return f"[![{label}]({badge})]({base}/{name})"

    lines = [
        f"## {tr('下载', 'Download')} Curio v{version}",
        "",
        tr("| 系统 | 推荐下载 | 其他格式 |",
           "| Platform | Recommended download | Other formats |"),
        "| --- | --- | --- |",
        f"| Windows x64 | {button(tr('安装版 EXE', 'Setup EXE'), windows[0], '2563EB')} "
        f"| {button(tr('便携版 ZIP', 'Portable ZIP'), windows[1], '475569')} |",
        f"| Windows ARM64 | {button(tr('安装版 EXE', 'Setup EXE'), windows_arm[0], '2563EB')} "
        f"| {button(tr('便携版 ZIP', 'Portable ZIP'), windows_arm[1], '475569')} |",
        f"| macOS 14+ · Apple Silicon | {button('DMG', macos[0], '2563EB')} | |",
        f"| Linux x86_64 | {button('AppImage', linux[0], '2563EB')} "
        f"| {button('Debian · Ubuntu DEB', linux[1], '475569')} "
        f"{button('tar.gz', linux[2], '475569')} |",
        f"| Linux ARM64 | {button('AppImage', linux_arm[0], '2563EB')} "
        f"| {button('Debian · Ubuntu DEB', linux_arm[1], '475569')} "
        f"{button('tar.gz', linux_arm[2], '475569')} |",
        "",
        tr("发布后可直接下载上表中的文件。macOS 打开 DMG 后，将 Curio 拖入 Applications。",
           "Once published, the files above are available for direct download. On macOS, open the DMG and drag Curio to Applications."),
        "",
    ]
    if not windows_signed:
        lines.append(tr("- Windows 产物未签名。SmartScreen 首次运行可能提示「未知发布者」。",
                        "- Windows packages are unsigned. SmartScreen may show “Unknown publisher” on first launch."))
    if not macos_released:
        lines.append(tr("- macOS ARM64 为预览版，原生问答或本地开发项目尚未开放。",
                        "- The macOS ARM64 preview does not yet support native conversations or local development projects."))
    if macos_notarized:
        lines.append(tr("- macOS 安装包已使用 Developer ID 签名并已通过 Apple 公证。",
                        "- The macOS package is signed with Developer ID and notarized by Apple."))
    else:
        lines.append(tr("- macOS 应用仅作本地签名，尚未通过 Apple 公证。系统可能阻止首次打开。",
                        "- The macOS app has only an ad hoc signature and has not been notarized by Apple. macOS may block the first launch."))
    if english:
        lines.extend(["", "Curio is applying to SignPath Foundation for code signing."])
    return "\n".join(lines) + "\n\n" + section


def assemble(version, inputs, changelog, out, *, windows_signed, macos_notarized, macos_released):
    check_version(version)
    zh, en = release_sections(changelog, version)
    flags = windows_signed, macos_notarized, macos_released
    notes = (release_notes(version, zh, *flags) + "\n\n---\n\n# English\n\n"
             + release_notes(version, en, *flags, english=True))
    products = {}
    for directory, names in zip(inputs, package_names(version), strict=True):
        verify_directory(directory, names)
        products.update({name: directory / name for name in names})

    # A new directory avoids mixing old products or publishing a partial set.
    if out.exists() or linked(out):
        raise BuildError(f"汇总输出目录须为新目录：{out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".curio-release-", dir=out.parent) as tmp:
        staged = Path(tmp) / "release"
        staged.mkdir()
        for name, source in products.items():
            shutil.copyfile(source, staged / name)
        (staged / NOTES).write_bytes(notes.encode("utf-8"))
        staged.rename(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    meta = sub.add_parser("check-meta")
    meta.add_argument("--version-file", type=Path, default=VERSION_FILE)
    meta.add_argument("--changelog", type=Path, default=CHANGELOG)
    meta.add_argument("--tag")
    meta.add_argument("--github-output", type=Path)
    merge = sub.add_parser("assemble")
    merge.add_argument("--version", required=True)
    merge.add_argument("--inputs", type=Path, nargs=5, required=True,
                       metavar=("WINDOWS", "LINUX", "MACOS", "LINUX_ARM64", "WINDOWS_ARM64"))
    merge.add_argument("--changelog", type=Path, default=CHANGELOG)
    merge.add_argument("--out", type=Path, required=True)
    for flag in ("windows-signed", "macos-notarized", "macos-released"):
        merge.add_argument(f"--{flag}", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "check-meta":
            values = check_meta(args.version_file, args.changelog, args.tag)
            output = "".join(f"{key}={value}\n" for key, value in values.items())
            if args.github_output:
                with args.github_output.open("a", encoding="utf-8") as stream:
                    stream.write(output)
            else:
                print(output, end="")
        else:
            assemble(args.version, args.inputs, args.changelog, args.out,
                     windows_signed=args.windows_signed, macos_notarized=args.macos_notarized,
                     macos_released=args.macos_released)
    except (BuildError, OSError, ValueError, KeyError, TypeError, SyntaxError) as exc:
        print(f"发布校验失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

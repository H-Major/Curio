import plistlib

from antigravity_cli import desktop
from harness_plugins.antigravity.spec import desktop_only


def binary(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o700)
    return path


def test_linux_launcher_and_cli_priority(tmp_path, monkeypatch):
    folder = tmp_path / "applications"
    folder.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path))
    monkeypatch.setattr(desktop.Path, "home", lambda: tmp_path)
    monkeypatch.setattr("codex_programs.paths.search_dirs", list)
    monkeypatch.setattr(desktop, "package_entries", lambda _: [])
    monkeypatch.setattr("antigravity_cli.programs.entries", list)
    monkeypatch.setattr(
        desktop, "detected", lambda: any(map(desktop.executable, desktop.linux()))
    )
    app = tmp_path / "My Apps/antigravity-app"
    (folder / "antigravity.desktop").write_text(f'Exec="{app}" %U\n')
    assert not desktop_only()
    binary(app)
    assert desktop_only()
    cli = binary(tmp_path / "bin/agy")
    monkeypatch.setattr("antigravity_cli.programs.entries", lambda: [cli])
    assert not desktop_only()


def test_mac_bundle_identity_and_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "mac_apps", lambda: [tmp_path])
    contents = tmp_path / "Contents"
    binary(contents / "MacOS/Antigravity")
    for bundle, expected in [
        ("example.other", False),
        ("com.google.antigravity", True),
    ]:
        (contents / "Info.plist").write_bytes(
            plistlib.dumps(
                {"CFBundleIdentifier": bundle, "CFBundleExecutable": "Antigravity"}
            )
        )
        assert any(map(desktop.executable, desktop.mac())) == expected


def test_windows_standard_location(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = binary(tmp_path / "Programs/Antigravity/Antigravity.exe")
    assert next(p for p in desktop.windows() if p.is_file()) == path


def test_package_record_requires_live_entry(tmp_path):
    app = tmp_path / "bin/antigravity-app"
    (tmp_path / "antigravity-app.list").write_text(f"{app}\n")
    assert not any(map(desktop.executable, desktop.package_entries(tmp_path)))
    binary(app)
    assert any(map(desktop.executable, desktop.package_entries(tmp_path)))

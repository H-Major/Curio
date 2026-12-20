"""Only a deliberately selected offline 0012 installation may use legacy Codex."""

import sqlite3
from contextlib import closing, contextmanager
from unittest.mock import AsyncMock

import pytest

import backfill_titles as titles
from db import Settings, migrate


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "legacy #1"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("CURIOTREE_DATA", str(root))
    monkeypatch.delenv("CURIOTREE_UPGRADE_LEGACY", raising=False)
    monkeypatch.setattr(
        titles,
        "replace_titles",
        AsyncMock(side_effect=AssertionError("unexpected legacy access")),
    )
    return root


@pytest.mark.parametrize("value", [None, "relative"])
async def test_no_fallback(legacy, monkeypatch, value):
    if value:
        monkeypatch.setenv("CURIOTREE_DATA", value)
    else:
        monkeypatch.delenv("CURIOTREE_DATA")
    with pytest.raises(titles.LaunchError, match="显式"):
        await titles.main()


@pytest.mark.parametrize(
    "marker",
    [
        ".identity.lock",
        ".identity.secret",
        "system.sqlite3",
        ".curio-identity-init",
        titles.SOURCE_HOLD,
        titles.RECOVERY_HOLD,
    ],
)
async def test_reject_account_even_with_retained_legacy_library(
    legacy, marker, monkeypatch
):
    (legacy / marker).touch()
    for root in (legacy, legacy / "users" / "test"):
        root.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("CURIOTREE_DATA", str(root))
        (root / "learning.sqlite3").touch()
        with pytest.raises(titles.LaunchError, match="账号实例"):
            await titles.main()
        assert not (root / ".launcher").exists()


async def test_no_database_creation_or_owned_library(legacy, monkeypatch):
    path = Settings().path
    with pytest.raises(titles.LaunchError):
        await titles.main()
    assert not path.exists()
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            "CREATE TABLE alembic_version(version_num TEXT); INSERT INTO alembic_version VALUES ('0013');"
        )
    with pytest.raises(titles.LaunchError, match="0012"):
        await titles.main()
    monkeypatch.setenv("CURIOTREE_UPGRADE_LEGACY", "true")
    with pytest.raises(titles.LaunchError, match="升级"):
        await titles.main()


async def test_exclusive_legacy_maintenance(legacy, monkeypatch):
    migrate(Settings().path)
    run = titles.control_directory(legacy)
    with titles.control_lock(run) as acquired:
        assert acquired
        with pytest.raises(titles.LaunchError, match="占用"):
            await titles.main()

    async def verify_locked(cfg):
        assert cfg.data == legacy
        with titles.control_lock(run) as acquired:
            assert not acquired

    operation = AsyncMock(side_effect=verify_locked)
    monkeypatch.setattr(titles, "replace_titles", operation)
    await titles.main()
    operation.assert_awaited_once()
    with titles.control_lock(run) as acquired:
        assert acquired


async def test_recheck_after_lock(legacy, monkeypatch):
    (legacy / "learning.sqlite3").touch()

    @contextmanager
    def acquired(run):
        (legacy / ".identity.lock").touch()
        yield True

    monkeypatch.setattr(titles, "control_lock", acquired)
    with pytest.raises(titles.LaunchError, match="账号实例"):
        await titles.main()


async def test_invalid_library_keeps_credentials_untouched(legacy):
    path = legacy / "learning.sqlite3"
    path.write_bytes(b"not a database")
    with pytest.raises(titles.LaunchError, match="版本"):
        await titles.main()
    assert path.read_bytes() == b"not a database"
    assert not (legacy / "codex-login").exists()


async def test_no_library_alias(legacy):
    original = legacy.parent / "retained.sqlite3"
    original.touch()
    (legacy / "learning.sqlite3").hardlink_to(original)
    with pytest.raises(titles.LaunchError, match="权限"):
        await titles.main()
    assert not (legacy / ".launcher").exists()

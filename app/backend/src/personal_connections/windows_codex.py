"""Check the native Codex installation's read-only sandbox group, never a Curio vault."""

from importlib import import_module
from pathlib import Path

from codex_programs.paths import host_auth_file
from identity.storage import windows_readers
from personal_credentials.safe import check, protected
from windows_files import pinned

_GROUP = "CodexSandboxUsers"
_USERS = ("CodexSandboxOffline", "CodexSandboxOnline")
_INHERITED = 0x10
_READ_EXECUTE = 0x1200A9  # FILE_GENERIC_READ | FILE_GENERIC_EXECUTE


def sandbox_sid():
    """Use local SIDs only. Never grant trust by comparing a display name."""
    security = import_module("win32security")
    computer = import_module("win32api").GetComputerName()

    def local(name, kind):
        sid, domain, actual = security.LookupAccountName(None, computer + "\\" + name)
        check(actual == kind and domain.casefold() == computer.casefold())
        return sid

    group = local(_GROUP, security.SidTypeAlias)
    expected = [local(name, security.SidTypeUser) for name in _USERS]
    entries, _, resume = import_module("win32net").NetLocalGroupGetMembers(
        None, _GROUP, 0
    )
    check(not resume and len(entries) == len(expected))
    check(all(any(entry["sid"] == sid for entry in entries) for sid in expected))
    return group


def check_grants(grants, path):
    if not grants:
        return
    # Only the default profile can have this CLI-managed, inherited ACE.
    check(path.parent == Path.home() / ".codex" and len(grants) == 1)
    (_, flags), mask, trustee = grants[0]
    check(flags == _INHERITED and mask == _READ_EXECUTE and trustee == sandbox_sid())


@protected
def read_profile(path: Path, limit: int) -> bytes:
    """Check permissions and read at most one regular file via the same pinned handle."""
    security = import_module("win32security")
    files = import_module("win32file")
    home = host_auth_file()
    check(path in (home, home.with_name("config.toml")))
    with pinned(path) as handle:

        def verify():
            info = security.GetSecurityInfo(
                handle,
                security.SE_FILE_OBJECT,
                security.OWNER_SECURITY_INFORMATION
                | security.DACL_SECURITY_INFORMATION,
            )
            check_grants(windows_readers(info), path)

        verify()
        size = files.GetFileSize(handle)
        minimum = 0 if path == home.with_name("config.toml") else 1
        check(minimum <= size <= limit)
        # Read past the expected EOF for an empty config on the same pinned handle.
        status, data = files.ReadFile(handle, size or 1)
        check(status == 0 and len(data) == size)
        verify()
        return data

"""One lock per instance. A connect-only local endpoint can only raise a window."""

import contextlib
import os
import socket
import sys
import threading
import time
from pathlib import Path

from .policy import Launch, private


@contextlib.contextmanager
def lock(path: Path, *, create=False):
    with path.open("a+b" if create else "r+b") as f:
        try:
            if os.name == "nt":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            yield False
        else:
            yield True


def running(launch: Launch) -> bool:
    if not launch.current():
        return False
    try:
        with lock(launch.run / "lock") as released:
            return not released
    except OSError:
        return False


def tray_running(launch: Launch) -> bool:
    if sys.platform != "win32" or not os.environ.get("CURIO_DESKTOP_SITE"):
        return False
    try:
        with lock(launch.run / "launcher.lock") as released:
            return not released and running(launch)
    except OSError:
        return False


def endpoint(launch: Launch) -> str:
    # Include the launch generation: stale operations cannot reach a new instance.
    name = f"curio-{launch.id}"
    if sys.platform == "win32":
        return "\\\\.\\pipe\\" + name
    base = private(Path("/tmp") / f"curio-{os.getuid()}")
    return str(base / name)


def _connect(address):
    if sys.platform == "win32":
        import win32file

        pipe = win32file.CreateFile(address, 0x80000000, 0, None, 3, 0, None)
        pipe.Close()
    else:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(0.2)
            client.connect(address)


def activate(launch: Launch) -> bool:
    address = endpoint(launch)
    for _ in range(60):
        if not launch.current():
            return False
        try:
            _connect(address)
            return True
        except OSError:
            time.sleep(0.05)
    return False


def _windows(address: str):
    import pywintypes
    import win32api
    import win32pipe
    import win32security as sec

    token = sec.OpenProcessToken(win32api.GetCurrentProcess(), 8)
    try:
        sid = sec.GetTokenInformation(token, sec.TokenUser)[0]
    finally:
        token.Close()
    acl = sec.ACL()
    acl.AddAccessAllowedAce(sec.ACL_REVISION, 0x10000000, sid)
    attrs = pywintypes.SECURITY_ATTRIBUTES()
    attrs.SECURITY_DESCRIPTOR.SetSecurityDescriptorDacl(True, acl, False)
    # FILE_FLAG_FIRST_PIPE_INSTANCE, PIPE_REJECT_REMOTE_CLIENTS
    pipe = win32pipe.CreateNamedPipe(
        address, win32pipe.PIPE_ACCESS_OUTBOUND | 0x80000, 0x08, 1, 64, 64, 500, attrs
    )

    def accept():
        try:
            win32pipe.ConnectNamedPipe(pipe, None)
        except pywintypes.error as exc:
            if exc.winerror not in (535, 232):  # already connected, already closed
                raise
        finally:
            with contextlib.suppress(pywintypes.error):
                win32pipe.DisconnectNamedPipe(pipe)

    return accept, pipe.Close


@contextlib.contextmanager
def owner(launch: Launch, focus):
    folder = private(launch.run / "desktop")
    with lock(folder / "lock", create=True) as acquired:
        if not acquired:
            yield False
            return
        address = endpoint(launch)
        if sys.platform == "win32":
            accept, close = _windows(address)
        else:
            Path(address).unlink(missing_ok=True)
            server = socket.socket(socket.AF_UNIX)
            server.bind(address)
            server.listen(4)

            def accept():
                client, _ = server.accept()
                with client:
                    if sys.platform == "darwin":
                        # getpeereid is available even on Python builds without
                        # a socket wrapper for Darwin's LOCAL_PEERCRED.
                        import ctypes

                        uid, gid = ctypes.c_uint(), ctypes.c_uint()
                        rc = ctypes.CDLL(None).getpeereid(
                            client.fileno(), ctypes.byref(uid), ctypes.byref(gid)
                        )
                        if rc or uid.value != os.getuid():
                            return False
                return True

            def close():
                server.close()
                Path(address).unlink(missing_ok=True)

        done = threading.Event()

        def listen():
            try:
                while not done.is_set():
                    if accept() is False:
                        continue
                    if done.is_set() or not launch.current():
                        return
                    focus()
            finally:
                close()

        thread = threading.Thread(target=listen, daemon=True)
        thread.start()
        try:
            yield True
        finally:
            # Closing a handle that is waiting in ConnectNamedPipe blocks.
            # Wake that thread and let it release its own handle.
            done.set()
            with contextlib.suppress(Exception):
                _connect(address)
            thread.join(timeout=1)

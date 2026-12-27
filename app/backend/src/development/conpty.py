"""ConPTY host. Only the disposable windows_worker process may call run()."""

import ctypes as c
import os
import struct
import subprocess
import threading
from contextlib import ExitStack
from ctypes import wintypes as w
from importlib import import_module


class Startup(c.Structure):
    _fields_ = [
        ("cb", w.DWORD),
        ("reserved", w.LPWSTR),
        ("desktop", w.LPWSTR),
        ("title", w.LPWSTR),
        ("x", w.DWORD),
        ("y", w.DWORD),
        ("width", w.DWORD),
        ("height", w.DWORD),
        ("cols", w.DWORD),
        ("rows", w.DWORD),
        ("fill", w.DWORD),
        ("flags", w.DWORD),
        ("show", w.WORD),
        ("reservedSize", w.WORD),
        ("reservedBytes", c.c_void_p),
        ("stdin", w.HANDLE),
        ("stdout", w.HANDLE),
        ("stderr", w.HANDLE),
        ("attributes", c.c_void_p),
    ]


class Process(c.Structure):
    _fields_ = [
        ("process", w.HANDLE),
        ("thread", w.HANDLE),
        ("pid", w.DWORD),
        ("tid", w.DWORD),
    ]


class Size(c.Structure):
    _fields_ = [("x", c.c_short), ("y", c.c_short)]


def shell(command):
    # Do not search the project directory for an interpreter.
    modern = os.path.join(os.environ["ProgramFiles"], "PowerShell", "7", "pwsh.exe")
    executable = (
        modern
        if os.path.isfile(modern)
        else os.path.join(
            os.environ["SystemRoot"],
            "System32",
            "WindowsPowerShell",
            "v1.0",
            "powershell.exe",
        )
    )
    args = [executable, "-NoLogo", "-NoProfile"]
    if command:
        args += ["-Command", command]
    return args


def launch(kernel, console, command, stack):
    size = c.c_size_t()
    kernel.InitializeProcThreadAttributeList(None, 1, 0, c.byref(size))
    attributes = c.create_string_buffer(size.value)
    if not kernel.InitializeProcThreadAttributeList(attributes, 1, 0, c.byref(size)):
        raise OSError("Cannot allocate console attributes")
    stack.callback(kernel.DeleteProcThreadAttributeList, attributes)
    if not kernel.UpdateProcThreadAttribute(
        attributes, 0, 0x00020016, console, c.sizeof(console), None, None
    ):
        raise OSError("Cannot assign pseudo console")
    startup = Startup(cb=c.sizeof(Startup), attributes=c.addressof(attributes))
    process = Process()
    args = shell(command)
    line = c.create_unicode_buffer(subprocess.list2cmdline(args))
    # This worker hosts just one console. Let its chosen PowerShell build its
    # own module path instead of inheriting another edition's PSReadLine.
    os.environ.pop("PSModulePath", None)
    # Conhost must own the shell's stdio. The helper's CRT fds still carry
    # frames and output, but must never become the shell's standard handles.
    for stream in (-10, -11, -12):
        kernel.SetStdHandle(stream, None)
    if not kernel.CreateProcessW(
        args[0],
        line,
        None,
        None,
        False,
        0x00080000,
        None,
        None,
        c.byref(startup),
        c.byref(process),
    ):
        raise OSError("Cannot create shell")
    kernel.CloseHandle(w.HANDLE(process.thread))
    handle = w.HANDLE(process.process)
    stack.callback(kernel.CloseHandle, handle)
    return handle


def run(command, cols, rows):
    pipe = import_module("win32pipe")
    file = import_module("win32file")
    kernel = import_module("ctypes").WinDLL("kernel32", use_last_error=True)
    with ExitStack() as stack:
        reader, writer = pipe.CreatePipe(None, 0)
        output, sink = pipe.CreatePipe(None, 0)
        for handle in (reader, writer, output, sink):
            stack.callback(handle.Close)
        console = w.HANDLE()
        if kernel.CreatePseudoConsole(
            Size(cols, rows),
            w.HANDLE(int(reader)),
            w.HANDLE(int(sink)),
            0,
            c.byref(console),
        ):
            raise OSError("Cannot create pseudo console")
        reader.Close()
        sink.Close()
        try:
            child = launch(kernel, console, command, stack)
        except BaseException:
            kernel.ClosePseudoConsole(console)
            raise

        def drain():
            try:
                while data := file.ReadFile(output, 65536)[1]:
                    os.write(1, data)
            except import_module("pywintypes").error:
                pass

        def receive():
            # Use raw reads. A daemon blocked on buffered stdin during shutdown
            # would keep Python's stream lock and lose the terminal exit code.
            def read(count):
                buf = bytearray()
                while len(buf) < count:
                    piece = os.read(0, count - len(buf))
                    if not piece:
                        raise EOFError
                    buf.extend(piece)
                return buf

            try:
                while True:
                    x, y, count = struct.unpack("<HHI", read(8))
                    if x and y:
                        kernel.ResizePseudoConsole(console, Size(x, y))
                    if count:
                        file.WriteFile(writer, bytes(read(count)))
            except (OSError, EOFError, import_module("pywintypes").error):
                pass

        os.write(1, b"+")
        pump = threading.Thread(target=drain)
        pump.start()
        threading.Thread(target=receive, daemon=True).start()
        try:
            kernel.WaitForSingleObject(child, -1)
            code = w.DWORD()
            if not kernel.GetExitCodeProcess(child, c.byref(code)):
                raise OSError("Cannot determine shell status")
            return code.value
        finally:
            kernel.ClosePseudoConsole(console)
            pump.join()

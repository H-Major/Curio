"""Embed the generated multi-size ICO in the staged Windows launcher."""

import struct
import sys
from pathlib import Path

import win32api
import win32con


def embed_icon(launcher: Path, icon: Path) -> None:
    data = icon.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    if reserved or kind != 1 or not count:
        raise ValueError("Invalid Windows icon directory")

    # RT_GROUP_ICON replaces each ICO image offset with a 16-bit resource ID.
    group = bytearray(data[:6])
    handle = win32api.BeginUpdateResource(str(launcher), False)
    try:
        for index in range(count):
            entry = 6 + index * 16
            size, offset = struct.unpack_from("<II", data, entry + 8)
            if not size or offset < 6 + count * 16 or offset + size > len(data):
                raise ValueError("Invalid Windows icon image bounds")
            resource_id = index + 1
            group.extend(data[entry : entry + 12])
            group.extend(struct.pack("<H", resource_id))
            win32api.UpdateResource(
                handle, win32con.RT_ICON, resource_id, data[offset : offset + size], 0
            )
        win32api.UpdateResource(handle, win32con.RT_GROUP_ICON, 1, bytes(group), 0)
    except BaseException:
        win32api.EndUpdateResource(handle, True)
        raise
    win32api.EndUpdateResource(handle, False)


if __name__ == "__main__":
    embed_icon(Path(sys.argv[1]), Path(sys.argv[2]))

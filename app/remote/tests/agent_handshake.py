"""Exercise the packaged pipe with the platform binary, no site or login."""

import json
import struct
import subprocess
import sys
import uuid


def verify_agent(path):
    header = struct.Struct("!IBBH16sIIQ")
    data = dict(
        agent_generation=str(uuid.uuid4()), identity_generation=str(uuid.uuid4())
    )
    nonce = str(uuid.uuid4())
    version = dict(
        wire_major=1,
        wire_minor=0,
        api_protocol_major=1,
        api_protocol_minor=0,
        app_version="fixture",
        features=["p2p_ice_v1","path_resume_v1"],
    )
    requests = [
        ("ipc.hello", dict(instance_nonce=nonce, version=version)),
        ("ipc.stop", dict(reason="shutdown")),
    ]
    raw = bytearray()
    ids = []
    for kind, body in requests:
        ids.append(str(uuid.uuid4()))
        payload = json.dumps(dict(type=kind, id=ids[-1], data=data | body)).encode()
        raw.extend(
            header.pack(len(payload) + 36, 1, 0, 0, bytes(16), 0, 0, 0) + payload
        )
    result = subprocess.run(
        [path], input=raw, stdout=subprocess.PIPE, timeout=10, check=True
    )
    buf = result.stdout
    for key, status in zip(ids, (200, 204)):
        length, *fields = header.unpack_from(buf)
        if fields != [1, 0, 0, bytes(16), 0, 0, 0]:
            raise ValueError("invalid agent response header")
        response = json.loads(buf[40 : length + 4])
        buf = buf[length + 4 :]
        if (
            response["type"] != "ipc.response"
            or response["reply_to"] != key
            or response["data"]["status"] != status
            or not data.items() <= response["data"].items()
        ):
            raise ValueError("invalid agent response")
        if status == 200 and response["data"]["body"]["instance_nonce"] != nonce:
            raise ValueError("invalid handshake")
    if buf:
        raise ValueError("unexpected agent output")


if __name__ == "__main__":
    verify_agent(sys.argv[1])

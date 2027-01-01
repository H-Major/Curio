"""Decode independent WebCodecs segments. Never accept arbitrary media containers."""

from db import Fault, require

PACKET_SAMPLES = 320  # 20 ms at 16 kHz
PRE_SKIP = 104  # 6.5 ms Opus lookahead


def decode_opus(data: bytes) -> bytes:
    from ruopus import OpusDecoder, OpusError

    samples = int.from_bytes(data[:4], "little")
    require(0 < samples <= 320000, "VALIDATION_ERROR", 422)
    decoder = OpusDecoder(1, sample_rate=16000)
    pcm = bytearray()
    offset = 4
    for _ in range(0, samples + PRE_SKIP, PACKET_SAMPLES):
        size = int.from_bytes(data[offset : offset + 2], "little")
        offset += 2
        require(
            0 < size <= 1275 and offset + size <= len(data), "VALIDATION_ERROR", 422
        )
        try:
            frame = decoder.decode_packet_i16(data[offset : offset + size])
        except OpusError:
            raise Fault("VALIDATION_ERROR", 422) from None
        require(len(frame) == PACKET_SAMPLES, "VALIDATION_ERROR", 422)
        pcm.extend(frame.astype("<i2", copy=False).tobytes())
        offset += size
    require(offset == len(data), "VALIDATION_ERROR", 422)
    return bytes(pcm[PRE_SKIP * 2 : (PRE_SKIP + samples) * 2])

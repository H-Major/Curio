"""CPU-only child. Read length-prefixed PCM, write one JSON string per result."""

import json
import sys
from pathlib import Path

import numpy as np
import sherpa_onnx as so


class SenseVoice:
    def __init__(self, root: Path):
        self.recognizer = so.OfflineRecognizer.from_sense_voice(
            model=str(root / "model.int8.onnx"),
            tokens=str(root / "tokens.txt"),
            provider="cpu",
            num_threads=2,
            use_itn=True,
            language="auto",
        )
        config = so.VadModelConfig()
        config.silero_vad.model = str(root / "silero_vad.onnx")
        config.silero_vad.min_speech_duration = 0.15
        self.vad = so.VoiceActivityDetector(config, buffer_size_in_seconds=25)

    def transcribe(self, pcm: bytes) -> str:
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        # Keep the original endpoints for recognition. The detector only gates silence.
        self.vad.reset()
        for start in range(0, len(samples), 512):
            self.vad.accept_waveform(samples[start : start + 512])
        self.vad.flush()
        speech = not self.vad.empty()
        self.vad.reset()
        if not speech:
            return ""
        stream = self.recognizer.create_stream()
        stream.accept_waveform(16000, samples)
        self.recognizer.decode_stream(stream)
        return stream.result.text.strip()


if __name__ == "__main__":
    engine = SenseVoice(Path(sys.argv[1]))
    reader = sys.stdin.buffer
    while header := reader.read(4):
        count = int.from_bytes(header, "little")
        if len(header) != 4 or not 0 < count <= 640000:
            break
        audio = reader.read(count)
        if len(audio) != count:
            break
        print(json.dumps(engine.transcribe(audio)), flush=True)
        del audio

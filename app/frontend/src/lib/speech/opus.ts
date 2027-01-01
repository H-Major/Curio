// A segment is independently decodable. At 16 kHz each 20 ms packet carries
// 320 samples. Pad through Opus's 6.5 ms lookahead so the final syllable survives.
const samplesPerPacket = 320;
const preSkip = 104;
const config: AudioEncoderConfig = {
  codec: 'opus',
  numberOfChannels: 1,
  sampleRate: 16000,
  bitrate: 24000,
  opus: { format: 'opus', frameDuration: 20000 },
};

export async function encodeOpus(
  pcm: ArrayBuffer,
  signal: AbortSignal,
): Promise<ArrayBuffer | null> {
  if (typeof AudioEncoder === 'undefined' || typeof AudioData === 'undefined') return null;
  const samples = pcm.byteLength / 2;
  const count = Math.ceil((samples + preSkip) / samplesPerPacket);
  const padded = new Uint8Array(count * samplesPerPacket * 2);
  padded.set(new Uint8Array(pcm));
  const packets: EncodedAudioChunk[] = [];
  let encoder: AudioEncoder | undefined;
  let timer: number | undefined;
  const close = () => {
    if (encoder && encoder.state !== 'closed') encoder.close();
  };
  try {
    signal.throwIfAborted();
    encoder = new AudioEncoder({
      output: (chunk) => packets.push(chunk),
      error: () => {}, // WebCodecs also rejects flush on codec errors.
    });
    encoder.configure(config);
    const data = new AudioData({
      data: padded,
      format: 's16',
      sampleRate: config.sampleRate,
      numberOfChannels: 1,
      numberOfFrames: padded.length / 2,
      timestamp: 0,
    });
    try {
      encoder.encode(data);
    } finally {
      data.close();
    }
    signal.addEventListener('abort', close, { once: true });
    timer = window.setTimeout(close, 1500);
    await encoder.flush();
    if (packets.length < count) return null;
    // Some encoders flush an extra padding packet. Keep only the expected frames.
    const frames = packets.slice(0, count);
    const size = frames.reduce((n, frame) => n + 2 + frame.byteLength, 4);
    if (size >= pcm.byteLength) return null;
    const result = new DataView(new ArrayBuffer(size));
    result.setUint32(0, samples, true);
    let offset = 4;
    for (const frame of frames) {
      if (!frame.byteLength || frame.byteLength > 1275) return null;
      result.setUint16(offset, frame.byteLength, true);
      frame.copyTo(new Uint8Array(result.buffer, offset + 2, frame.byteLength));
      offset += 2 + frame.byteLength;
    }
    return result.buffer;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', close);
    close();
  }
}

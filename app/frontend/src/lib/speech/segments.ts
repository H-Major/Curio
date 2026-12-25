// Find pauses cheaply in the browser. Silero checks speech in the worker.
// Keep the full signal even at low volume. Bound requests to 16 seconds each.
export class SpeechSegments {
  private samples = new Int16Array(16000 * 16);
  private length = 0;
  private quiet = 0;
  private voiced = 0;

  constructor(private readonly emit: (audio: ArrayBuffer) => void) {}

  add(frame: Int16Array) {
    let sum = 0;
    for (const value of frame) sum += value * value;
    const level = Math.sqrt(sum / frame.length) / 32768;
    if (level >= 0.012) {
      this.voiced += frame.length;
      this.quiet = 0;
    } else this.quiet += frame.length;
    this.samples.set(frame, this.length);
    this.length += frame.length;
    if (
      this.length === this.samples.length ||
      (this.length >= 24000 && this.voiced >= 2400 && this.quiet >= 8800)
    )
      this.flush();
    return level;
  }

  flush() {
    if (!this.length) return;
    const pcm = new DataView(new ArrayBuffer(this.length * 2));
    for (let i = 0; i < this.length; i++) pcm.setInt16(i * 2, this.samples[i], true);
    this.length = this.quiet = this.voiced = 0;
    this.emit(pcm.buffer);
  }
}

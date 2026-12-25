/* global sampleRate */
// Loaded as an AudioWorklet module, never executed in the page.
// Integrate the input over each output sample, retaining the fractional phase
// across render blocks (notably 44.1 kHz). Deliver 50 ms frames without audio output.
class Microphone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Int16Array(800);
    this.index = 0;
    this.sum = 0;
    this.phase = 0;
    this.closed = false;
    this.port.onmessage = () => {
      this.closed = true;
      if (this.index) this.port.postMessage(this.frame.slice(0, this.index));
      this.port.postMessage(null);
    };
  }

  process(inputs) {
    if (this.closed) return false;
    const mono = inputs[0]?.[0];
    if (!mono) return true;
    for (const sample of mono) {
      let remaining = 16000;
      while (remaining > 0) {
        const weight = Math.min(sampleRate - this.phase, remaining);
        this.sum += sample * weight;
        this.phase += weight;
        remaining -= weight;
        if (this.phase >= sampleRate) {
          const value = Math.round((this.sum / sampleRate) * 32768);
          this.frame[this.index++] = Math.max(-32768, Math.min(32767, value));
          this.sum = 0;
          this.phase = 0;
          if (this.index === this.frame.length) {
            this.port.postMessage(this.frame);
            this.index = 0;
          }
        }
      }
    }
    return true;
  }
}
registerProcessor('curio-microphone', Microphone);

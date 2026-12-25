// Audio never leaves this tab until the caller explicitly submits a segment.
type Frame = (samples: Int16Array) => void;
export class CaptureError extends Error {}

async function bounded<T>(work: Promise<T>, signal: AbortSignal, ms: number, message: string) {
  let timer: number | undefined;
  let abort: () => void;
  const limit = new Promise<never>((_, reject) => {
    abort = () => reject(new DOMException('', 'AbortError'));
    timer = window.setTimeout(() => reject(new CaptureError(message)), ms);
    signal.addEventListener('abort', abort, { once: true });
    if (signal.aborted) abort();
  });
  try {
    return await Promise.race([work, limit]);
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', abort!);
  }
}

// Only cache a suspended, disconnected context with its processor module loaded.
// Each new recording still requests a fresh stream and creates fresh audio nodes.
let idle: AudioContext | undefined;
let expiry: number | undefined;
function takeIdle() {
  const context = idle;
  idle = undefined;
  clearTimeout(expiry);
  window.removeEventListener('pagehide', discardIdle);
  return context;
}
function discardIdle() {
  void takeIdle()
    ?.close()
    .catch(() => {});
}
function park(context: AudioContext) {
  discardIdle();
  idle = context;
  window.addEventListener('pagehide', discardIdle, { once: true });
  expiry = window.setTimeout(discardIdle, 60_000);
  void context.suspend().catch(() => {
    if (idle === context) discardIdle();
  });
}

// MediaRecorder doesn't require a running playback context. Decode only after
// stopping, in memory, and feed the same 50 ms PCM frames to the segmenter.
async function decode(chunks: Blob[], signal: AbortSignal, frame: Frame) {
  if (!chunks.length) return;
  const bytes = await new Blob(chunks).arrayBuffer();
  signal.throwIfAborted();
  const audio = await new OfflineAudioContext(1, 1, 16000).decodeAudioData(bytes);
  signal.throwIfAborted();
  const channels = Array.from({ length: audio.numberOfChannels }, (_, i) =>
    audio.getChannelData(i),
  );
  for (let offset = 0; offset < audio.length; offset += 800) {
    const block = new Int16Array(Math.min(800, audio.length - offset));
    for (let i = 0; i < block.length; i++) {
      let sum = 0;
      for (const channel of channels) sum += channel[offset + i];
      const sample = Math.round((sum * 32768) / channels.length);
      block[i] = Math.max(-32768, Math.min(32767, sample));
    }
    frame(block);
  }
}

export async function capture(
  signal: AbortSignal,
  frame: Frame,
  interrupted: () => void,
  held = false,
) {
  if (!navigator.mediaDevices?.getUserMedia)
    throw new DOMException('Audio capture unavailable', 'NotSupportedError');
  signal.throwIfAborted();
  let stream: MediaStream | undefined;
  let context: AudioContext | undefined;
  let source: MediaStreamAudioSourceNode | undefined;
  let node: AudioWorkletNode | undefined;
  let recorder: MediaRecorder | undefined;
  let complete: (() => void) | undefined;
  let closing = false;
  let disposed = false;
  const ended = () => {
    if (!closing) interrupted();
  };
  const stopTracks = () => {
    stream?.getTracks().forEach((track) => track.stop());
    stream = undefined;
  };

  function dispose(reuse = false) {
    if (disposed) return;
    disposed = closing = true;
    signal.removeEventListener('abort', cancel);
    if (recorder && recorder.state !== 'inactive') recorder.stop();
    stopTracks();
    source?.disconnect();
    if (node) {
      node.port.onmessage = null;
      node.port.close();
      node.disconnect();
    }
    if (context) {
      if (reuse) park(context);
      else void context.close().catch(() => {});
    }
    complete?.();
  }
  const cancel = () => dispose();
  signal.addEventListener('abort', cancel, { once: true });

  try {
    const mic = navigator.mediaDevices
      .getUserMedia({ audio: { channelCount: 1 } })
      .then((value) => {
        stream = value;
        if (closing) stopTracks();
        else
          value
            .getAudioTracks()
            .forEach((track) => track.addEventListener('ended', ended, { once: true }));
        return value;
      });
    const available = !!window.AudioContext && !!window.AudioWorkletNode;
    let audioError = '浏览器未能启动音频，请轻点麦克风重试。';
    const cached = available ? takeIdle() : undefined;
    context = cached;
    // Preserve the click's user activation. A timer-fired hold must instead
    // wait for live microphone capture before trying to resume Web Audio.
    if (available && !held) {
      try {
        context = cached ?? new AudioContext();
        void context.resume().catch(() => {});
      } catch {
        /* A fresh context can also be created after permission. */
      }
    }
    const live = await bounded(mic, signal, 15000, '打开麦克风超时，请检查站点麦克风权限。');
    signal.throwIfAborted();
    if (available) {
      try {
        context ??= cached ?? new AudioContext();
        if (held || context.state !== 'running') {
          await bounded(context.resume(), signal, 300, audioError);
        }
        signal.throwIfAborted();
        if (!cached) {
          audioError = '录音组件加载失败，请检查网络后重试。';
          const module = new URL('./pcm.worklet.js?no-inline', import.meta.url);
          module.search = '';
          await bounded(context.audioWorklet.addModule(module), signal, 5000, audioError);
          signal.throwIfAborted();
        }
        node = new AudioWorkletNode(context, 'curio-microphone', {
          numberOfOutputs: 0,
          channelCount: 1,
          channelCountMode: 'explicit',
        });
        node.onprocessorerror = ended;
        node.port.onmessage = ({ data }) => {
          if (disposed) return;
          if (data === null) complete?.();
          else frame(data);
        };
        source = context.createMediaStreamSource(live);
        source.connect(node);
        return async function finish() {
          closing = true;
          stopTracks();
          await new Promise<void>((resolve) => {
            const timeout = window.setTimeout(resolve, 350);
            complete = () => {
              clearTimeout(timeout);
              resolve();
            };
            node?.port.postMessage('flush');
          });
          dispose(true);
        };
      } catch {
        signal.throwIfAborted();
        source?.disconnect();
        node?.port.close();
        node?.disconnect();
        node = undefined;
        void context?.close().catch(() => {});
        context = undefined;
      }
    }

    if (!window.MediaRecorder || !window.OfflineAudioContext) throw new CaptureError(audioError);
    const chunks: Blob[] = [];
    const native = new MediaRecorder(live);
    recorder = native;
    const stopped = new Promise<void>((resolve) => {
      complete = resolve;
      native.onstop = () => {
        resolve();
        ended();
      };
    });
    recorder.ondataavailable = (event) => {
      if (!disposed && event.data.size) chunks.push(event.data);
    };
    recorder.onerror = ended;
    recorder.start();
    return async function finishNative() {
      closing = true;
      native.stop();
      stopTracks();
      const message = '浏览器未能读取录音，请轻点麦克风重新录制。';
      try {
        await bounded(stopped, signal, 3000, message);
        signal.throwIfAborted();
        await bounded(decode(chunks, signal, frame), signal, 10000, message);
      } catch {
        throw new CaptureError(message);
      } finally {
        dispose();
      }
    };
  } catch (error) {
    dispose();
    throw error;
  }
}

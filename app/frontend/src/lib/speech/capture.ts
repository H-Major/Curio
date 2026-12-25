// Audio never leaves this tab until the caller explicitly submits a segment.
export async function capture(
  signal: AbortSignal,
  frame: (samples: Int16Array) => void,
  interrupted: () => void,
) {
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext || !window.AudioWorkletNode)
    throw new DOMException('Audio capture unavailable', 'NotSupportedError');

  const context = new AudioContext();
  let stream: MediaStream | undefined;
  let node: AudioWorkletNode | undefined;
  let complete: (() => void) | undefined;
  let closing = false;
  const ended = () => {
    if (!closing) interrupted();
  };
  const stopTracks = () => stream?.getTracks().forEach((track) => track.stop());

  function dispose() {
    closing = true;
    signal.removeEventListener('abort', dispose);
    stopTracks();
    if (node) {
      node.port.close();
      node.disconnect();
    }
    if (context.state !== 'closed') void context.close().catch(() => {});
    complete?.();
  }
  signal.addEventListener('abort', dispose, { once: true });
  try {
    // Force a same-origin fingerprinted asset in both public bundles (CSP).
    const module = new URL('./pcm.worklet.js?no-inline', import.meta.url);
    module.search = '';
    const mic = navigator.mediaDevices
      .getUserMedia({ audio: { channelCount: 1 } })
      .then((value) => {
        stream = value;
        if (closing) stopTracks();
        else
          stream
            .getAudioTracks()
            .forEach((track) => track.addEventListener('ended', ended, { once: true }));
        return value;
      });
    const [source] = await Promise.all([
      mic,
      context.resume(),
      context.audioWorklet.addModule(module),
    ]);
    signal.throwIfAborted();
    node = new AudioWorkletNode(context, 'curio-microphone', {
      numberOfOutputs: 0,
      channelCount: 1,
      channelCountMode: 'explicit',
    });
    node.onprocessorerror = ended;
    node.port.onmessage = ({ data }) => {
      if (signal.aborted) return;
      if (data === null) complete?.();
      else frame(data);
    };
    context.createMediaStreamSource(source).connect(node);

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
      dispose();
    };
  } catch (error) {
    dispose();
    throw error;
  }
}

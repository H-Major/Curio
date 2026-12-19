import { relative, sep } from 'node:path';
import { clearTimeout, setTimeout } from 'node:timers';
import { InputsChanged, prepareBundle } from './launcherBundle.mjs';

export function sourceWatch(root) {
  return {
    followSymlinks: false,
    ignored(path) {
      const name = relative(root, path);
      const first = name.split(sep, 1)[0];
      return name !== '' && name !== 'index.html' && first !== 'src' && first !== 'public';
    },
  };
}

// The Vite watcher is shared with the launcher, but HMR remains disabled.
// Discard intermediate results even when an edit races a cache hit.
export function watchBundle(server, currentId, publish, prepare = prepareBundle) {
  const { watcher, config } = server;
  let closed = false;
  let timer;
  let controller;
  let running;

  function schedule() {
    if (closed) return;
    clearTimeout(timer);
    // Cancel a superseded build, then let it release the cache lock before retrying.
    if (controller) return controller.abort();
    timer = setTimeout(() => {
      controller = new globalThis.AbortController();
      running = rebuild(controller.signal);
    }, 350);
  }

  async function rebuild(signal) {
    let retry = false;
    try {
      const next = await prepare({ root: config.root, currentId, signal });
      if (next && !signal.aborted) {
        publish(next);
        currentId = next.id;
      }
    } catch (error) {
      if (error instanceof InputsChanged) retry = true;
      else if (!signal.aborted) {
        config.logger.error(
          `前端自动构建失败，继续使用原版本。修复并保存后重试。\n${error.message}`,
        );
      }
    } finally {
      controller = undefined;
      if (retry || signal.aborted) schedule();
    }
  }

  watcher.on('all', schedule);
  // Cover edits between preparation, Vite configuration and the initial directory scan.
  watcher.once('ready', schedule);
  schedule();
  return () => {
    closed = true;
    watcher.off('all', schedule);
    watcher.off('ready', schedule);
    clearTimeout(timer);
    controller?.abort();
    return running;
  };
}

import { type Link, type Gateway, idPath, RemoteError } from './protocol';
import type { mount } from './mount';

export interface Bundle {
  mount: number;
  build_id: string;
  projection_id: string;
  api_protocol_major: number;
  entry: string;
  styles: string[];
  assets: { path: string; mime: string; size: number }[];
}

function incompatible(): never {
  throw new RemoteError(426, 'PROJECTION_INCOMPATIBLE');
}
export function checkBundle(link: Link, bundle: Bundle) {
  if (
    link.renderer !== 'host' ||
    link.state !== 'ready' ||
    bundle.mount !== 1 ||
    !link.build_id ||
    !link.projection_id ||
    bundle.build_id !== link.build_id ||
    bundle.projection_id !== link.projection_id ||
    bundle.api_protocol_major !== link.peer_version?.api_protocol_major ||
    !Array.isArray(bundle.assets) ||
    !Array.isArray(bundle.styles)
  )
    incompatible();
  function asset(path: string, kind: 'module' | 'style') {
    if (
      !/^assets\/[a-zA-Z0-9._-]+$/.test(path) ||
      !bundle.assets.some(
        (a) =>
          a.path === path &&
          (kind === 'style'
            ? a.mime === 'text/css'
            : ['application/javascript', 'text/javascript'].includes(a.mime)),
      )
    )
      incompatible();
  }
  asset(bundle.entry, 'module');
  for (const path of bundle.styles) asset(path, 'style');
}

function stylesheet(shadow: ShadowRoot, path: string) {
  return new Promise<void>((resolve, reject) => {
    const style = document.createElement('link');
    style.rel = 'stylesheet';
    style.href = path;
    style.onload = () => resolve();
    style.onerror = () => reject(new Error('样式暂不可用'));
    shadow.append(style);
  });
}

export async function loadBundle(
  gateway: Gateway,
  link: Link,
  shadow: ShadowRoot,
  live: () => boolean,
): Promise<typeof mount> {
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const bundle = await gateway.call<Bundle>('/links/' + idPath(link.link_id) + '/bundle');
      if (!live()) throw new DOMException('', 'AbortError');
      checkBundle(link, bundle);
      const base = gateway.base + '/bundles/' + idPath(bundle.build_id) + '/';
      shadow.replaceChildren();
      const url = base + bundle.entry + (attempt ? '?retry=1' : '');
      const [mod] = await Promise.all([
        import(/* @vite-ignore */ url),
        ...bundle.styles.map((path) => stylesheet(shadow, base + path)),
      ]);
      if (!live()) throw new DOMException('', 'AbortError');
      if (typeof mod.mount !== 'function') incompatible();
      return mod.mount;
    } catch (e) {
      if (attempt || !live() || (e instanceof RemoteError && ![404, 503].includes(e.status)))
        throw e;
    }
  }
  return incompatible();
}

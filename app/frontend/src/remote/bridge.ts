import type { Tab } from './connection';
import type { Controls } from './controller';
import type { MountOptions } from './mount';
import { checkedBase, type Activity } from './scope';
import { readLocalPrefs } from '@/stores/settings';

type Appearance = Record<string, string | number>;
export interface PortalBridgeV1 {
  readonly version: 1;
  readonly machineId: string;
  readonly apiMajor: number;
  request(path: string, init?: RequestInit): Promise<Response>;
  openSocket(
    events: (text: string) => void,
    closed: (code: number) => void,
  ): Promise<{ send(text: string): void; close(): void }>;
  workspace(): Promise<{ library_id: string; user: unknown; permissions: string[] }>;
  appearance(): Readonly<Appearance>;
  onAppearance(change: () => void): () => void;
  setAppearance(patch: Appearance): void;
  showMachines(anchor: HTMLElement): void;
  close(): void;
}

function businessPath(path: string) {
  const segments = path.split('?')[0].split('/');
  if (
    !path.startsWith('/') ||
    segments
      .slice(1)
      .some((part) => !part || /^\.{1,2}$/.test(part) || !/^[-a-zA-Z0-9_.~]+$/.test(part)) ||
    /[\\#\s]/.test(path)
  )
    throw new TypeError('无效业务路径');
  return path;
}

/** V1 is the public surface. The typed endpoint and presentation hooks are
 * retained as adapters for Curio's built-in workspace. */
export function portalBridge(
  tab: Tab,
  controls: Controls,
  signal: AbortSignal,
): PortalBridgeV1 & MountOptions {
  const endpoint = tab.endpoint!;
  const major = tab.link!.peer_version!.api_protocol_major;
  const generation = tab.generation;
  const active = () => {
    if (signal.aborted || tab.generation !== generation || tab.endpoint !== endpoint)
      throw new DOMException('工作区已关闭', 'AbortError');
  };
  const base = () => {
    active();
    if (!endpoint.available.value || tab.link?.state !== 'ready') throw new Error('工作区离线');
    return checkedBase(endpoint.base);
  };
  const visibleAppearance = () => {
    const { theme, accentColor, customAccentColor, markdownTheme, fontSize, chatWidth } =
      readLocalPrefs(endpoint.appearance?.read() ?? null);
    return { theme, accentColor, customAccentColor, markdownTheme, fontSize, chatWidth };
  };
  return {
    version: 1,
    machineId: tab.id,
    apiMajor: major,
    endpoint,
    controls,
    async request(path, init = {}) {
      const url = base();
      const method = (init.method ?? 'GET').toUpperCase();
      if (!['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].includes(method))
        throw new TypeError('无效方法');
      const headers = new Headers(init.headers);
      headers.delete('Authorization');
      headers.delete('X-CSRF-Token');
      headers.set('X-Session-Id', endpoint.session.session.id);
      headers.set('X-Library-Id', endpoint.library);
      headers.set('X-Curio-View', endpoint.view);
      if (method !== 'GET') headers.set('X-CSRF-Token', endpoint.session.csrf_token);
      const response = await fetch(url + businessPath(path), {
        method,
        headers,
        body: init.body,
        signal: init.signal ? AbortSignal.any([signal, init.signal]) : signal,
        mode: 'same-origin',
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        referrerPolicy: method === 'GET' ? 'no-referrer' : 'strict-origin',
      });
      if (base() !== url) throw new DOMException('目标已切换', 'AbortError');
      return response;
    },
    openSocket(events, closed) {
      return new Promise((resolve, reject) => {
        const target = base();
        const socket = new WebSocket('wss://' + location.host + target + '/ws');
        let ready = false;
        const close = () => socket.close();
        const timer = setTimeout(close, 5000);
        signal.addEventListener('abort', close, { once: true });
        socket.onopen = () =>
          socket.send(
            JSON.stringify({
              type: 'auth',
              view_id: endpoint.view,
              library_id: endpoint.library,
              machine_activity: 1,
              session_id: endpoint.session.session.id,
              csrf_token: endpoint.session.csrf_token,
            }),
          );
        socket.onmessage = ({ data }) => {
          try {
            if (typeof data !== 'string' || base() !== target) return close();
            const msg = JSON.parse(data);
            if (msg.library_id !== undefined && msg.library_id !== endpoint.library) return close();
            if (!ready) {
              if (msg.type !== 'auth.ok' || msg.library_id !== endpoint.library) return close();
              ready = true;
              clearTimeout(timer);
              resolve({
                send(text) {
                  if (base() === target) socket.send(text);
                },
                close,
              });
              return;
            }
            if (msg.type === 'machine.activity') {
              if (!endpoint.activity.value || msg.revision >= endpoint.activity.value.revision)
                endpoint.activity.value = msg as Activity;
            }
            events(data);
          } catch {
            close();
          }
        };
        socket.onclose = ({ code }) => {
          clearTimeout(timer);
          signal.removeEventListener('abort', close);
          if (!ready) reject(new Error('工作区认证失败'));
          else if (!signal.aborted) closed(code);
        };
      });
    },
    async workspace() {
      base();
      if (!tab.info || tab.info.library_id !== endpoint.library) throw new Error('工作区已变更');
      return {
        library_id: endpoint.library,
        user: { ...tab.info.user },
        permissions: [...tab.info.permissions],
      };
    },
    appearance: () => {
      active();
      return visibleAppearance();
    },
    onAppearance(change) {
      active();
      const off = endpoint.appearance?.subscribe(change) ?? (() => {});
      signal.addEventListener('abort', off, { once: true });
      return off;
    },
    setAppearance(patch) {
      active();
      const next: Appearance = visibleAppearance();
      for (const k of Object.keys(next)) if (Object.hasOwn(patch, k)) next[k] = patch[k];
      endpoint.appearance?.set(readLocalPrefs(JSON.stringify(next)));
    },
    showMachines(anchor) {
      active();
      controls.picker({ currentTarget: anchor });
    },
    close() {
      active();
      controls.close?.();
    },
  };
}

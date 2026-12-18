import type { InjectionKey } from 'vue';

export type ConnectionPage = 'codex' | 'opencode' | 'antigravity' | 'dsh';
export const openConnectionKey: InjectionKey<(target: ConnectionPage) => void> =
  Symbol('open-connection');

export function localClient() {
  return (
    typeof window === 'undefined' || ['127.0.0.1', 'localhost'].includes(window.location.hostname)
  );
}

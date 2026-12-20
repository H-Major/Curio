import type { InjectionKey, Ref } from 'vue';

export type ConnectionPage = 'codex' | 'opencode' | 'antigravity' | 'dsh';
export type ConnectionTarget = ConnectionPage | { harness: string };
export const openConnectionKey: InjectionKey<(target: ConnectionTarget) => void> =
  Symbol('open-connection');

export function localClient() {
  return (
    typeof window === 'undefined' || ['127.0.0.1', 'localhost'].includes(window.location.hostname)
  );
}

export function supportsRemoteManagement(harness: ConnectionPage) {
  return harness === 'antigravity' || harness === 'dsh';
}

export type HarnessSectionName = 'connection' | 'providers' | 'models';
export const harnessSectionKey: InjectionKey<Ref<HarnessSectionName | undefined>> =
  Symbol('harness-section');

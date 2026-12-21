import type { InjectionKey, Ref } from 'vue';

export type ConnectionPage = 'codex' | 'opencode' | 'antigravity' | 'dsh';
export type ConnectionTarget = ConnectionPage | { harness: string };
export const openConnectionKey: InjectionKey<(target: ConnectionTarget) => void> =
  Symbol('open-connection');

// Only legacy demo controls use this. Account permissions come from the session.
export function localClient() {
  if (__RUN_MODE__ !== 'mock' && import.meta.env.MODE !== 'test') return false;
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

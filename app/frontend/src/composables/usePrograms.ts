/** Site permission and entry are checked by IdentityClient again before every request. */
import { onScopeDispose } from 'vue';
import { useAuthStore } from '@/stores/auth';
import type {
  Program,
  Part,
  DownloadSource,
  VersionAction,
  VersionSnapshot,
} from '@/types/versions';
import type { SandboxState } from '@/types/sandbox';

export interface ProgramStatus extends VersionSnapshot {
  install: VersionAction | null;
  uninstall: VersionAction | null;
  busy: boolean;
  runtime_required: boolean;
  readiness: 'busy' | 'sandbox_off' | 'not_selected' | 'unqualified' | 'unavailable' | 'ready';
}

export interface HostProgram {
  platform: string;
  path: string;
  adapter_path: string;
  download_source: DownloadSource;
  candidates: { candidate_id: string; component: Part; path: string; version: string | null }[];
  suggestions: string[];
  error: string | null;
  runtime_available: boolean | null;
}

export type SecurityStatus = SandboxState & {
  status: SandboxState['component']['status'];
  revision: number;
};

export const supported = (h: string): h is Program =>
  ['codex', 'opencode', 'antigravity', 'dsh'].includes(h);

export function programClient(h: string) {
  if (!supported(h)) throw new Error('Unknown program');
  const { client } = useAuthStore();
  const path = '/connection/' + h;
  const host = '/admin/harnesses/' + h + '/program';
  return {
    versions: () => client.managementRequest<ProgramStatus>('harness.manage', path + '/versions'),
    check: (trigger: 'open' | 'manual') =>
      client.managementRequest<ProgramStatus>('harness.manage', path + '/versions/check', {
        method: 'POST',
        body: { trigger },
      }),
    apply: (
      operation:
        'install' | 'versions/update' | 'versions/rollback' | 'uninstall' | 'install/cancel',
      body: object,
    ) =>
      client.managementRequest<ProgramStatus>('harness.manage', path + '/' + operation, {
        method: 'POST',
        body,
      }),
    host: () => client.managementRequest<HostProgram>('host.manage', host),
    discover: () =>
      client.managementRequest<HostProgram>('host.manage', host + '/check', {
        method: 'POST',
        body: {},
      }),
    choose: (candidate_id: string) =>
      client.managementRequest<HostProgram>(
        'host.manage',
        path + (h === 'codex' ? '/select' : '/program'),
        {
          method: h === 'codex' ? 'POST' : 'PATCH',
          body: { candidate_id },
        },
      ),
    select: (body: object) =>
      client.managementRequest<HostProgram>('host.manage', path + '/program', {
        method: 'PATCH',
        body,
      }),
    source: (download_source: DownloadSource) =>
      client.managementRequest<HostProgram>('host.manage', path + '/download-source', {
        method: 'PATCH',
        body: { download_source },
      }),
  };
}

export function componentClient() {
  const { client } = useAuthStore();
  const path = '/security/sandbox';
  return {
    read: () => client.managementRequest<SecurityStatus>('host.manage', path),
    source: (revision: number, download_source: SandboxState['download_source']) =>
      client.managementRequest<SecurityStatus>('host.manage', path, {
        method: 'PATCH',
        body: { download_source },
        revision,
      }),
    apply: (action: 'check' | 'install' | 'install/cancel') =>
      client.managementRequest<SecurityStatus>('host.manage', path + '/' + action, {
        method: 'POST',
        body: {},
      }),
  };
}

export function running(stage?: string) {
  return !!stage && !['idle', 'cancelled', 'completed', 'failed'].includes(stage);
}

export function useProgressPoll() {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let disposed = false;
  onScopeDispose(() => {
    disposed = true;
    clearTimeout(timer);
  });
  return (active: () => boolean, reload: () => Promise<void>) => {
    const schedule = () => {
      clearTimeout(timer);
      if (!disposed && active())
        timer = setTimeout(async () => {
          await reload();
          schedule();
        }, 1500);
    };
    schedule();
  };
}

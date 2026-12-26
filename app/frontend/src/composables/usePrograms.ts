/** Site permission and entry are checked by IdentityClient again before every request. */
import { onScopeDispose } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { formFor, isAdapter } from '@/lib/personal';
import type { Part, DownloadSource, VersionAction, VersionSnapshot } from '@/types/versions';
import type { SandboxState } from '@/types/sandbox';

export interface ProgramStatus extends VersionSnapshot {
  automatic?: 'checking' | 'incompatible' | 'unavailable';
  components: {
    id: string;
    label: string;
    version: string | null;
    source: 'host' | 'managed' | 'missing';
  }[];
  install_reason: null | 'no_approved_package' | 'runtime_required' | 'busy' | 'unavailable';
  install: VersionAction | null;
  repair?: VersionAction | null;
  uninstall: VersionAction | null;
  busy: boolean;
  runtime_required: boolean;
  qualification?: import('./useAcceptance').Qualification;
  readiness: 'busy' | 'sandbox_off' | 'not_selected' | 'unqualified' | 'unavailable' | 'ready';
}

export interface HostProgram {
  desktop?: boolean;
  platform: string;
  path: string;
  adapter_path: string;
  download_source: DownloadSource;
  candidates: {
    desktop?: boolean;
    candidate_id: string;
    component: Part;
    path: string;
    version: string | null;
  }[];
  error: string | null;
  runtime_available: boolean | null;
}

export type SecurityStatus = SandboxState & {
  status: SandboxState['component']['status'];
  revision: number;
};

export function supported(h: string) {
  const settings = useSettingsStore();
  if (!settings.accountCapabilities) return isAdapter(h);
  return h !== 'fake' && /^[a-zA-Z0-9_-]+$/.test(h) && settings.registered.has(h);
}

export function programClient(h: string) {
  if (!supported(h)) throw new Error('未知程序');
  const { client } = useAuthStore();
  const path = '/connection/' + h;
  const host = '/admin/harnesses/' + h + '/program';
  const dual = formFor(h).dualProgram;
  return {
    dual,
    pinBody: (field: 'path' | 'adapter_path', path: string) =>
      dual ? { [field === 'path' ? 'codex_path' : 'acp_adapter_path']: path } : { path },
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
    host: () => client.managementRequest<HostProgram>('harness.manage', host),
    discover: () =>
      client.managementRequest<HostProgram>('harness.manage', host + '/check', {
        method: 'POST',
        body: {},
      }),
    choose: (candidate_id: string) =>
      client.managementRequest<HostProgram>('harness.manage', path + '/program', {
        method: 'PATCH',
        body: { candidate_id },
      }),
    select: (body: object) =>
      client.managementRequest<HostProgram>('harness.manage', path + '/program', {
        method: 'PATCH',
        body,
      }),
    source: (download_source: DownloadSource) =>
      client.managementRequest<HostProgram>('harness.manage', path + '/download-source', {
        method: 'PATCH',
        body: { download_source },
      }),
  };
}

export function componentClient() {
  const { client } = useAuthStore();
  const path = '/security/sandbox';
  return {
    read: () => client.managementRequest<SecurityStatus>('harness.manage', path),
    source: (revision: number, download_source: SandboxState['download_source']) =>
      client.managementRequest<SecurityStatus>('harness.manage', path, {
        method: 'PATCH',
        body: { download_source },
        revision,
      }),
    apply: (action: 'check' | 'install' | 'install/cancel') =>
      client.managementRequest<SecurityStatus>('harness.manage', path + '/' + action, {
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

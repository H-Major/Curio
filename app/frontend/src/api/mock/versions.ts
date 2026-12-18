import type { CurioApiClient } from '../http';
import type { Installation, Part, VersionSnapshot } from '@/types/versions';
import { failure } from './catalog';

export function idleInstallation(target: Part): Installation {
  return {
    task_id: null,
    target,
    stage: 'idle',
    operation: 'install',
    attempts: [],
    attempt: 0,
    reason: null,
    downloaded: 0,
    total: null,
    source: null,
    error: null,
    detail: null,
    cancellable: false,
    restarted: false,
  };
}

// Mock version decisions are scoped to this backend, outside library data.
export function versionsMock(
  codex: CurioApiClient['codex'],
  opencode: CurioApiClient['opencode'],
): CurioApiClient['versions'] {
  let checked: number | null = null;
  return async (program, cmd) => {
    const now = Math.floor(Date.now() / 1000);
    const current: VersionSnapshot['current'] = {};
    let source, job;
    if (program === 'codex') {
      const state = await codex({ action: 'status' });
      source = state.download_source;
      job = state.installation;
      for (const key of ['cli', 'adapter'] as const) {
        const part = key === 'cli' ? state.program : state.adapter;
        if (part.version)
          current[key] = {
            version: part.version,
            managed: part.source === 'app',
            source: part.source ?? 'path',
            revoked: null,
          };
      }
    } else {
      const state = await opencode({ action: 'status' });
      if (!state.local) failure('PERMISSION_DENIED');
      source = state.download_source ?? 'auto';
      job = state.installation ?? idleInstallation('opencode');
      if (state.version)
        current.opencode = {
          version: state.version,
          managed: state.program_source === 'app',
          source: state.program_source ?? 'path',
          revoked: null,
        };
    }
    if (
      cmd.action === 'check' &&
      (cmd.data.trigger === 'manual' || !checked || now - checked >= 86400)
    )
      checked = now;
    if (cmd.action === 'update' || cmd.action === 'rollback') failure('VERSION_CHANGED');
    return {
      current,
      recommended: program === 'opencode' ? { opencode: '2.5.1' } : {},
      previous: {},
      fallback_count: 0,
      download_size: 0,
      download_source: source,
      mirror: true,
      last_success: checked,
      check_error: null,
      unavailable: null,
      update: null,
      update_error: null,
      rollback: null,
      rollback_error: 'VERSION_NO_PREVIOUS',
      installation: job,
    };
  };
}

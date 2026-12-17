import type { CodexCommand, CodexState, CodexComponent } from '@/types/codex';
import { ApiError } from '../errors';

function component(path: string, version: string): CodexComponent {
  return {
    status: 'ready',
    path,
    version,
    source: 'path',
    error: null,
    manual_path: '',
    pending_path: '',
  };
}

// This is local to the mock service, outside library snapshots and global settings.
export function codexMock() {
  const state: CodexState = {
    platform: 'linux',
    mode: 'auto',
    program: component('/usr/local/bin/codex', '0.178.0'),
    adapter: component('/usr/local/bin/codex-acp', '2.14.1'),
    candidates: [],
    download_source: 'auto',
    installable: false,
    cli_version: '0.178.0',
    cli_size: 159961158,
    adapter_size: 476994,
    installation: {
      task_id: null,
      target: 'cli',
      stage: 'idle',
      downloaded: 0,
      total: null,
      source: null,
      error: null,
      detail: null,
      cancellable: false,
      restarted: false,
    },
  };
  return async (cmd: CodexCommand) => {
    if (cmd.action === 'download-source') state.download_source = cmd.data.download_source;
    if (cmd.action === 'program') {
      const adapter = 'acp_adapter_path' in cmd.data;
      const path = 'acp_adapter_path' in cmd.data ? cmd.data.acp_adapter_path : cmd.data.codex_path;
      if (path && (!path.startsWith('/') || /invalid|missing/.test(path)))
        throw new ApiError(422, {
          code: 'PROGRAM_MISSING',
          message: '未找到该程序，请检查绝对路径。',
          retryable: false,
        });
      const target = adapter ? state.adapter : state.program;
      target.manual_path = path;
      target.path = path || (adapter ? '/usr/local/bin/codex-acp' : '/usr/local/bin/codex');
      target.source = path ? 'manual' : 'path';
      if (!adapter) state.mode = path ? 'manual' : 'auto';
    }
    if (cmd.action === 'install') {
      state.installation = {
        ...state.installation,
        task_id: 'mock-install',
        target: cmd.data.target,
        stage: 'completed',
      };
    }
    if (
      cmd.action === 'install/cancel' &&
      cmd.data.task_id === state.installation.task_id &&
      state.installation.cancellable
    )
      state.installation.stage = 'cancelled';
    return structuredClone(state);
  };
}

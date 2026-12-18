import type { SandboxCommand, SandboxState } from '@/types/sandbox';

// Keep host settings outside mock project snapshots, just like the server.
export function sandboxMock() {
  const state: SandboxState = {
    mode: 'auto',
    download_source: 'domestic_first',
    platform: 'linux',
    component: { name: 'Bubblewrap', status: 'missing', installable: true, reason: null },
    harnesses: [
      {
        harness_id: 'opencode',
        protection: 'system',
        next_run: 'direct',
        sandbox_tasks: 0,
        direct_tasks: 0,
        sandbox_processes: 0,
        direct_processes: 0,
        lan_paused: true,
        reason: null,
      },
      {
        harness_id: 'codex',
        protection: 'native',
        next_run: 'native',
        sandbox_tasks: 0,
        direct_tasks: 0,
        sandbox_processes: 0,
        direct_processes: 0,
        lan_paused: false,
        reason: null,
      },
    ],
    reader_ready: false,
    installation: {
      stage: 'idle',
      cancellable: false,
      downloaded: 0,
      total: null,
      source: null,
      error: null,
    },
  };
  state.harnesses.splice(1, 0, { ...state.harnesses[0], harness_id: 'antigravity' }, { ...state.harnesses[0], harness_id: 'dsh' });
  return async (cmd: SandboxCommand) => {
    if (cmd.action === 'save') Object.assign(state, cmd.data);
    if (cmd.action === 'install' && state.component.installable) {
      state.component.status = 'ready';
      state.component.installable = false;
      state.installation.stage = 'completed';
      state.installation.source = state.download_source === 'official' ? 'official' : 'domestic';
    }
    const enabled = state.mode === 'auto' && state.component.status === 'ready';
    for (const harness of state.harnesses) {
      if (harness.protection !== 'system') continue;
      harness.next_run = enabled ? 'sandbox' : 'direct';
      harness.lan_paused = !enabled;
    }
    return structuredClone(state);
  };
}

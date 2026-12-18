export function harnessLabel(id: string): string {
  if (id === 'codex') return 'Codex';
  if (id === 'opencode') return 'OpenCode';
  if (id === 'dsh') return 'DeepSeek Harness';
  if (id === 'antigravity') return 'Antigravity';
  if (id === 'fake') return 'Fake';
  return id;
}

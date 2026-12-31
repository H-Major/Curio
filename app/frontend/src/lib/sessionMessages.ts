import type { SessionLabel, SessionMessage } from '@/types/api';

export function sharedSessionMessage(rows: SessionLabel[]): SessionMessage | undefined {
  if (!rows.length) return;
  return {
    direction: 'shared',
    name: '',
    content: '',
    references: rows.map((row) => row.name),
    reference_sessions: rows.map(({ name, model }) => ({ name, model })),
  };
}

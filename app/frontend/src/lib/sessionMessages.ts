import type { SessionCandidate, SessionLabel, SessionMessage } from '@/types/api';

export function sessionLabel(row: SessionLabel | SessionCandidate): SessionLabel {
  const { name, model, project, icon_color, directory_name } = row;
  const remote_device = 'address' in row
    ? (row.address.includes(':') ? row.device : undefined)
    : row.remote_device;
  return { name, model, project, icon_color, directory_name, remote_device };
}

export function sharedSessionMessage(rows: SessionLabel[]): SessionMessage | undefined {
  if (!rows.length) return;
  return {
    direction: 'shared',
    name: '',
    content: '',
    references: rows.map((row) => row.name),
    reference_sessions: rows.map(sessionLabel),
  };
}

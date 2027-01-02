import type { ImportCandidate } from '@/lib/development';
import type { LocalSession } from '@/composables/useSessionImport';
import type { Installation } from '@/types/versions';

export type FirstUseFrame = {
  page: 'scan' | 'connections' | 'projects' | 'importing' | 'sidebar';
  download: number | 'installed';
  closingDialog?: boolean;
};

export const sources = ['codex', 'opencode', 'antigravity'];
const albums = [
  { title: '按星座整理照片', harness_id: 'codex', model: 'GPT-6.3 Astra', count: 8 },
  { title: '绘制夏季星图', harness_id: 'antigravity', model: 'Gemini Pro', count: 5 },
  { title: '导出星轨延时视频', harness_id: 'opencode', model: 'DeepSeek V4.1', count: 12 },
];

export function sessionIndex(tr: (text: string) => string): LocalSession[] {
  const now = Date.now();
  return albums.map((session, i) => ({
    ...session,
    session_id: 'photo-' + i,
    title: tr(session.title),
    updated_at: new Date(now - (18 + i * 82) * 60_000).toISOString(),
  }));
}

// The same directory names, source icons and chat titles carry through to the sidebar.
export function importProjects(tr: (text: string) => string) {
  return [
    { id: 'night-sky', name: tr('星空相册'), color: '#95acff', from: sources, sessions: albums },
    { id: 'photo-map', name: tr('旅行地图'), color: '#43d6aa', from: ['codex'], sessions: [] },
    {
      id: 'film-notes',
      name: tr('胶片笔记'),
      color: '#f3ad62',
      from: ['antigravity'],
      sessions: [],
    },
  ].map(({ id, name, color, from, sessions }) => {
    const candidate: ImportCandidate = {
      import_id: id,
      path: '/Projects/' + id,
      names: Object.fromEntries(from.map((source) => [source, name])),
    };
    return { name, icon_color: color, sessions, candidate };
  });
}

export function installJob(percent: number): Installation {
  return {
    task_id: 'preview',
    target: 'opencode',
    operation: 'install',
    stage: percent === 100 ? 'installing' : 'downloading',
    downloaded: percent,
    total: 100,
    attempts: [],
    attempt: 1,
    reason: null,
    source: 'official',
    cancellable: false,
    restarted: false,
    detail: null,
    error: null,
  };
}

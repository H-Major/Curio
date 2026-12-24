import type { Repository } from '@/lib/development';

export const groupLabels = {
  conflict: '冲突',
  staged: '已暂存的更改',
  unstaged: '更改',
  untracked: '未跟踪的文件',
};
export type GitScope = keyof typeof groupLabels;
export interface GitFile {
  path: string;
  name: string;
  directory: string;
  original: string;
  scope: GitScope;
  code: string;
  label: string;
}
const descriptions: Record<string, string> = {
  '!': '冲突',
  M: '修改',
  A: '新增',
  D: '删除',
  R: '重命名',
  U: '未跟踪',
  T: '类型变更',
  C: '复制',
};

export function groupChanges(changes: Repository['changes']) {
  const groups: Record<GitScope, GitFile[]> = {
    conflict: [],
    staged: [],
    unstaged: [],
    untracked: [],
  };
  for (const { path, xy, original_path } of changes) {
    const slash = path.lastIndexOf('/');
    function add(scope: GitScope, code: string) {
      groups[scope].push({
        path,
        scope,
        code,
        label: descriptions[code] ?? '更改',
        name: path.slice(slash + 1),
        directory: slash < 0 ? '' : path.slice(0, slash),
        original: code === 'R' || code === 'C' ? original_path : '',
      });
    }
    // Porcelain v2 records the index and working tree independently.
    if (xy === '??') add('untracked', 'U');
    else if (xy.includes('U') || xy === 'AA' || xy === 'DD') add('conflict', '!');
    else {
      if (xy[0] !== '.') add('staged', xy[0]);
      if (xy[1] !== '.') add('unstaged', xy[1]);
    }
  }
  return (Object.keys(groups) as GitScope[])
    .filter((scope) => groups[scope].length)
    .map((scope) => ({ scope, title: groupLabels[scope], rows: groups[scope] }));
}

interface GitLine {
  kind: 'meta' | 'hunk' | 'add' | 'remove' | 'context';
  text: string;
  before?: number;
  after?: number;
}

export function diffLines(patch: string) {
  const lines: GitLine[] = [];
  let before = 0,
    after = 0,
    inHunk = false;
  for (const text of patch.split('\n')) {
    if (!text) continue;
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(text);
    if (hunk) {
      before = Number(hunk[1]);
      after = Number(hunk[2]);
      inHunk = true;
      lines.push({ kind: 'hunk', text });
    } else if (inHunk && text.startsWith('+')) {
      lines.push({ kind: 'add', after: after++, text });
    } else if (inHunk && text.startsWith('-')) {
      lines.push({ kind: 'remove', before: before++, text });
    } else if (inHunk && text.startsWith(' ')) {
      lines.push({ kind: 'context', before: before++, after: after++, text });
    } else {
      if (text.startsWith('diff --git ')) inHunk = false;
      if (!/^(diff --git |index |--- |\+\+\+ )/.test(text)) {
        lines.push({
          kind: 'meta',
          text: /^Binary files .* differ$/.test(text) ? '二进制文件，无法显示文本差异。' : text,
        });
      }
    }
  }
  return lines;
}

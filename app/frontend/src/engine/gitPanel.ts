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

export type GitTone = 'danger' | 'warning' | 'accent' | 'success' | 'muted';

export interface GitEntryDecoration {
  tone: GitTone;
  code: string;
  label: string;
}

export interface GitTreeIndex {
  files: Map<string, GitEntryDecoration>;
  folders: Map<string, GitEntryDecoration>;
  ignoredExact: Set<string>;
  ignoredDirs: Set<string>;
  rootIgnored: boolean;
}

interface RankedDecoration {
  rank: number;
  decoration: GitEntryDecoration;
}

const ignoredDecoration: GitEntryDecoration = { tone: 'muted', code: '', label: '已忽略' };

function classifyFile(xy: string): RankedDecoration {
  if (xy === '??') return { rank: 1, decoration: { tone: 'success', code: 'U', label: '未跟踪' } };
  if (xy.includes('U') || xy === 'AA' || xy === 'DD')
    return { rank: 5, decoration: { tone: 'danger', code: '!', label: '冲突' } };
  if (xy.includes('M'))
    return { rank: 4, decoration: { tone: 'warning', code: 'M', label: '修改' } };
  if (xy.includes('T'))
    return { rank: 4, decoration: { tone: 'warning', code: 'T', label: '类型变更' } };
  if (xy.includes('D'))
    return { rank: 3, decoration: { tone: 'danger', code: 'D', label: '删除' } };
  if (xy.includes('R'))
    return { rank: 2, decoration: { tone: 'accent', code: 'R', label: '重命名' } };
  if (xy.includes('C'))
    return { rank: 2, decoration: { tone: 'accent', code: 'C', label: '复制' } };
  if (xy.includes('A'))
    return { rank: 1, decoration: { tone: 'success', code: 'A', label: '新增' } };
  const code = xy[1] && xy[1] !== '.' ? xy[1] : xy[0] && xy[0] !== '.' ? xy[0] : 'M';
  return {
    rank: 1,
    decoration: { tone: 'warning', code, label: descriptions[code] ?? '更改' },
  };
}

function folderSignal(code: string): RankedDecoration {
  if (code === '!') return { rank: 4, decoration: { tone: 'danger', code: '', label: '包含冲突' } };
  if (code === 'M' || code === 'T' || code === 'D')
    return { rank: 3, decoration: { tone: 'warning', code: '', label: '包含修改' } };
  if (code === 'R')
    return { rank: 2, decoration: { tone: 'accent', code: '', label: '包含重命名' } };
  if (code === 'C') return { rank: 2, decoration: { tone: 'accent', code: '', label: '包含复制' } };
  if (code === 'A' || code === 'U')
    return { rank: 1, decoration: { tone: 'success', code: '', label: '包含新增文件' } };
  return { rank: 1, decoration: { tone: 'warning', code: '', label: '包含修改' } };
}

function parentDir(path: string) {
  const slash = path.lastIndexOf('/');
  return slash < 0 ? '' : path.slice(0, slash);
}

export function buildGitTreeIndex(
  changes: Repository['changes'],
  ignored: string[] = [],
): GitTreeIndex {
  const fileRanks = new Map<string, RankedDecoration>();
  const folderRanks = new Map<string, RankedDecoration>();

  function setIfHigher(map: Map<string, RankedDecoration>, key: string, item: RankedDecoration) {
    const prev = map.get(key);
    if (!prev || item.rank > prev.rank) map.set(key, item);
  }

  function propagateAncestors(path: string, signal: RankedDecoration) {
    let dir = parentDir(path);
    while (dir) {
      setIfHigher(folderRanks, dir, signal);
      dir = parentDir(dir);
    }
  }

  for (const { path, xy, original_path } of changes) {
    if (!path) continue;
    const classified = classifyFile(xy);
    setIfHigher(fileRanks, path, classified);
    propagateAncestors(path, folderSignal(classified.decoration.code));
    if (
      classified.decoration.code === 'R' &&
      original_path &&
      parentDir(original_path) !== parentDir(path)
    ) {
      propagateAncestors(original_path, folderSignal('D'));
    }
  }

  const files = new Map<string, GitEntryDecoration>();
  for (const [key, item] of fileRanks) files.set(key, item.decoration);
  const folders = new Map<string, GitEntryDecoration>();
  for (const [key, item] of folderRanks) folders.set(key, item.decoration);

  const ignoredExact = new Set<string>();
  const ignoredDirs = new Set<string>();
  let rootIgnored = false;
  for (const raw of ignored) {
    if (!raw || raw === '/') {
      rootIgnored = true;
      continue;
    }
    if (raw.endsWith('/')) {
      const dir = raw.slice(0, -1);
      if (dir) {
        ignoredDirs.add(dir);
        ignoredExact.add(dir);
      }
    } else {
      ignoredExact.add(raw);
    }
  }

  return { files, folders, ignoredExact, ignoredDirs, rootIgnored };
}

export function resolveGitTreeEntry(
  index: GitTreeIndex | undefined,
  path: string,
  folder: boolean,
): GitEntryDecoration | undefined {
  if (!index || !path) return undefined;
  const changed = folder ? (index.folders.get(path) ?? index.files.get(path)) : index.files.get(path);
  if (changed) return changed;
  if (index.rootIgnored || index.ignoredExact.has(path)) return ignoredDecoration;
  let slash = path.indexOf('/');
  while (slash > 0) {
    if (index.ignoredDirs.has(path.slice(0, slash))) return ignoredDecoration;
    slash = path.indexOf('/', slash + 1);
  }
  return undefined;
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

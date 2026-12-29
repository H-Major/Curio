import type { GitHistory, GitPatch, GitTreeStatus, Repository } from '@/lib/development';

// 单机 Mock 只模拟读取，分支切换和创建工作树仍须连接部署机。
export function mockGitStatus(root: string): Repository {
  const head = 'af21d07'.padEnd(40, '0');
  return {
    revision: 'mock-' + root,
    branch: 'main',
    branches: ['main'],
    head,
    upstream: 'origin/main',
    ahead: 2,
    behind: 1,
    changes: [
      { xy: 'A.', path: 'docs/指南.md', original_path: '' },
      { xy: 'R.', path: 'src/theme.css', original_path: 'src/style.css' },
      { xy: 'MM', path: 'src/main.ts', original_path: '' },
      { xy: '.D', path: 'src/legacy.ts', original_path: '' },
      { xy: '??', path: 'notes.md', original_path: '' },
    ],
    worktrees: [{ path: root, branch: 'main', head, view_id: 'mock', included: false }],
    truncated: false,
  };
}

export function mockGitTreeStatus(root: string): GitTreeStatus {
  const status = mockGitStatus(root);
  return {
    repository: true,
    revision: 'tree-' + status.revision,
    changes: status.changes,
    ignored: ['dist/', '.env'],
    truncated: false,
  };
}

export function mockGitPatch(path: string, scope?: string): GitPatch {
  const patches: Record<string, string> = {
    'docs/指南.md': '@@ -0,0 +1 @@\n+# 使用指南',
    'src/theme.css': 'similarity index 100%\nrename from src/style.css\nrename to src/theme.css',
    'src/main.ts':
      scope === 'staged'
        ? '@@ -1,2 +1,3 @@\n+import "./theme.css"\n const title = "Demo"\n render(title)'
        : '@@ -1,3 +1,3 @@\n import "./theme.css"\n-const title = "Demo"\n+const title = "Curio"\n render(title)',
    'src/legacy.ts': '@@ -1 +0,0 @@\n-render("Demo")',
    'notes.md': '@@ -0,0 +1 @@\n+# 开发笔记',
  };
  return { text: patches[path] ?? '', truncated: false };
}

export function mockGitHistory(): GitHistory {
  return {
    commits: ['调整示例布局', '添加主题样式', '初始化项目'].map((title, index) => ({
      title,
      author: 'Curio',
      hash: ['af21d07', 'b57ac62', 'ee8f0cb'][index],
      date: new Date(Date.now() - (index + 1) * 3600000).toISOString(),
    })),
    next_offset: null,
  };
}

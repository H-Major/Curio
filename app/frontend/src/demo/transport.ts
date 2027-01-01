import { watch, type Ref } from 'vue';
import type { CurioTransport } from '@/api/transport';
import type { DemoState } from './frame';
import type { BranchAttachmentsResponse } from '@/types/api';
import { translateIntro } from '@/components/intro/language';

const commits = [
  { hash: 'a4231d8', title: '添加加载更多按钮', author: 'Mia' },
  { hash: 'b7695a2', title: '提取搜索请求方法', author: 'Alex' },
  { hash: '5e2c9f4', title: '调整移动端结果列表间距', author: 'Mia' },
  { hash: '84bbdf3', title: '补充搜索框清空测试', author: 'Alex' },
];
const patch = `@@ -3,13 +3,14 @@
 export async function find(q: string) {
   const first = await search(q)
   const results = [...first.items]
-  let page = 2
+  let cursor = first.next_cursor

   async function loadMore() {
-    const data = await search(q, page)
-    page += 1
+    if (!cursor) return
+    const data = await search(q, cursor)
+    cursor = data.next_cursor
     results.push(...data.items)
   }

   return { results, loadMore }
 }`;
const sources: Record<string, string> = {
  'src/api.ts': `export async function search(
  q: string,
  cursor?: string
) {
  const params = new URLSearchParams({ q })
  if (cursor) params.set('cursor', cursor)

  const url = '/api/search?' + params
  const response = await fetch(url)
  return response.json()
}`,
  'src/search.ts': `import { search } from './api'

export async function find(q: string) {
  const first = await search(q)
  const results = [...first.items]
  let cursor = first.next_cursor

  async function loadMore() {
    if (!cursor) return
    const data = await search(q, cursor)
    cursor = data.next_cursor
    results.push(...data.items)
  }

  return { results, loadMore }
}`,
  'tests/search.test.ts': `it('uses q', async () => {
  await search('curio')
  expect(fetch).toHaveBeenCalledWith(
    '/api/search?q=curio'
  )
})`,
};
const changes = ['src/search.ts', 'tests/search.test.ts'].map((path) => ({
  path,
  xy: '.M',
  original_path: '',
}));
const files: Record<string, string[]> = {
  '': ['src', 'tests', 'index.html', 'package.json', 'README.md'],
  src: ['api.ts', 'search.ts', 'SearchPage.vue', 'styles.css'],
  tests: ['search.test.ts'],
};

function materials(branch_id: string, english: boolean): BranchAttachmentsResponse {
  const names = ['搜索接口说明.pdf', '分页交互稿.png', '搜索测试用例.xlsx'];
  return {
    branch_id,
    tip_version_id: null,
    available_count: 3,
    items: names.map((name, i) => ({
      attachment_id: String(i),
      name: translateIntro(name, english),
      extension: name.split('.').pop()!,
      media_type: [
        'application/pdf',
        'image/png',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      ][i],
      size_bytes: [131072, 2516582, 36864][i],
      availability: 'available',
      preview_kind: 'none',
      origin: 'new',
      source_branch_id: branch_id,
      source_question_message_id: 'client-0',
      source_question_version_id: 'client-0',
    })),
  };
}

function output(state?: DemoState) {
  const tools = state?.tools;
  const prompt = '\x1b[36m~/search-ui\x1b[0m ❯ ';
  return (
    prompt +
    'git status --short\r\n M src/search.ts\r\n M tests/search.test.ts\r\n\r\n' +
    prompt +
    (tools?.command ?? '') +
    (tools?.passed
      ? '\r\n\r\n \x1b[32m✓ tests/search.test.ts (3 tests) 18ms\x1b[0m\r\n   ✓ loads the first page\r\n   ✓ uses the next cursor\r\n   ✓ stops at the last page\r\n\r\n Test Files  1 passed (1)\r\n Tests       3 passed (3)\r\n\r\n' +
        prompt
      : '')
  );
}

// No fallback to a host client. Only the reads used by the storyboard exist.
export function demoTransport(state: Ref<DemoState | undefined>): CurioTransport {
  async function development(
    operation: string,
    body: { action: string; path?: string; cursor?: number },
    signal?: AbortSignal,
  ) {
    const { action, path = '', cursor = 0 } = body;
    if (operation === '/development/files') {
      switch (action) {
        case 'worktrees':
          return { views: [] };
        case 'list':
          return {
            entries: files[path].map((name) => ({ name, folder: !!files[name] })),
            next_offset: null,
          };
        case 'read':
          return {
            text:
              path === 'src/search.ts' && !state.value?.tools
                ? sources['src/api.ts']
                : sources[path],
            revision: '1',
          };
        case 'tree_status':
          return { repository: true, changes, ignored: [], truncated: false, revision: '1' };
        case 'status':
          return {
            revision: '1',
            branch: 'main',
            branches: ['main'],
            head: 'a4231d8',
            upstream: 'origin/main',
            ahead: 1,
            behind: 0,
            changes,
            worktrees: [],
            truncated: false,
          };
        case 'history':
          return { commits: commits.map((c) => ({ ...c, date: '2026-12-01' })), next_offset: null };
        case 'diff':
          return { text: patch, truncated: false };
      }
    }
    if (operation === '/development/terminals' && action === 'list')
      return [
        {
          id: 'shell',
          command: 'zsh',
          path: '/Users/mia/Projects/search-ui',
          run_id: null,
          exit_code: null,
        },
      ];
    if (operation === '/development/terminals/shell/io') {
      if (action === 'resize') return {};
      if (action === 'read') {
        // Wake a pending terminal read only on a new scripted chunk or deactivation.
        if (output(state.value).length === cursor && !signal?.aborted) {
          await new Promise<void>((resolve) => {
            const stop = watch(() => output(state.value), finish);
            function finish() {
              stop();
              signal?.removeEventListener('abort', finish);
              resolve();
            }
            signal?.addEventListener('abort', finish, { once: true });
          });
        }
        const text = output(state.value);
        return { data: text.slice(cursor), cursor: text.length, done: false, lost: false };
      }
    }
    throw new Error('Unsupported preview operation');
  }
  return {
    api: {
      development,
      getBranchAttachments: async (id: string) => materials(id, !!state.value?.english),
    },
    ws: {},
  } as unknown as CurioTransport;
}

import { watch, type Ref } from 'vue';
import type { CurioTransport } from '@/api/transport';
import { sessionIndex } from './firstUse';
import type { DemoState } from './frame';
import type { BranchAttachmentsResponse } from '@/types/api';
import { stories } from '@/components/intro/conversation';
import { translateIntro } from '@/components/intro/language';

const commits = [
  { hash: 'a4231d8', title: '添加水下补给气泡', author: 'Mia' },
  { hash: 'b7695a2', title: '绘制潜艇氧气条', author: 'Alex' },
  { hash: '5e2c9f4', title: '调整潜艇下潜速度', author: 'Mia' },
  { hash: '84bbdf3', title: '铺设珊瑚礁关卡', author: 'Alex' },
];
const patch = `@@ -1,7 +1,8 @@
 const AIR = 25
+const MAX = 100

 export function refill(o2 = 0) {
-  return o2 + AIR
+  return Math.min(MAX, o2 + AIR)
 }

 export function breathe(o2 = 0) {`;
const sources: Record<string, string> = {
  'src/search.ts': `export async function search(
  q: string,
  cursor?: string
) {
  const params = new URLSearchParams({ q })
  if (cursor) params.set('cursor', cursor)

  const url = '/api/search?' + params
  const response = await fetch(url)
  return response.json()
}`,
  'src/dive.ts': `import { breathe, refill } from './oxygen'

export function dive(
  oxygen: number,
  hitBubble: boolean
) {
  return hitBubble
    ? refill(oxygen)
    : breathe(oxygen)
}`,
  'src/oxygen.ts': `const AIR = 25
const MAX = 100

export function refill(o2 = 0) {
  return Math.min(MAX, o2 + AIR)
}

export function breathe(o2 = 0) {
  return Math.max(0, o2 - 1)
}`,
  'tests/oxygen.test.ts': `import { expect, it } from 'vitest'
import { breathe, refill } from '../src/oxygen'

it('adds 25 per bubble', () => {
  expect(refill(40)).toBe(65)
})
it('caps oxygen at 100', () => {
  expect(refill(90)).toBe(100)
})
it('stops at zero', () => {
  expect(breathe(0)).toBe(0)
})`,
  'tests/search.test.ts': `it('uses q', async () => {
  await search('curio')
  expect(fetch).toHaveBeenCalledWith(
    '/api/search?q=curio'
  )
})`,
};
function modified(paths: string[]) {
  return paths.map((path) => ({
    path,
    xy: '.M',
    original_path: '',
  }));
}
const previewChanges = modified(['src/search.ts', 'tests/search.test.ts']);
const diveChanges = [
  ...modified(['src/oxygen.ts']),
  { path: 'tests/oxygen.test.ts', xy: '??', original_path: '' },
];
const previewFiles: Record<string, string[]> = {
  '': ['src', 'tests', 'index.html', 'package.json', 'README.md'],
  src: ['api.ts', 'search.ts', 'SearchPage.vue', 'styles.css'],
  tests: ['search.test.ts'],
};

const diveFiles: Record<string, string[]> = {
  ...previewFiles,
  src: ['auto-imports.d.ts', 'dive.ts', 'oxygen.ts', 'Reef.vue', 'styles.css'],
  tests: ['oxygen.test.ts'],
};

function materials(branch_id: string, english: boolean): BranchAttachmentsResponse {
  const names = ['潜艇关卡设计.pdf', '珊瑚礁像素图.png', '氧气补给数值表.xlsx'];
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
  const prompt = `\x1b[36m~/${stories.tools.local.name}\x1b[0m ❯ `;
  return (
    prompt +
    'git status --short\r\n M src/oxygen.ts\r\n?? tests/oxygen.test.ts\r\n\r\n' +
    prompt +
    (tools?.command ?? '') +
    (tools?.passed
      ? '\r\n\r\n \x1b[32m✓ tests/oxygen.test.ts (3 tests)\x1b[0m\r\n   ✓ adds 25 per bubble\r\n   ✓ caps oxygen at 100\r\n   ✓ stops at zero\r\n\r\n Test Files  1 passed (1)\r\n Tests       3 passed (3)\r\n\r\n' +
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
    if (state.value?.firstUse && operation === '/development/sessions/list') {
      return {
        sessions: sessionIndex((text) => translateIntro(text, !!state.value?.english)),
        unavailable: [],
      };
    }
    if (operation === '/development/files') {
      const files = state.value?.tools ? diveFiles : previewFiles;
      const changes = state.value?.tools ? diveChanges : previewChanges;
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
            text: sources[path],
            revision: '1',
          };
        case 'tree_status':
          return {
            repository: true,
            changes,
            ignored: state.value?.tools ? ['src/auto-imports.d.ts'] : [],
            truncated: false,
            revision: '1',
          };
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
          return {
            commits: commits.map((c) => ({
              ...c,
              title: translateIntro(c.title, !!state.value?.english),
              date: '2026-12-01',
            })),
            next_offset: null,
          };
        case 'diff':
          return { text: patch, truncated: false };
      }
    }
    if (operation === '/development/terminals' && action === 'list')
      return [
        {
          id: 'shell',
          command: 'zsh',
          path: '~/' + stories.tools.local.name,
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

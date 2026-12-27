import type { BranchNodeSummary, SelectionAnchor } from '@/types/api';
import { demoPercent } from './harnesses';

export interface DemoFile {
  name: string;
  size: string;
  version?: string;
}

export interface DemoChangedFile {
  path: string;
  additions: number;
  deletions: number;
}

export interface DemoGuidance {
  id: string;
  question: string;
  continuation: string;
}

interface Turn {
  prompt: string;
  answer: string;
  code?: string;
  attachments?: DemoFile[];
  files?: DemoFile[];
  changedFiles?: DemoChangedFile[];
  guidance?: DemoGuidance;
}

interface Topic {
  id: string;
  title: string;
  turns: Turn[];
}

export const debounce = {
  id: 'debounce',
  title: '防抖与节流',
  quote: '防抖',
  turns: [
    {
      prompt: '为什么用防抖，不用节流？',
      answer: '防抖等输入停下再搜。节流让连续操作按固定间隔触发，更适合更新滚动进度。',
    },
    {
      prompt: '连续输入「笔记本」呢？',
      answer:
        '假设每 100 毫秒输入一个字。间隔都设为 300 毫秒，防抖会搜「笔记本」，只在开头触发的节流只搜到「笔」。',
    },
    {
      prompt: '用拼音输入时怎么处理？',
      answer:
        '开始拼音输入时取消计时。组词期间跳过搜索，等用户选好汉字，再用完整的关键词启动防抖计时。',
    },
    {
      prompt: '粘贴一整句话也能触发吗？',
      answer:
        '可以。监听输入框的 input 事件就能同时处理键入、粘贴和删除。只监听键盘事件会漏掉鼠标粘贴。',
    },
  ],
};

export const delay = {
  id: 'delay',
  title: '选择等待时间',
  quote: '300 毫秒',
  turns: [
    {
      prompt: '为什么选 300 毫秒？',
      answer: '给下一个字留点时间。等待时间太短会多发请求，太长又会让人觉得搜索慢。',
    },
    {
      prompt: '换成 200 毫秒呢？',
      answer: '每隔 250 毫秒输入一个字，连输三个字。等 200 毫秒会搜三次，等 300 毫秒只搜一次。',
    },
    {
      prompt: '按回车也要等吗？',
      answer: '按回车表示用户已经输完了。先取消还在等待的计时器，再立即搜索，避免稍后重复请求。',
    },
  ],
};

// 原文、下划线、分支引文和多端示意引用相同的片段。
export const explanation = [
  '给搜索框加上',
  debounce,
  '。每次输入都重新计时，停顿 ',
  delay,
  ' 后再搜索。',
];
export const search = {
  id: 'search',
  title: '优化搜索框请求',
  turns: [
    {
      prompt: '搜索框每输入一个字就发一次请求，怎么优化？',
      answer: explanation.map((part) => (typeof part === 'string' ? part : part.quote)).join(''),
      code: `let timer
input.oninput = () => {
  clearTimeout(timer)
  timer = setTimeout(search, 300)
}`,
      files: [{ name: 'debounce.ts', size: '0.8 KB', version: 'v1' }],
    },
    {
      prompt: '清空搜索框时怎么办？',
      answer:
        '先取消计时，再检查输入。关键词为空时清空结果并直接返回。之前已经发出的请求也要取消，避免旧结果重新出现。',
    },
  ],
};

// 文件上传图示和「资料」预览使用同一轮提问，不读取访客的文件。
export const checklistRequest = {
  prompt: '根据需求和截图，列一份搜索框测试清单。',
  attachments: [
    { name: '搜索需求.pdf', size: '1.6 MB' },
    { name: '搜索框截图.png', size: '328 KB' },
  ],
  answer:
    '已整理成测试清单。重点检查输完马上清空、按回车立即搜索，以及慢网下快速切换关键词这三种情况。',
  files: [{ name: '测试清单.md', size: '2.4 KB', version: 'v1' }],
};

export const checklist = {
  id: 'checklist',
  title: '搜索框测试清单',
  turns: [
    checklistRequest,
    {
      prompt: '怎么复现旧结果覆盖新结果？',
      answer:
        '先搜「笔」，等请求发出再搜「笔记本」。让第一条请求最后返回，确认列表仍然显示「笔记本」的结果。',
    },
    {
      prompt: '手机上还要测什么？',
      answer:
        '试试拼音选词、粘贴和键盘上的搜索键。选词前不应搜索拼音，粘贴后应正常搜索，点搜索键后只发一次请求。',
    },
  ],
};

export const race = {
  id: 'race',
  title: '处理请求竞态',
  turns: [
    {
      prompt: '如果旧请求比新请求更晚返回呢？',
      answer:
        '给每次输入分配一个递增的序号。收到结果时，只有序号与当前输入一致才更新列表。这样先搜「笔」再搜「笔记本」，旧结果也不会覆盖新结果。',
    },
    {
      prompt: '怎样取消上一次请求？',
      answer:
        '每次输入时先调用旧控制器的 abort()，再创建新的 AbortController，把它的 signal 传给下一次 fetch。这样等待防抖计时结束时，旧请求就已经取消了。',
    },
  ],
};

export const devFix = {
  id: 'dev-fix',
  title: '修复搜索框单测',
  turns: [
    {
      prompt: '运行搜索框单测并修复竞态失败，告诉我改了哪些文件',
      answer:
        '已为请求加上递增序号并在清空时中止旧请求。2 项搜索框单测全部通过，改动集中在 src/search.ts 和 tests/search.test.ts，可在右侧栏查看 Git 差异、源码或终端输出。',
      files: [{ name: 'test-report.md', size: '1.2 KB', version: 'v1' }],
      changedFiles: [
        { path: 'src/search.ts', additions: 3, deletions: 1 },
        { path: 'tests/search.test.ts', additions: 6, deletions: 0 },
      ],
      guidance: {
        id: 'dev-fix-guidance',
        question: '先别改组件，只补竞态和回车测试',
        continuation: '收到，已跳过组件改动，仅在 src/search.ts 和 tests/search.test.ts 中完成了修复与测试。',
      },
    },
    {
      prompt: '把回车立即搜索也补进测试用例',
      answer: '已补充按回车取消防抖并立即触发搜索的断言，3 项单测全部通过。',
    },
  ],
};

export interface ExampleThread {
  node: BranchNodeSummary;
  contextRemaining: number;
  history: (Turn & { model: string; switchedFrom?: string })[];
  remaining: Turn[];
  anchor?: SelectionAnchor;
  draft: { model: string; effort: string | null; filled: boolean };
}

export interface ExampleTree {
  project: 'default' | 'dev' | 'chats';
  standalone: boolean;
  root: ExampleThread;
  children: ExampleThread[];
  expanded: boolean;
}

export function thread(
  topic: Topic,
  model: string,
  shown = 0,
  quote?: string,
  parent = search.id,
): ExampleThread {
  return {
    node: {
      id: topic.id,
      title: topic.title,
      tree_id: 'preview',
      parent_branch_id: quote ? parent : null,
      depth: quote ? 1 : 0,
      source_message_version_id: quote ? 'example' : null,
      created_at: '',
      updated_at: '',
      active_run: null,
      last_visible_status: null,
    },
    history: topic.turns.slice(0, shown).map((turn) => ({ ...turn, model })),
    remaining: topic.turns.slice(shown),
    contextRemaining: demoPercent(),
    draft: { model, effort: null, filled: !shown },
    anchor: quote
      ? {
          kind: 'selection',
          message_version_id: 'example',
          start_offset: 0,
          end_offset: quote.length,
          exact_text: quote,
          prefix: '',
          suffix: '',
          normalization_version: 1,
        }
      : undefined,
  };
}

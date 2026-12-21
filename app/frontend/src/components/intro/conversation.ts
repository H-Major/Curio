import type { BranchNodeSummary, SelectionAnchor } from '@/types/api';

const code = `let timer
input.oninput = () => {
  clearTimeout(timer)
  timer = setTimeout(search, 300)
}`;

export const debounceAnchor = '防抖';
export const search = {
  title: '优化搜索框请求',
  prompt: '搜索框每输入一个字就请求一次，怎么优化？',
  answer: `给搜索函数加上${debounceAnchor}。每次输入都重新计时，等用户停顿 300 毫秒后再发起请求。`,
  code,
  next: {
    prompt: '搜索框清空时呢？',
    answer: '先取消计时，再判断输入。如果内容为空，就直接清空结果并返回，这样不会发出空请求。',
  },
};
export const debounce = {
  title: '防抖与节流',
  prompt: '防抖和节流有什么区别？',
  answer:
    '防抖等连续操作结束后再执行一次，适合搜索框。节流在固定间隔内最多执行一次，适合滚动时更新进度。',
  next: {
    prompt: '能举个例子吗？',
    answer:
      '假设你每隔 100 毫秒输入一个字。设为 300 毫秒防抖时，只有停下来才会搜索。设为 300 毫秒节流时，连续输入期间也会定期搜索。',
  },
};
export const race = {
  title: '处理请求竞态',
  prompt: '如果旧请求比新请求更晚返回呢？',
  answer:
    '给每次请求分配一个递增的序号。收到响应时，只有序号和最新请求一致才更新搜索结果。还可以用 AbortController 取消上一次请求。',
  next: {
    prompt: '怎样取消上一次请求？',
    answer:
      '每次输入时先调用上一个控制器的 abort()，再创建新的 AbortController，把它的 signal 传给 fetch。这样等待防抖计时结束时，旧请求就已经取消了。',
  },
};

export interface ExampleThread {
  node: BranchNodeSummary;
  content: {
    title: string;
    prompt: string;
    answer: string;
    code?: string;
    next: { prompt: string; answer: string };
  };
  anchor?: SelectionAnchor;
  model: string;
  followUpModel?: string;
}

// Supply only local data to the same header and quote components as the workspace.
export function thread(
  id: string,
  content: ExampleThread['content'],
  model: string,
  quote?: string,
): ExampleThread {
  return {
    node: {
      id,
      title: content.title,
      tree_id: 'preview',
      parent_branch_id: quote ? 'search' : null,
      depth: quote ? 1 : 0,
      source_message_version_id: quote ? 'example' : null,
      created_at: '',
      updated_at: '',
      active_run: null,
      last_visible_status: null,
    },
    content,
    model,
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

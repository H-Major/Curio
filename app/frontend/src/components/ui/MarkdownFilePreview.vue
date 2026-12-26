<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { setSourceVisible } from '@/engine/domHighlighter';
import { ThrottledRenderController } from '@/engine/throttledRenderer';
import type { MarkdownThemeId } from '@/lib/markdownTheme';

const props = defineProps<{
  active: boolean;
  readonly?: boolean;
  theme: 'light' | 'dark';
  markdownTheme?: MarkdownThemeId;
}>();
const draft = defineModel<string>({ required: true });
const root = ref<HTMLElement>();
// 勾选只改一个字符，无需重绘整篇文档或重启异步高亮。
let current = '';
let renderedTheme: string | undefined;
let renderedMarkdownTheme: MarkdownThemeId | undefined;
function validOffset(offset: number) {
  return Number.isInteger(offset) && /^\[[ xX]\]$/.test(current.slice(offset - 1, offset + 2));
}
function changeTask(event: Event) {
  const box = event.target;
  if (
    props.readonly ||
    !props.active ||
    !(box instanceof HTMLInputElement) ||
    draft.value !== current
  )
    return;
  const offset = Number(box.dataset.offset);
  if (!validOffset(offset)) return;
  const mark = box.checked ? (box.value === 'X' ? 'X' : 'x') : ' ';
  current = current.slice(0, offset) + mark + current.slice(offset + 1);
  draft.value = current;
}

const renderer = new ThrottledRenderController({
  onRendered({ html }) {
    const container = root.value;
    if (!container) return;
    const active = document.activeElement;
    const focused =
      active instanceof HTMLInputElement && container.contains(active)
        ? active.dataset.offset
        : undefined;
    // 仅在净化后的列表上创建原生控件。异步高亮完成时以最新草稿恢复勾选与焦点。
    container.innerHTML = html;
    // 附件中的链接只显示内容，不允许从文件跳转或启动外部应用。
    if (props.readonly) {
      for (const link of container.querySelectorAll('a')) link.replaceWith(...link.childNodes);
    }
    for (const item of container.querySelectorAll<HTMLLIElement>('li[data-task-offset]')) {
      const offset = Number(item.dataset.taskOffset);
      if (!validOffset(offset)) continue;
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.disabled = !!props.readonly;
      box.dataset.offset = String(offset);
      box.checked = current[offset] !== ' ';
      box.value = current[offset] === 'X' ? 'X' : 'x';
      const end = current.indexOf('\n', offset);
      box.setAttribute(
        'aria-label',
        current.slice(offset + 2, end < 0 ? undefined : end).trim() || '任务',
      );
      const first = item.firstElementChild;
      (first?.tagName === 'P' ? first : item).prepend(box);
      if (focused === box.dataset.offset) box.focus({ preventScroll: true });
    }
  },
});
onMounted(() => {
  watch(
    () => (props.active ? ([draft.value, props.theme, props.markdownTheme] as const) : null),
    (next) => {
      if (!next) return;
      const [text, theme, markdownTheme] = next;
      if (text === current && theme === renderedTheme && markdownTheme === renderedMarkdownTheme)
        return;
      current = text;
      renderedTheme = theme;
      renderedMarkdownTheme = markdownTheme;
      renderer.schedule(text, { filePreview: true, theme, markdownTheme });
    },
    { immediate: true },
  );
});
onBeforeUnmount(() => renderer.dispose());

function toggleSource(event: MouseEvent) {
  const target = event.target;
  if (!(target instanceof Element)) return;
  const source = target.closest('.curio-source-toggle')?.previousElementSibling;
  if (source instanceof HTMLElement) setSourceVisible(source, source.hidden);
}
</script>

<template>
  <div
    ref="root"
    class="curio-prose file-preview min-h-0 min-w-0 overflow-auto"
    :class="
      readonly ? 'read-only overscroll-contain p-4' : 'flex-1 rounded-lg bg-[var(--bg-canvas)] p-3'
    "
    aria-label="Markdown 预览"
    role="region"
    tabindex="0"
    @change="changeTask"
    @click="toggleSource"
  />
</template>

<style scoped>
.file-preview {
  overflow-wrap: anywhere;
}

.file-preview :deep(pre) {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.file-preview.read-only :deep(table) {
  display: table;
  table-layout: fixed;
}

.file-preview :deep(ul > li[data-task-offset]) {
  list-style: none;
}

.file-preview :deep(input[type='checkbox']) {
  width: 1em;
  height: 1em;
  margin-inline-end: 0.5em;
  vertical-align: -0.1em;
  accent-color: var(--text-secondary);
}

.file-preview :deep(input[type='checkbox']:enabled) {
  cursor: pointer;
}

.file-preview :deep(ul > li[data-task-offset] > input),
.file-preview :deep(ul > li[data-task-offset] > p:first-child > input) {
  margin-inline-start: -1.5em;
}
</style>

<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { setSourceVisible } from '@/engine/domHighlighter';
import { ThrottledRenderController } from '@/engine/throttledRenderer';
import type { MarkdownThemeId } from '@/lib/markdownTheme';

const tr = useDisplayText();

const props = defineProps<{
  active: boolean;
  readonly?: boolean;
  flat?: boolean;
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
      readonly
        ? 'read-only overscroll-contain p-4'
        : flat
          ? 'flex-1 bg-[var(--bg-canvas)]'
          : 'flex-1 rounded-lg bg-[var(--bg-canvas)] p-3'
    "
    :aria-label="tr('Markdown 预览')"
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
  transition: color var(--duration-fast) var(--ease-standard);
}

.file-preview :deep(input[type='checkbox']) {
  appearance: none;
  -webkit-appearance: none;
  position: relative;
  display: inline-grid;
  place-items: center;
  width: 1.05em;
  height: 1.05em;
  margin-inline-end: 0.55em;
  vertical-align: -0.18em;
  border-radius: 4.5px;
  border: 1.5px solid var(--border-strong);
  background: transparent;
  transition:
    background-color var(--duration-fast) var(--ease-standard),
    border-color var(--duration-fast) var(--ease-standard),
    transform 120ms var(--ease-standard);
}

.file-preview :deep(input[type='checkbox']::after) {
  content: '';
  width: 0.72em;
  height: 0.72em;
  background-color: var(--accent-primary-foreground);
  opacity: 0;
  transform: scale(0.65);
  transition:
    opacity 120ms var(--ease-standard),
    transform var(--duration-fast) var(--ease-standard);
  -webkit-mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16' fill='none' stroke='black' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M3.5 8.5 6.5 11.5 12.5 4.5'/%3E%3C/svg%3E")
    center / contain no-repeat;
  mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16' fill='none' stroke='black' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M3.5 8.5 6.5 11.5 12.5 4.5'/%3E%3C/svg%3E")
    center / contain no-repeat;
}

.file-preview :deep(input[type='checkbox']:enabled) {
  cursor: pointer;
}

.file-preview :deep(input[type='checkbox']:enabled:hover) {
  border-color: var(--accent-primary);
  background: var(--accent-primary-soft);
}

.file-preview :deep(input[type='checkbox']:enabled:active) {
  transform: scale(0.92);
}

.file-preview :deep(input[type='checkbox']:checked) {
  border-color: var(--accent-primary);
  background-color: var(--accent-primary);
}

.file-preview :deep(input[type='checkbox']:checked::after) {
  opacity: 1;
  transform: scale(1);
}

.file-preview :deep(input[type='checkbox']:disabled) {
  opacity: 0.72;
}

.file-preview :deep(ul > li[data-task-offset] > input),
.file-preview :deep(ul > li[data-task-offset] > p:first-child > input) {
  margin-inline-start: -1.6em;
}

.file-preview :deep(li[data-task-offset]:has(> input[type='checkbox']:checked)),
.file-preview :deep(li[data-task-offset]:has(> p:first-child > input[type='checkbox']:checked)) {
  color: var(--text-muted);
  text-decoration: line-through;
  text-decoration-color: color-mix(in srgb, var(--text-muted) 55%, transparent);
}

.file-preview :deep(li[data-task-offset]:has(> input[type='checkbox']:checked) code),
.file-preview
  :deep(li[data-task-offset]:has(> p:first-child > input[type='checkbox']:checked) code) {
  display: inline-block;
  text-decoration: none;
  opacity: 0.72;
}
</style>

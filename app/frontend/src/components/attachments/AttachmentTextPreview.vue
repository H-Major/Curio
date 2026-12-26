<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { MarkdownFilePreview } from '@/components/ui/markdownFile';
import { useSettingsStore } from '@/stores';

const props = defineProps<{
  text: string;
  markdown: boolean;
  source: boolean;
  numbered?: boolean;
  highlight?: { start: number; end: number } | null;
}>();
const settings = useSettingsStore();
const rendered = computed(() => props.markdown && !props.source);
// 源码按需创建。两种视图保留各自的滚动容器，切换时不重新读取文件。
const sourceOpened = ref(!rendered.value);
watch(rendered, (active) => {
  if (!active) sourceOpened.value = true;
});
const lines = computed(() => props.text.split('\n'));
const sourceEl = ref<HTMLElement>();
onMounted(() => {
  if (!props.highlight) return;
  sourceEl.value
    ?.querySelector(`[data-line-number="${props.highlight.start}"]`)
    ?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
});
</script>

<template>
  <MarkdownFilePreview
    v-if="markdown"
    v-show="rendered"
    :model-value="text"
    :active="rendered"
    :theme="settings.resolvedTheme"
    :markdown-theme="settings.localPrefs.markdownTheme"
    readonly
  />
  <div
    v-if="sourceOpened"
    v-show="!rendered"
    ref="sourceEl"
    class="min-h-0 overflow-y-auto overscroll-contain py-4 font-mono text-sm leading-6 [overflow-wrap:anywhere]"
    :data-testid="numbered ? 'viewer-text-content' : undefined"
    tabindex="0"
  >
    <pre v-if="!numbered" class="px-4 whitespace-pre-wrap" v-text="text" />
    <template v-else>
      <div
        v-for="(line, idx) in lines"
        :key="idx"
        :data-line-number="idx + 1"
        :data-highlighted="
          String(!!highlight && idx + 1 >= highlight.start && idx + 1 <= highlight.end)
        "
        class="flex gap-3 px-3 transition-colors duration-200 data-[highlighted=true]:bg-[var(--anchor-tint-hover)] motion-reduce:transition-none"
      >
        <span class="min-w-6 text-right text-[var(--text-muted)] tabular-nums select-none">{{
          idx + 1
        }}</span>
        <span class="min-w-0 flex-1 whitespace-pre-wrap" v-text="line || ' '" />
      </div>
    </template>
  </div>
</template>

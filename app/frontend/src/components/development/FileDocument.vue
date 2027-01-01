<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed, ref } from 'vue';
import { ChevronLeft, Download, FileCode2, FileText, RefreshCw, Save } from 'lucide-vue-next';
import { downloadBlob } from '@/lib/utils';
import Button from '@/components/ui/Button.vue';
import MarkdownViewToggle from '@/components/ui/MarkdownViewToggle.vue';
import { isMarkdownFile, MarkdownFilePreview } from '@/components/ui/markdownFile';
import PulseDots from '@/components/ui/PulseDots.vue';
import type { MarkdownThemeId } from '@/lib/markdownTheme';

const tr = useDisplayText();

const props = defineProps<{
  path: string;
  dirty: boolean;
  busy?: boolean;
  saving?: boolean;
  conflict?: boolean;
  theme: 'light' | 'dark';
  markdownTheme?: MarkdownThemeId;
  demo?: boolean;
  initialPreview?: boolean;
}>();
const draft = defineModel<string>({ required: true });
const emit = defineEmits<{ back: []; reload: []; save: []; preview: [value: boolean] }>();
const markdown = isMarkdownFile(props.path);
const preview = ref(markdown && props.initialPreview !== false);
const sourceOpened = ref(!preview.value);
function download() {
  const name = props.path.split('/').at(-1) || 'download.txt';
  downloadBlob(new Blob([draft.value], { type: 'application/octet-stream' }), name);
}
function toggleView() {
  sourceOpened.value = true;
  preview.value = !preview.value;
  emit('preview', preview.value);
}
const reloadLabel = computed(() => (props.demo ? tr('还原示例内容') : '重新读取'));
const iconSize = props.demo ? 14 : 19;
const iconClass = props.demo ? 'size-6.5 rounded-md' : 'size-9 rounded-full';
</script>

<template>
  <div
    class="flex min-h-0 min-w-0 flex-1 flex-col"
    @keydown.ctrl.s.prevent="emit('save')"
    @keydown.meta.s.prevent="emit('save')"
  >
    <div
      class="flex items-center"
      :class="
        demo
          ? 'gap-1.5 border-b border-[var(--border-default)] bg-[var(--bg-sidebar)] px-3 py-2'
          : 'mb-2'
      "
    >
      <Button
        v-if="!demo"
        variant="ghost"
        size="iconSm"
        class="size-9 rounded-full @xl:hidden"
        :title="tr('返回文件树')"
        :aria-label="tr('返回文件树')"
        @click="emit('back')"
      >
        <ChevronLeft :size="20" :stroke-width="1.75" aria-hidden="true" />
      </Button>
      <component
        :is="markdown ? FileText : FileCode2"
        v-if="demo"
        :size="13"
        :stroke-width="1.8"
        aria-hidden="true"
        class="shrink-0"
        :class="markdown ? 'text-[var(--accent-primary)]' : 'text-[var(--text-secondary)]'"
      />
      <span
        class="flex min-w-0 flex-1 items-center gap-1.5 truncate font-mono text-xs"
        :class="demo ? 'text-[var(--text-primary)]' : ''"
        :title="path"
      >
        <span
          v-if="demo && dirty"
          class="size-1.5 shrink-0 rounded-full bg-[var(--accent-primary)]"
          aria-hidden="true"
        />
        <span class="truncate">{{ !demo && dirty ? '● ' : '' }}{{ path }}</span>
      </span>
      <MarkdownViewToggle
        v-if="markdown"
        :preview="preview"
        :compact="demo"
        :labeled="demo"
        @click="toggleView"
      />
      <Button
        v-if="!demo"
        variant="ghost"
        size="iconSm"
        :class="iconClass"
        :title="tr('下载当前内容')"
        :aria-label="tr('下载当前内容')"
        :disabled="busy"
        @click="download"
      >
        <Download :size="iconSize - 1" :stroke-width="1.75" aria-hidden="true" />
      </Button>
      <Button
        v-if="!demo || dirty"
        variant="ghost"
        size="iconSm"
        :class="iconClass"
        :title="reloadLabel"
        :aria-label="reloadLabel"
        :disabled="busy"
        @click="emit('reload')"
      >
        <RefreshCw :size="iconSize - 1" :stroke-width="1.75" aria-hidden="true" />
      </Button>
      <Button
        variant="ghost"
        size="iconSm"
        :class="
          demo && dirty
            ? `${iconClass} bg-[var(--accent-primary-soft)] text-[var(--accent-primary)] hover:bg-[var(--anchor-tint-hover)] hover:text-[var(--accent-primary)]`
            : iconClass
        "
        :title="tr('保存')"
        :aria-label="tr('保存')"
        :aria-busy="saving"
        :disabled="!dirty || busy || conflict"
        @click="emit('save')"
      >
        <PulseDots v-if="saving" />
        <Save v-else :size="iconSize" :stroke-width="1.75" aria-hidden="true" />
      </Button>
    </div>
    <slot />
    <MarkdownFilePreview
      v-if="markdown"
      v-show="preview"
      v-model="draft"
      :active="preview"
      :flat="demo"
      :theme="theme"
      :markdown-theme="markdownTheme"
      :class="demo ? 'demo-markdown-preview px-3.5 py-3' : ''"
    />
    <textarea
      v-if="sourceOpened"
      v-show="!preview"
      v-model="draft"
      :aria-label="demo ? tr('编辑 ') + path : path"
      spellcheck="false"
      autocorrect="off"
      autocapitalize="off"
      wrap="soft"
      rows="9"
      class="min-h-0 w-full bg-[var(--bg-canvas)] font-mono outline-none focus:ring-1 focus:ring-[var(--accent-primary)]"
      :class="
        demo
          ? 'flex-1 resize-none px-3.5 py-3 text-xs leading-relaxed text-[var(--text-primary)] focus:ring-inset'
          : 'flex-1 resize-none rounded-lg p-3 text-base leading-6 sm:text-sm'
      "
    />
  </div>
</template>

<style scoped>
.demo-markdown-preview {
  --reading-font-size: 13px;
  --reading-line-height: 1.58;
}
</style>

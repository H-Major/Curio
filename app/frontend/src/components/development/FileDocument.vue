<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue';
import { ChevronLeft, CodeXml, Eye, RefreshCw, Save } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import type { MarkdownThemeId } from '@/lib/markdownTheme';

const MarkdownFilePreview = defineAsyncComponent({
  loader: () => import('./MarkdownFilePreview.vue'),
  loadingComponent: ContentSkeleton,
  delay: 180,
});
const props = defineProps<{
  path: string;
  dirty: boolean;
  busy?: boolean;
  saving?: boolean;
  conflict?: boolean;
  theme: 'light' | 'dark';
  markdownTheme?: MarkdownThemeId;
  demo?: boolean;
}>();
const draft = defineModel<string>({ required: true });
const emit = defineEmits<{ back: []; reload: []; save: [] }>();
const markdown = /\.(?:md|markdown)$/i.test(props.path);
const preview = ref(markdown);
const sourceOpened = ref(!markdown);
function toggleView() {
  sourceOpened.value = true;
  preview.value = !preview.value;
}
const toggleLabel = computed(() => (preview.value ? '查看源码' : '查看 Markdown 预览'));
const reloadLabel = computed(() => (props.demo ? '还原示例内容' : '重新读取'));
const iconSize = props.demo ? 15 : 19;
const iconClass = props.demo ? 'rounded-full' : 'size-9 rounded-full';
</script>

<template>
  <div
    class="flex min-h-0 min-w-0 flex-1 flex-col"
    @keydown.ctrl.s.prevent="emit('save')"
    @keydown.meta.s.prevent="emit('save')"
  >
    <div
      class="flex items-center"
      :class="demo ? 'border-b border-[var(--border-default)] px-2 py-1' : 'mb-2'"
    >
      <Button
        v-if="!demo"
        variant="ghost"
        size="iconSm"
        class="size-9 rounded-full @xl:hidden"
        title="返回文件树"
        aria-label="返回文件树"
        @click="emit('back')"
      >
        <ChevronLeft :size="20" :stroke-width="1.75" aria-hidden="true" />
      </Button>
      <span class="min-w-0 flex-1 truncate font-mono text-xs" :title="path">
        {{ dirty ? '● ' : '' }}{{ path }}
      </span>
      <Button
        v-if="markdown"
        variant="ghost"
        size="iconSm"
        :class="iconClass"
        :title="toggleLabel"
        :aria-label="toggleLabel"
        @click="toggleView"
      >
        <component
          :is="preview ? CodeXml : Eye"
          :size="iconSize"
          :stroke-width="1.75"
          aria-hidden="true"
        />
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
        <RefreshCw :size="iconSize - 2" :stroke-width="1.75" aria-hidden="true" />
      </Button>
      <Button
        variant="ghost"
        size="iconSm"
        :class="iconClass"
        title="保存"
        aria-label="保存"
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
      :theme="theme"
      :markdown-theme="markdownTheme"
      :class="{ 'max-h-72 text-xs': demo }"
    />
    <textarea
      v-if="sourceOpened"
      v-show="!preview"
      v-model="draft"
      :aria-label="demo ? '编辑 ' + path : path"
      spellcheck="false"
      autocorrect="off"
      autocapitalize="off"
      wrap="soft"
      rows="9"
      class="min-h-0 w-full bg-[var(--bg-canvas)] font-mono outline-none focus:ring-1 focus:ring-[var(--accent-primary)]"
      :class="
        demo
          ? 'resize-y p-2.5 text-[11px] leading-relaxed focus:ring-inset'
          : 'flex-1 resize-none rounded-lg p-3 text-base leading-6 sm:text-sm'
      "
    />
  </div>
</template>

<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import { computed, onMounted, ref, shallowRef } from 'vue';
import { ArrowLeft, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useLatestRead } from '@/composables/useLatestRead';
import { diffLines, groupLabels, type GitFile } from '@/engine/gitPanel';
import { useDevelopment,problem, type GitPatch, type Notice} from '@/lib/development';
const {files} = useDevelopment();
import type { Project } from '@/types/api';
import ActionNotice from './ActionNotice.vue';
import GitRows from './GitRows.vue';

const props = defineProps<{ project: Project; file: GitFile }>();
const emit = defineEmits<{ back: [] }>();
const patch = shallowRef<GitPatch>();
const error = ref<Notice>();
const { read, reading } = useLatestRead();
const rows = computed(() => diffLines(patch.value?.text ?? ''));
const back = ref<HTMLButtonElement>();
async function load() {
  const { scope, path, original } = props.file;
  error.value = undefined;
  try {
    const response = await read((signal) =>
      files<GitPatch>(
        props.project,
        'diff',
        {
          scope,
          path,
          ...(original && { original_path: original }),
        },
        signal,
      ),
    );
    if (response) patch.value = response;
  } catch (e) {
    error.value = problem(e);
  }
}
onMounted(() => {
  back.value?.focus({ preventScroll: true });
  void load();
});
</script>

<template>
  <section
    class="flex h-full min-h-0 flex-col gap-2 text-xs"
    @keydown.esc.prevent.stop="emit('back')"
  >
    <div class="flex items-center gap-1">
      <button
        ref="back"
        type="button"
        aria-label="返回更改列表"
        title="返回更改列表"
        class="grid size-8 shrink-0 place-items-center rounded-lg hover:bg-[var(--bg-subtle)]"
        @click="emit('back')"
      >
        <ArrowLeft :size="17" />
      </button>
      <div class="min-w-0 flex-1">
        <p class="text-[var(--text-muted)]">
          {{ tr(file.scope === 'unstaged' ? '未暂存' : groupLabels[file.scope])
          }}<template v-if="file.scope === 'staged' || file.scope === 'unstaged'">
            · {{ tr(file.label) }}</template
          >
        </p>
        <p class="max-h-20 overflow-y-auto break-all font-mono">
          <template v-if="file.original">{{ file.original }} → </template>{{ file.path }}
        </p>
      </div>
      <Button size="iconSm" variant="ghost" title="刷新文件差异" :disabled="reading" @click="load">
        <PulseDots v-if="reading" /><RefreshCw v-else :size="15" />
      </Button>
    </div>
    <ActionNotice :notice="error" />
    <ContentSkeleton v-if="reading && !patch" />
    <p v-if="patch?.truncated" class="text-[var(--status-warning)]">差异较大，仅显示开头部分。</p>
    <p v-if="patch && !rows.length" class="p-3 text-center text-[var(--text-muted)]">
      当前没有可显示的差异。
    </p>
    <GitRows
      v-else-if="rows.length"
      v-slot="{ row }"
      :rows="rows"
      :height="22"
      variable
      class="min-h-0 flex-1 rounded-lg border border-[var(--border-default)] bg-[var(--bg-canvas)] font-mono"
      tabindex="0"
      aria-label="文件差异"
    >
      <div class="flex min-w-full leading-[22px]" :class="row.kind">
        <span
          v-if="row.kind !== 'hunk' && row.kind !== 'meta'"
          class="sticky left-0 flex shrink-0 border-r border-[var(--border-default)] bg-[var(--bg-surface)] pr-1.5 text-right text-[11px] text-[var(--text-muted)] select-none"
        >
          <span class="w-[5ch]">{{ row.before }}</span><span class="w-[5ch]">{{ row.after }}</span>
        </span>
        <span class="min-w-0 whitespace-break-spaces wrap-anywhere px-2">{{ row.text }}</span>
      </div>
    </GitRows>
  </section>
</template>

<style scoped>
.add {
  background: var(--status-success-soft);
  color: var(--status-success);
}
.remove {
  background: var(--status-danger-soft);
  color: var(--status-danger);
}
.hunk {
  background: var(--control-selected);
  color: var(--text-primary);
}
.meta {
  color: var(--text-secondary);
}
</style>

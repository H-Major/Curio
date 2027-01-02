<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, nextTick, ref } from 'vue';
import { ChevronLeft, FolderCode } from 'lucide-vue-next';
import RecentSessionPicker from './RecentSessionPicker.vue';
import ProjectFolder from '@/components/layout/ProjectFolder.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import Button from '@/components/ui/Button.vue';
import Dialog from '@/components/ui/Dialog.vue';
import ImportCheckbox from '@/components/ui/ImportCheckbox.vue';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import {
  useSessionImport,
  type LocalSession,
  type PendingProject,
} from '@/composables/useSessionImport';
import { harnessLabel } from '@/lib/harnessLabel';
import { useSettingsStore } from '@/stores/settings';
import type { Project, ModelCapability } from '@/types/api';

const tr = useDisplayText();

const props = defineProps<{ project: Project | PendingProject; open: boolean }>();
const emit = defineEmits<{ close: []; minimize: []; confirm: [ids: string[]] }>();
const pending = 'import_id' in props.project ? props.project : undefined;
const settings = useSettingsStore();
const {
  sessions,
  unavailable,
  filter,
  sources,
  visible,
  selected,
  selectedHere,
  eligible,
  all,
  toggle,
  toggleAll,
  selectRecent,
  loading,
  load,
  error,
  progress,
  preview,
  inspect,
  turns,
  reading,
  readError,
  back,
  submit,
} = useSessionImport(
  props.project,
  () => props.open,
  () => emit('close'),
  (ids) => emit('confirm', ids),
);
function dismiss() {
  if (progress.value) emit('minimize');
  else emit('close');
}
const canSubmit = computed(() => {
  if (loading.value || reading.value || progress.value) return false;
  if (!pending) return selected.value.size > 0;
  // Confirming an empty selection clears an earlier choice.
  return !error.value && (selected.value.size > 0 || pending.sessionIds.length > 0);
});
const fallback = computed(() => {
  const choices = new Map<string, ModelCapability | undefined>();
  for (const id of sources.value) {
    const choice = settings.newSessionCombo(id, 'id' in props.project ? props.project.id : '');
    const entry = settings.harness(id);
    const available = settings.modelsFor(id, 'ask', false);
    choices.set(
      id,
      available.find((m) => m.id === choice.model) ??
        available.find((m) => m.id === entry?.default_model),
    );
  }
  return choices;
});
const list = ref<HTMLElement>();
const returnButton = ref<HTMLButtonElement>();
let previous: HTMLElement | null = null;
function show(row: LocalSession, event: MouseEvent) {
  previous = event.currentTarget as HTMLElement;
  void inspect(row);
  void nextTick(() => returnButton.value?.focus());
}
function returnToList() {
  back();
  void nextTick(() => previous?.focus({ preventScroll: true }));
}
function selectFilter(id: string) {
  filter.value = id;
  if (list.value) list.value.scrollTop = 0;
}
const clock = new Intl.DateTimeFormat('zh-CN', {
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});
const fullDate = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'long', timeStyle: 'short' });
const dayOnly = new Intl.DateTimeFormat('zh-CN', { month: 'short', day: 'numeric' });
const dateWithYear = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric',
  month: 'short',
  day: 'numeric',
});
const today = new Date();
const yesterday = new Date(today);
yesterday.setDate(today.getDate() - 1);
function displayTime(stamp: string) {
  const date = new Date(stamp);
  if (!Number.isFinite(date.getTime()) || !date.getTime()) return '—';
  const day = date.toDateString();
  if (day === today.toDateString() || day === yesterday.toDateString())
    return tr(day === today.toDateString() ? '今天' : '昨天') + ' ' + clock.format(date);
  return (date.getFullYear() === today.getFullYear() ? dayOnly : dateWithYear).format(date);
}
</script>
<template>
  <Dialog
    :open="open"
    title="导入会话"
    max-width-class="max-w-[52rem]"
    class="bg-[var(--bg-canvas)]"
    body-class="@container flex min-h-0 flex-col !overflow-hidden pt-3 pb-0"
    @close="dismiss"
  >
    <template #header>
      <div class="flex min-w-0 items-center gap-4">
        <h2 class="shrink-0 text-lg font-semibold">{{ tr('导入会话') }}</h2>
        <div
          class="flex min-w-0 items-center gap-1.5 text-[13px] text-[var(--text-secondary)]"
          :title="'path' in project ? project.path : project.development?.path"
        >
          <ProjectFolder v-if="'id' in project" :project="project" :size="16" />
          <FolderCode v-else :size="16" class="shrink-0" />
          <span class="truncate">{{ project.title }}</span>
        </div>
      </div>
    </template>
    <div v-show="!preview" class="flex min-h-0 flex-col">
      <div v-if="loading" role="status" class="empty"><PulseDots />正在读取会话</div>
      <template v-else>
        <div v-if="sessions.length" class="filters" role="group" aria-label="按 Harness 筛选">
          <Button
            size="sm"
            class="h-9"
            :aria-pressed="filter === 'all'"
            :variant="filter === 'all' ? 'subtle' : 'ghost'"
            @click="selectFilter('all')"
            >{{ tr('全部') }}</Button
          >
          <Button
            v-for="id in sources"
            :key="id"
            size="sm"
            class="h-9 min-w-0 px-1"
            :aria-label="harnessLabel(id)"
            :title="harnessLabel(id)"
            :aria-pressed="filter === id"
            :variant="filter === id ? 'subtle' : 'outline'"
            @click="selectFilter(id)"
          >
            <HarnessIcon :harness="id" :size="15" />
            <span class="source-label truncate">{{
              id === 'dsh' ? 'DeepSeek' : harnessLabel(id)
            }}</span>
          </Button>
        </div>
        <p v-if="unavailable.length" class="mt-2 text-xs text-[var(--text-secondary)]">
          {{ unavailable.map(harnessLabel).join('、') }} 的本地会话索引暂时无法读取。
        </p>
        <template v-if="sessions.length">
          <div
            class="flex min-h-11 shrink-0 flex-wrap items-center justify-between gap-x-2 gap-y-1 py-1.5 text-xs text-[var(--text-secondary)]"
          >
            <span v-if="selectedHere === selected.size" aria-live="polite">{{
              tr('共 {total} 个会话，已选 {selected} 个')
                .replace('{total}', String(visible.length))
                .replace('{selected}', String(selected.size))
            }}</span>
            <span v-else aria-live="polite"
              >本页已选 {{ selectedHere }} / {{ visible.length }}，合计 {{ selected.size }} 个</span
            >
            <div class="ml-auto flex items-center gap-1">
              <RecentSessionPicker
                :disabled="!!progress || !eligible.length"
                @select="selectRecent"
              />
              <Button
                size="xs"
                variant="ghost"
                class="[@media(pointer:coarse)]:h-11"
                :disabled="!!progress || !eligible.length"
                @click="toggleAll"
                >{{ tr(all ? '取消全选' : '全选') }}</Button
              >
            </div>
          </div>
          <div
            ref="list"
            class="session-list min-h-0 overflow-y-auto"
            :class="{ single: filter !== 'all' }"
          >
            <div
              class="session-grid sticky top-0 z-10 h-8 bg-[var(--bg-canvas)] text-xs text-[var(--text-muted)]"
            >
              <span></span>
              <span v-if="filter === 'all'" class="source"
                ><span class="wide">Harness</span><span class="narrow">{{ tr('来源') }}</span></span
              >
              <span>{{ tr('会话名称') }}</span><span class="rounds">{{ tr('轮数') }}</span
              ><span class="when">{{ tr('最后活动') }}</span>
            </div>
            <article
              v-for="row in visible"
              :key="row.session_id"
              class="session-grid min-h-[3.1rem] border-t border-[var(--border-default)] text-[13px] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
            >
              <ImportCheckbox
                :label="'导入 ' + row.title"
                :checked="selected.has(row.session_id)"
                :disabled="!!progress || row.count === 0"
                @toggle="toggle(row.session_id)"
              />
              <span v-if="filter === 'all'" class="source" :title="harnessLabel(row.harness_id)">
                <HarnessIcon :harness="row.harness_id" :size="17" />
                <span class="sr-only">{{ harnessLabel(row.harness_id) }}</span>
              </span>
              <button
                type="button"
                class="name rounded-sm focus-visible:outline-offset-[-1px] flex min-w-0 cursor-pointer items-center gap-2 py-3 pr-1 text-left text-sm text-[var(--text-primary)]"
                :disabled="!!progress"
                :aria-label="'预览 ' + row.title"
                @click="show(row, $event)"
              >
                <span
                  :title="
                    row.model ||
                    (fallback.get(row.harness_id)?.label
                      ? '当前模型 · ' + fallback.get(row.harness_id)?.label
                      : '原模型未知')
                  "
                  class="flex shrink-0"
                >
                  <ModelIcon :model="row.model || fallback.get(row.harness_id)" :size="17" />
                </span>
                <span class="truncate hover:underline" :title="row.title">{{ row.title }}</span>
              </button>
              <span class="rounds">{{ row.count ?? '—' }}</span>
              <time
                class="when"
                :datetime="row.updated_at"
                :title="fullDate.format(new Date(row.updated_at))"
                >{{ displayTime(row.updated_at) }}</time
              >
            </article>
          </div>
        </template>
        <p v-else-if="!error" class="empty">此目录暂无可导入的会话</p>
        <div
          v-if="error"
          class="flex items-center justify-between gap-2 py-2 text-xs text-[var(--status-danger)]"
          role="alert"
        >
          {{ error
          }}<Button v-if="!sessions.length" variant="ghost" size="xs" @click="load"
            >重新读取</Button
          >
        </div>
      </template>
    </div>
    <section
      v-if="preview"
      aria-label="会话预览"
      class="flex min-h-0 flex-col gap-3"
      @keydown.esc.stop.prevent="returnToList"
    >
      <button
        ref="returnButton"
        class="flex w-fit cursor-pointer items-center gap-1 text-sm text-[var(--text-secondary)]"
        type="button"
        @click="returnToList"
      >
        <ChevronLeft :size="16" />返回列表
      </button>
      <div class="flex min-w-0 items-center gap-2">
        <ModelIcon :model="preview.model || fallback.get(preview.harness_id)" :size="17" />
        <h3 class="truncate text-sm font-medium" :title="preview.title">{{ preview.title }}</h3>
      </div>
      <div class="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
        <HarnessIcon :harness="preview.harness_id" :size="15" />{{
          harnessLabel(preview.harness_id)
        }}
        · {{ displayTime(preview.updated_at) }}
      </div>
      <div v-if="reading" class="empty" role="status"><PulseDots />正在读取问答</div>
      <p v-else-if="readError" class="empty" role="alert">{{ readError }}</p>
      <div v-else class="min-h-0 overflow-y-auto text-sm leading-6 break-words whitespace-pre-wrap">
        <article v-for="(turn, i) in turns" :key="i" class="py-2">
          <p class="ml-auto w-fit max-w-[85%] rounded-2xl bg-[var(--bg-subtle)] px-4 py-2">
            {{ turn.question }}
          </p>
          <div
            v-if="turn.model"
            class="mt-4 flex items-center gap-1.5 text-xs text-[var(--text-muted)]"
          >
            <ModelIcon :model="turn.model" :size="14" />{{ turn.model }}
          </div>
          <p class="mt-2">{{ turn.answer }}</p>
        </article>
      </div>
      <Button
        variant="outline"
        class="mb-3 self-end"
        :disabled="!turns.length"
        @click="toggle(preview.session_id)"
        >{{ selected.has(preview.session_id) ? '取消选择' : '选中会话' }}</Button
      >
    </section>
    <template #footer>
      <span
        role="status"
        class="mr-auto text-xs text-[var(--text-secondary)]"
        :class="{ 'max-[380px]:sr-only': pending }"
        >{{ pending ? tr('随项目一起导入') : progress }}</span
      >
      <Button variant="outline" class="min-w-20 rounded-xl" @click="dismiss">{{
        tr(progress ? '收起' : '取消')
      }}</Button>
      <Button
        class="min-w-28 rounded-xl enabled:bg-[var(--text-primary)] enabled:text-[var(--bg-canvas)] enabled:hover:bg-[var(--text-secondary)]"
        :disabled="!canSubmit"
        @click="submit"
        >{{ pending ? tr('确定') : '导入（' + selected.size + '）' }}</Button
      >
    </template>
  </Dialog>
</template>

<style scoped>
.empty {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 8px;
  padding-block: 3rem;
  font-size: 14px;
  color: var(--text-secondary);
}
.filters {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(0, 1fr);
  grid-template-columns: auto;
  gap: 6px;
}
.session-grid {
  display: grid;
  grid-template-columns: 26px 74px minmax(0, 1fr) 3.5rem 7.5rem;
  align-items: center;
  font-variant-numeric: tabular-nums;
}
.single .session-grid {
  grid-template-columns: 32px minmax(0, 1fr) 3.5rem 7.5rem;
}
.source {
  display: flex;
  align-items: center;
  justify-content: center;
  margin-right: 10px;
}
.rounds,
.when {
  text-align: right;
  padding-right: 6px;
  white-space: nowrap;
}
.narrow {
  display: none;
}
@container (width < 36rem) {
  .source-label,
  .rounds,
  .wide {
    display: none;
  }
  .narrow {
    display: inline;
  }
  .session-grid {
    grid-template-columns: 26px 52px minmax(0, 1fr) 6.8rem;
  }
  .single .session-grid {
    grid-template-columns: 32px minmax(0, 1fr) 6.8rem;
  }
  .when {
    font-size: 12px;
    padding-right: 0;
  }
}
@container (width < 26rem) {
  .session-grid {
    grid-template-columns: 25px 48px minmax(0, 1fr);
  }
  .single .session-grid {
    grid-template-columns: 32px minmax(0, 1fr);
  }
  div.session-grid .when {
    display: none;
  }
  article.session-grid {
    grid-template-rows: auto auto;
    padding-block: 7px;
  }
  article.session-grid > span:first-child,
  article .source {
    grid-row: 1/3;
  }
  .name {
    padding-block: 2px;
  }
  .when {
    grid-column: -2/-1;
    text-align: left;
    padding-left: 25px;
    font-size: 11px;
  }
}
@media (pointer: coarse) {
  .filters button {
    min-height: 44px;
  }
  .session-grid :deep(input)::before {
    content: '';
    position: absolute;
    inset: -12px -10px;
  }
}
</style>

<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';
import { useLayer } from '@/remote/controller';
import ImportCheckbox from '@/components/ui/ImportCheckbox.vue';
import { ChevronRight } from 'lucide-vue-next';
import { ApiError } from '@/api/errors';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import type { PendingProject } from '@/composables/useSessionImport';
import { useProjectImportStore } from '@/stores/projectImport';
import Button from '@/components/ui/Button.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { problem, useDevelopment, type ImportCandidate } from '@/lib/development';
import { useProjectStore } from '@/stores/project';
import ProjectSourceOrder from './ProjectSourceOrder.vue';

const tr = useDisplayText();

const SessionImportDialog = defineAsyncComponent(
  () => import('@/components/development/SessionImportDialog.vue'),
);
const layer = useLayer();
const importer = useProjectImportStore();
const props = defineProps<{ sources: string[]; disabled: boolean; firstUse?: boolean }>();
const candidates = defineModel<ImportCandidate[]>({ required: true });
const emit = defineEmits<{ finish: [] }>();
const projects = useProjectStore();
const { importCandidates } = useDevelopment();
const controller = new AbortController();
onBeforeUnmount(() => controller.abort());

// Observe both the available column and the natural text width, including font changes.
const pathObserver =
  typeof ResizeObserver === 'undefined'
    ? undefined
    : new ResizeObserver((entries) => {
        for (const { target } of entries) {
          const box = target.closest('.directory-path');
          if (box) box.classList.toggle('clipped', box.scrollWidth > box.clientWidth);
        }
      });
const vDirectoryPath = {
  mounted(el: HTMLElement) {
    pathObserver?.observe(el);
    if (el.firstElementChild) pathObserver?.observe(el.firstElementChild);
  },
  beforeUnmount(el: HTMLElement) {
    pathObserver?.unobserve(el);
    if (el.firstElementChild) pathObserver?.unobserve(el.firstElementChild);
  },
};
onBeforeUnmount(() => pathObserver?.disconnect());

const order = ref([...props.sources]);
const filter = ref('all');
watch(
  () => props.sources,
  (ids) => {
    const kept = order.value.filter((id) => ids.includes(id));
    order.value = [...kept, ...ids.filter((id) => !kept.includes(id))];
    if (!ids.includes(filter.value)) filter.value = 'all';
  },
);
const selections = ref(new Map<string, string[]>());
const pending = ref<PendingProject>();
const excluded = ref(new Set<string>());
const expanded = ref('');
watch(filter, () => {
  expanded.value = '';
});
const picked = ref(new Map<string, string>());
const error = ref('');
const submitting = ref(false);
const busy = computed(() => props.disabled || submitting.value || !!importer.progress);
const rows = computed(() =>
  candidates.value.map((item) => {
    const sources = order.value.filter((id) => item.names[id]);
    const preferred = sources.find((id) => item.named_by?.includes(id)) ?? sources[0];
    const choices = [...new Set(sources.map((id) => item.names[id]))];
    const manual = picked.value.get(item.import_id);
    return {
      id: item.import_id,
      path: item.path,
      title: manual && choices.includes(manual) ? manual : (item.names[preferred] ?? choices[0]),
      sources,
      choices,
      count: selections.value.get(item.import_id)?.length ?? 0,
      checked: !excluded.value.has(item.import_id),
    };
  }),
);
const visible = computed(() =>
  rows.value.filter((r) => filter.value === 'all' || r.sources.includes(filter.value)),
);
const checked = computed(() => rows.value.filter((r) => r.checked));
const all = computed(() => checked.value.length === rows.value.length);
watch(
  [order, excluded, picked, selections],
  () => {
    error.value = '';
  },
  { deep: true },
);

function pickName(id: string, name: string) {
  picked.value.set(id, name);
  expanded.value = '';
}

function selectSessions(row: (typeof rows.value)[number]) {
  pending.value = {
    import_id: row.id,
    path: row.path,
    title: row.title,
    sessionIds: selections.value.get(row.id) ?? [],
  };
}

function confirmSessions(ids: string[]) {
  if (!pending.value) return;
  const id = pending.value.import_id;
  if (ids.length) {
    selections.value.set(id, ids);
    excluded.value.delete(id);
  } else selections.value.delete(id);
  pending.value = undefined;
}

function toggle(row: (typeof rows.value)[number]) {
  if (row.checked) excluded.value.add(row.id);
  else excluded.value.delete(row.id);
}

function toggleAll() {
  if (all.value) excluded.value = new Set(rows.value.map((row) => row.id));
  else excluded.value.clear();
}

function remove(ids: Set<string>) {
  if (controller.signal.aborted) return;
  for (const id of ids) selections.value.delete(id);
  candidates.value = candidates.value.filter((item) => !ids.has(item.import_id));
}

async function submit() {
  if (busy.value || pending.value || !checked.value.length) return;
  submitting.value = true;
  const plan = checked.value.map(({ id, path, title }) => ({
    import_id: id,
    working_directory: path,
    title,
  }));
  error.value = '';
  const { signal } = controller;
  try {
    const completed = await importer.submit(
      plan,
      new Map(selections.value),
      remove,
      props.firstUse,
    );
    if (completed && !signal.aborted && props.firstUse) emit('finish');
  } catch (cause) {
    if (signal.aborted) return;
    const notice = problem(cause, '尚未确认导入结果，请核对剩余项目。');
    error.value = notice.message;
    const code = cause instanceof ApiError ? cause.code : '';
    if (notice.uncertain || code === 'DIRECTORY_CHANGED' || code === 'CATALOG_CONFLICT') {
      await projects.refresh().catch(() => {});
      const fresh = await importCandidates(signal).catch(() => null);
      if (signal.aborted) return;
      if (fresh) {
        const available = new Set(fresh.map((item) => item.import_id));
        candidates.value = candidates.value.filter((item) => available.has(item.import_id));
      }
      error.value = notice.uncertain ? notice.message : '项目目录有变化，请核对剩余项目。';
    }
    filter.value = 'all';
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <section
    class="@container mx-auto flex min-h-0 w-full max-w-[56rem] flex-col"
    :class="firstUse ? 'h-full py-4 sm:py-8' : 'h-[calc(100dvh-12rem)] min-h-96'"
    :aria-label="firstUse ? '首次导入项目' : '导入项目'"
  >
    <h1 v-if="firstUse" class="mb-2 text-xl font-semibold tracking-tight">{{ tr('导入项目') }}</h1>
    <p class="mb-4 text-sm text-[var(--text-secondary)]">
      {{ tr('点击顶部 Harness 筛选项目，拖动调整命名优先级。') }}
    </p>
    <ProjectSourceOrder v-model:order="order" v-model:filter="filter" :disabled="busy" />
    <div class="my-2 flex items-center justify-between gap-2">
      <p class="mr-auto text-xs text-[var(--text-secondary)]" aria-live="polite">
        {{
          tr('共 {total} 个目录，已选 {selected} 个')
            .replace('{total}', String(rows.length))
            .replace('{selected}', String(checked.length))
        }}
      </p>
      <slot name="refresh" :busy="busy" />
      <Button variant="ghost" size="sm" :disabled="busy || !rows.length" @click="toggleAll">
        {{ tr(all ? '取消全选' : '全选') }}
      </Button>
    </div>
    <slot />
    <div
      class="project-list min-h-0 flex-1 overflow-y-auto overscroll-contain border-b border-[var(--border-default)]"
    >
      <div
        class="project-grid sticky top-0 z-10 hidden items-center bg-[var(--bg-canvas)] pb-2 text-xs text-[var(--text-muted)] @2xl:grid"
      >
        <span class="pl-7">{{ tr('项目名称（可选）') }}</span>
        <span>{{ tr('项目目录') }}</span>
        <span>Harness</span>
        <span>{{ tr('会话') }}</span>
      </div>
      <article
        v-for="row in visible"
        :key="row.id"
        class="border-t border-[var(--border-default)] py-2.5"
      >
        <div class="project-grid grid items-center">
          <div class="flex min-w-0 items-center gap-2">
            <ImportCheckbox
              :label="'导入 ' + row.path"
              :checked="row.checked"
              :disabled="busy"
              @toggle="toggle(row)"
            />
            <PopoverRoot
              v-if="row.choices.length > 1"
              :open="expanded === row.id"
              @update:open="expanded = $event ? row.id : expanded === row.id ? '' : expanded"
            >
              <PopoverTrigger as-child>
                <button
                  type="button"
                  class="name-trigger inline-flex min-w-0 cursor-pointer items-center gap-1 text-left text-sm font-medium"
                  :disabled="busy"
                >
                  <span class="truncate">{{ row.title }}</span>
                  <ChevronRight
                    :size="15"
                    class="shrink-0 text-[var(--text-muted)] transition-transform"
                    :class="{ 'rotate-90': expanded === row.id }"
                    aria-hidden="true"
                  />
                </button>
              </PopoverTrigger>
              <PopoverPortal :to="layer">
                <PopoverContent
                  side="bottom"
                  align="start"
                  :side-offset="6"
                  :collision-padding="10"
                  hide-when-detached
                  :aria-label="row.path + ' 的项目名'"
                  class="z-[82] flex max-w-[min(32rem,calc(100vw-20px))] flex-wrap items-center gap-1 overflow-y-auto rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]"
                  style="max-height: var(--reka-popover-content-available-height)"
                  @keydown.esc.stop.prevent="expanded = ''"
                >
                  <button
                    v-for="name in row.choices"
                    :key="name"
                    type="button"
                    class="name-option min-w-0 cursor-pointer rounded-full px-2.5 text-[13px] leading-5 [overflow-wrap:anywhere] disabled:cursor-default"
                    :aria-pressed="row.title === name"
                    :disabled="busy"
                    @click="pickName(row.id, name)"
                  >
                    {{ name }}
                  </button>
                </PopoverContent>
              </PopoverPortal>
            </PopoverRoot>
            <span v-else class="truncate text-sm font-medium">{{ row.title }}</span>
          </div>
          <Tooltip
            :text="row.path"
            show-on-click
            class="path-cell min-w-0"
            content-class="z-[79] max-w-[min(32rem,calc(100vw-16px))] [overflow-wrap:anywhere]"
          >
            <button
              type="button"
              class="min-w-0 w-full cursor-help py-1 text-left text-sm leading-relaxed"
            >
              <span v-directory-path class="directory-path"
                ><bdi dir="ltr">{{ row.path }}</bdi></span
              >
            </button>
          </Tooltip>
          <div
            class="project-sources flex flex-wrap items-center gap-2"
            role="group"
            :aria-label="row.path + ' 的 Harness'"
          >
            <span v-for="id in row.sources" :key="id" class="flex" :title="harnessLabel(id)">
              <HarnessIcon :harness="id" :size="17" />
              <span class="sr-only">{{ harnessLabel(id) }}</span>
            </span>
          </div>
          <Button
            size="sm"
            :variant="row.count ? 'subtle' : 'outline'"
            class="session-button rounded-lg tabular-nums [@media(pointer:coarse)]:h-11"
            :disabled="busy"
            aria-haspopup="dialog"
            :aria-description="row.path"
            :title="row.path"
            @click="selectSessions(row)"
          >
            {{
              row.count ? tr('导入会话（{n}）').replace('{n}', String(row.count)) : tr('导入会话')
            }}
          </Button>
        </div>
      </article>
      <p v-if="!visible.length" class="py-6 text-sm text-[var(--text-muted)]">暂无可导入的项目</p>
    </div>
    <p v-if="error" role="alert" class="mt-3 text-sm text-[var(--status-danger)]">{{ error }}</p>
    <p v-else class="mt-3 text-xs text-[var(--text-secondary)]">
      {{
        tr(
          firstUse
            ? '导入后直接使用原目录。稍后也可在「设置 → 导入项目」中添加。'
            : '导入后直接使用原目录。',
        )
      }}
    </p>
    <div class="mt-4 flex items-center justify-end gap-3">
      <Button
        v-if="firstUse"
        variant="outline"
        class="h-11 flex-1 rounded-xl"
        :disabled="busy"
        @click="emit('finish')"
        >{{ tr('不导入') }}</Button
      >
      <Button
        :class="firstUse ? 'h-11 flex-1 rounded-xl' : 'min-w-28'"
        :disabled="busy || !checked.length"
        @click="submit"
      >
        {{
          importer.progress ||
          (submitting ? '正在核对…' : tr('导入（{n}）').replace('{n}', String(checked.length)))
        }}
      </Button>
    </div>
    <SessionImportDialog
      v-if="pending"
      :project="pending"
      open
      @close="pending = undefined"
      @confirm="confirmSessions"
    />
  </section>
</template>

<style scoped>
.directory-path {
  display: block;
  direction: rtl;
  overflow: hidden;
  white-space: nowrap;
}
.directory-path bdi {
  display: block;
  width: max-content;
  margin-right: auto;
}
.directory-path.clipped {
  mask-image: linear-gradient(to right, transparent, black min(1.6em, 50%));
}

.name-option {
  position: relative;
  min-height: 26px;
  padding-block: 3px;
  color: var(--text-secondary);
}
.name-trigger:disabled {
  color: color-mix(in srgb, var(--text-muted) 45%, var(--bg-canvas));
}
.name-option:enabled:hover {
  color: var(--text-primary);
}
.name-option[aria-pressed='true'] {
  background: color-mix(in srgb, var(--control-selected) 70%, var(--bg-surface));
  box-shadow: 0 1px 2px rgb(0 0 0 / 9%);
  color: var(--text-primary);
  font-weight: 500;
}
@media (pointer: coarse) {
  .name-option::before {
    content: '';
    position: absolute;
    inset: -5px 0;
  }
}
.project-grid {
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 0.25rem 0.75rem;
}
.project-sources {
  max-width: 7rem;
}
.session-button {
  justify-self: start;
}
@container (width < 42rem) {
  .project-sources {
    grid-column: 2;
    grid-row: 1;
    justify-self: end;
  }
  .path-cell {
    margin-left: 1.75rem;
  }
  .session-button {
    justify-self: end;
  }
}
@container (min-width: 42rem) {
  .project-list {
    display: grid;
    align-content: start;
    grid-template-columns: fit-content(30%) minmax(0, max-content) max-content auto;
    column-gap: 1.25rem;
  }
  .project-list > article,
  .project-grid {
    display: grid;
    grid-template-columns: subgrid;
    grid-column: 1 / -1;
    column-gap: inherit;
    min-width: 0;
  }
  .project-list > article > p,
  .project-list > p {
    grid-column: 1 / -1;
  }
}
</style>

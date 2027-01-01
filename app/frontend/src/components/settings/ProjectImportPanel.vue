<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { Check } from 'lucide-vue-next';
import { ApiError } from '@/api/errors';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import { pushToast } from '@/lib/toast';
import Button from '@/components/ui/Button.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { problem, useDevelopment, type ImportCandidate } from '@/lib/development';
import { useProjectStore } from '@/stores/project';
import ProjectSourceOrder from './ProjectSourceOrder.vue';

const props = defineProps<{ sources: string[]; disabled: boolean; firstUse?: boolean }>();
const candidates = defineModel<ImportCandidate[]>({ required: true });
const emit = defineEmits<{ finish: [] }>();
const projects = useProjectStore();
const { importCandidates } = useDevelopment();
const controller = new AbortController();
onBeforeUnmount(() => controller.abort());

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
const excludedSources = ref(new Map<string, Set<string>>());
const excluded = ref(new Set<string>());
const picked = ref(new Map<string, string>());
const progress = ref('');
const error = ref('');
const list = ref<HTMLElement>();
const busy = computed(() => props.disabled || !!progress.value);
const rows = computed(() =>
  candidates.value.map((item) => {
    const sources = order.value.filter((id) => item.names[id]);
    const active = sources.filter((id) => !excludedSources.value.get(item.import_id)?.has(id));
    const preferred = active.find((id) => item.named_by?.includes(id)) ?? active[0];
    // A name stays available while any selected source still supplies it.
    const choices = [...new Set(props.sources.map((id) => item.names[id]).filter(Boolean))];
    const enabledNames = new Set(active.map((id) => item.names[id]));
    const manual = picked.value.get(item.import_id);
    return {
      id: item.import_id,
      path: item.path,
      title: manual && enabledNames.has(manual) ? manual : (item.names[preferred] ?? ''),
      sources,
      active,
      choices,
      enabledNames,
      checked: !!active.length && !excluded.value.has(item.import_id),
    };
  }),
);
const visible = computed(() =>
  rows.value.filter((r) => filter.value === 'all' || r.sources.includes(filter.value)),
);
const checked = computed(() => rows.value.filter((r) => r.checked));
const key = (s: string) => s.trim().normalize().toLowerCase();
const conflicts = computed(() => {
  const names = new Set([...projects.projects, ...projects.archived].map((p) => key(p.title)));
  const duplicates = new Set<string>();
  for (const row of checked.value) {
    const name = key(row.title);
    if (names.has(name)) duplicates.add(name);
    names.add(name);
  }
  return duplicates;
});
const all = computed(() => checked.value.length === rows.value.length);
watch(
  [order, excluded, excludedSources, picked],
  () => {
    error.value = '';
  },
  { deep: true },
);

function toggleSource(id: string, source: string) {
  const off = new Set(excludedSources.value.get(id));
  if (!off.delete(source)) off.add(source);
  excludedSources.value.set(id, off);
}

function toggle(row: (typeof rows.value)[number]) {
  if (!row.active.length) excludedSources.value.delete(row.id);
  if (row.checked) excluded.value.add(row.id);
  else excluded.value.delete(row.id);
}

function toggleAll() {
  if (all.value) excluded.value = new Set(rows.value.map((row) => row.id));
  else {
    excluded.value.clear();
    for (const row of rows.value) {
      if (!row.active.length) excludedSources.value.delete(row.id);
    }
  }
}

async function locateConflict() {
  filter.value = 'all';
  await nextTick();
  const target = list.value?.querySelector<HTMLElement>('[data-conflict] input');
  target?.focus({ preventScroll: true });
  target?.scrollIntoView?.({ block: 'nearest' });
}

function remove(ids: Set<string>) {
  candidates.value = candidates.value.filter((item) => !ids.has(item.import_id));
}

async function submit() {
  if (busy.value || !checked.value.length || conflicts.value.size) return;
  const plan = checked.value.map(({ id, path, title }) => ({
    import_id: id,
    working_directory: path,
    title,
  }));
  error.value = '';
  const { signal } = controller;
  const limit = 64;
  try {
    for (let offset = 0; offset < plan.length; offset += limit) {
      if (signal.aborted || props.disabled) return;
      progress.value = plan.length > limit ? `正在导入 ${offset} / ${plan.length}` : '正在导入…';
      const imports = plan.slice(offset, offset + limit);
      await projects.command({ kind: 'import_projects', imports });
      if (signal.aborted) return;
      remove(new Set(imports.map((item) => item.import_id)));
    }
    if (props.firstUse) emit('finish');
    else pushToast(`已导入 ${plan.length} 个项目`);
  } catch (cause) {
    if (signal.aborted) return;
    const notice = problem(cause, '尚未确认导入结果，请核对剩余项目。');
    error.value = notice.message;
    const code = cause instanceof ApiError ? cause.code : '';
    if (code === 'PROJECT_TITLE_TAKEN') {
      await projects.refresh('archived').catch(() => {});
    }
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
    progress.value = '';
  }
}
</script>

<template>
  <section
    class="@container mx-auto flex min-h-0 w-full max-w-[56rem] flex-col"
    :class="firstUse ? 'h-full py-4 sm:py-8' : 'h-[calc(100dvh-12rem)] min-h-96'"
    :aria-label="firstUse ? '首次导入项目' : '导入项目'"
  >
    <h1 v-if="firstUse" class="mb-2 text-xl font-semibold tracking-tight">导入项目</h1>
    <p class="mb-4 text-sm text-[var(--text-secondary)]">
      点击 Harness 筛选项目，拖动调整命名优先级。
    </p>
    <ProjectSourceOrder v-model:order="order" v-model:filter="filter" :disabled="busy" />
    <div class="my-2 flex items-center justify-between gap-2">
      <p class="mr-auto text-xs text-[var(--text-secondary)]" aria-live="polite">
        共 {{ rows.length }} 个目录，已选 {{ checked.length }} 个
      </p>
      <slot name="refresh" :busy="busy" />
      <Button variant="ghost" size="sm" :disabled="busy || !rows.length" @click="toggleAll">
        {{ all ? '取消全选' : '全选' }}
      </Button>
    </div>
    <slot />
    <div class="project-grid hidden items-center pb-2 text-xs text-[var(--text-muted)] @2xl:grid">
      <span class="pl-7">Harness（可选）</span>
      <span>项目目录</span>
      <span class="pl-2.5">项目名称（可选）</span>
    </div>
    <div
      ref="list"
      class="min-h-0 flex-1 divide-y divide-[var(--border-default)] overflow-y-auto overscroll-contain border-y border-[var(--border-default)]"
    >
      <article
        v-for="row in visible"
        :key="row.id"
        class="py-2.5"
        :data-conflict="row.checked && conflicts.has(key(row.title)) ? '' : undefined"
      >
        <div class="project-grid grid items-center">
          <div class="flex items-center gap-2">
            <span class="relative grid size-5 shrink-0 place-items-center">
              <input
                type="checkbox"
                :aria-label="'导入 ' + row.path"
                class="peer absolute inset-0 size-full cursor-pointer appearance-none rounded-full border border-[var(--border-strong)] transition-colors checked:border-transparent checked:bg-[var(--control-selected)] hover:border-[var(--text-muted)] checked:hover:bg-[var(--control-selected-hover)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--text-primary)]"
                :checked="row.checked"
                :disabled="busy"
                @change="toggle(row)"
              />
              <Check
                :size="13"
                :stroke-width="2.4"
                aria-hidden="true"
                class="pointer-events-none relative invisible text-[var(--text-primary)] peer-checked:visible"
              />
            </span>
            <div
              class="flex flex-wrap items-center gap-1"
              role="group"
              :aria-label="row.path + ' 的 Harness'"
            >
              <button
                v-for="id in row.sources"
                :key="id"
                type="button"
                :title="harnessLabel(id)"
                :aria-label="harnessLabel(id)"
                class="source-option relative grid size-7 shrink-0 cursor-pointer place-items-center rounded-full transition-colors"
                :disabled="busy"
                :aria-pressed="row.active.includes(id)"
                @click="toggleSource(row.id, id)"
              >
                <HarnessIcon :harness="id" :size="16" />
              </button>
            </div>
          </div>
          <Tooltip
            :text="row.path"
            show-on-click
            class="min-w-0"
            content-class="z-[79] max-w-[min(32rem,calc(100vw-16px))] [overflow-wrap:anywhere]"
          >
            <button
              type="button"
              class="min-w-0 w-full cursor-help py-1 text-left text-sm leading-relaxed"
            >
              <span class="directory-path"
                ><bdi dir="ltr">{{ row.path }}</bdi></span
              >
            </button>
          </Tooltip>
          <div
            role="group"
            :aria-label="row.path + ' 的项目名'"
            class="col-span-2 ml-7 flex w-fit max-w-[calc(100%-1.75rem)] flex-wrap items-center gap-1 @2xl:col-span-1 @2xl:ml-0 @2xl:max-w-full"
          >
            <button
              v-for="name in row.choices"
              :key="name"
              type="button"
              class="name-option min-w-0 cursor-pointer rounded-full px-2.5 text-[13px] leading-5 [overflow-wrap:anywhere] disabled:cursor-default"
              :aria-pressed="row.title === name"
              :disabled="busy || !row.enabledNames.has(name)"
              @click="picked.set(row.id, name)"
            >
              {{ name }}
            </button>
          </div>
        </div>
        <p
          v-if="row.checked && conflicts.has(key(row.title))"
          class="mt-1 pl-7 text-xs text-[var(--status-danger)]"
        >
          项目名重复，请另选名称或取消勾选。
        </p>
      </article>
      <p v-if="!visible.length" class="py-6 text-sm text-[var(--text-muted)]">暂无可导入的项目</p>
    </div>
    <p v-if="error" role="alert" class="mt-3 text-sm text-[var(--status-danger)]">{{ error }}</p>
    <p v-else-if="conflicts.size" role="alert" class="mt-3 text-xs text-[var(--status-danger)]">
      已选项目中有重名。<button
        type="button"
        class="cursor-pointer underline"
        @click="locateConflict"
      >
        查看重名项目
      </button>
    </p>
    <p v-else class="mt-3 text-xs text-[var(--text-secondary)]">
      导入后直接使用原目录。<template v-if="firstUse"
        >稍后也可在「设置 → 导入项目」中添加。</template
      >
    </p>
    <div class="mt-4 flex items-center justify-end gap-3">
      <Button
        v-if="firstUse"
        variant="outline"
        class="h-11 flex-1 rounded-xl"
        :disabled="busy"
        @click="emit('finish')"
        >不导入</Button
      >
      <Button
        :class="firstUse ? 'h-11 flex-1 rounded-xl' : 'min-w-28'"
        :disabled="busy || !checked.length || !!conflicts.size"
        @click="submit"
      >
        {{ progress || '导入（' + checked.length + '）' }}
      </Button>
    </div>
  </section>
</template>

<style scoped>
.directory-path {
  display: block;
  container-type: inline-size;
  direction: rtl;
  overflow: hidden;
  white-space: nowrap;
}
.directory-path bdi {
  display: block;
  width: max-content;
  margin-right: auto;
  /* Keep the path LTR and fade only the clipped leading edge. */
  --fade: clamp(0px, (100% - 100cqi) * 100, 1.6em);
  mask-image: linear-gradient(to left, black calc(100cqi - var(--fade)), transparent 100cqi);
}

.name-option {
  position: relative;
  min-height: 26px;
  padding-block: 3px;
  color: var(--text-secondary);
}
.name-option:disabled:not([aria-pressed='true']) {
  color: color-mix(in srgb, var(--text-muted) 45%, var(--bg-canvas));
}
.name-option:enabled:hover {
  color: var(--text-primary);
}
.source-option[aria-pressed='false'] {
  opacity: 0.38;
  filter: grayscale(1);
}
.source-option:hover {
  opacity: 1;
  filter: none;
}
.source-option[aria-pressed='true'],
.name-option[aria-pressed='true'] {
  background: color-mix(in srgb, var(--control-selected) 70%, var(--bg-surface));
  box-shadow: 0 1px 2px rgb(0 0 0 / 9%);
  color: var(--text-primary);
  font-weight: 500;
}
@media (pointer: coarse) {
  .source-option::before,
  .name-option::before {
    content: '';
    position: absolute;
    inset: -5px 0;
  }
}
.project-grid {
  grid-template-columns: 9.5rem minmax(0, 1fr);
  gap: 0.5rem 1rem;
}
@container (min-width: 42rem) {
  .project-grid {
    grid-template-columns: 10.5rem minmax(0, 1fr) minmax(0, 1.25fr);
  }
}
</style>

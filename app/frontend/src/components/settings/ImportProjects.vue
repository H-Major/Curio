<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { Check, RefreshCw } from 'lucide-vue-next';
import { TabsContent, TabsList, TabsRoot, TabsTrigger } from 'reka-ui';
import { ApiError } from '@/api/errors';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import Button from '@/components/ui/Button.vue';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import Input from '@/components/ui/Input.vue';
import { directoryKey, problem, useDevelopment, type ImportCandidate } from '@/lib/development';
import { harnessLabel } from '@/lib/harnessLabel';
import { recoverRead } from '@/lib/readRecovery';
import { pushToast } from '@/lib/toast';
import { useProjectStore } from '@/stores/project';
import { useSettingsStore } from '@/stores/settings';

const projects = useProjectStore();
const settings = useSettingsStore();
const { request } = useDevelopment();
const lifetime = new AbortController();
onBeforeUnmount(() => lifetime.abort());
const candidates = ref<ImportCandidate[]>([]);
const selected = ref('all');
const loading = ref(false);
const readError = ref('');
const saving = ref('');
const expanded = ref('');
const custom = ref('');
const failure = ref<{ key: string; message: string }>();

const tabs = computed(() => {
  const ids = new Set(settings.registered.keys());
  ids.delete('fake');
  for (const item of candidates.value) {
    for (const id of Object.keys(item.names)) ids.add(id);
  }
  return ['all', ...ids];
});

const rows = computed(() => {
  const bound = new Set(projects.projects.map((p) => directoryKey(p.development?.path ?? '')));
  const available = candidates.value.filter((item) => !bound.has(directoryKey(item.path)));
  return tabs.value.slice(1).flatMap((harness) =>
    selected.value !== 'all' && selected.value !== harness
      ? []
      : available
          .filter((item) => item.names[harness])
          .map((item) => ({
            item,
            key: harness + item.import_id,
            harness,
            title: item.names[harness],
            choices: [...new Set(Object.values(item.names))],
          })),
  );
});
type Row = (typeof rows.value)[number];

function reset() {
  expanded.value = '';
  custom.value = '';
  failure.value = undefined;
}

watch(selected, reset);

async function load() {
  loading.value = true;
  readError.value = '';
  try {
    candidates.value = await recoverRead(
      () => request<ImportCandidate[]>('directories/imports', {}, lifetime.signal),
      () => !lifetime.signal.aborted,
    );
    if (!tabs.value.includes(selected.value)) selected.value = 'all';
  } catch (error) {
    readError.value = problem(error).message;
  } finally {
    loading.value = false;
  }
}
void load();

function choose(row: Row) {
  const collapse = expanded.value === row.key;
  reset();
  if (collapse) return;
  if (row.choices.length > 1) expanded.value = row.key;
  else void save(row, row.title);
}

async function save(row: Row, title: string) {
  if (saving.value || !title.trim()) return;
  saving.value = row.key;
  failure.value = undefined;
  try {
    await projects.command({
      kind: 'create_project',
      title: title.trim(),
      working_directory: row.item.path,
      import_id: row.item.import_id,
    });
    candidates.value = candidates.value.filter((item) => item.import_id !== row.item.import_id);
    if (!tabs.value.includes(selected.value)) selected.value = 'all';
    reset();
    if (!lifetime.signal.aborted) pushToast('已导入「' + title.trim() + '」');
  } catch (error) {
    if (lifetime.signal.aborted) return;
    const notice = problem(error, '尚未确认导入结果，请先核对项目列表。');
    const code = error instanceof ApiError ? error.code : '';
    if (code === 'PROJECT_TITLE_TAKEN') {
      expanded.value = row.key;
      if (!custom.value) custom.value = title;
    }
    if (notice.uncertain || code === 'CATALOG_CONFLICT' || code === 'DIRECTORY_CHANGED') {
      await projects.refresh().catch(() => {});
      await load();
    }
    const message =
      code === 'DIRECTORY_CHANGED' ? '目录已改变，请核对最新路径后再导入。' : notice.message;
    failure.value = { key: row.key, message };
  } finally {
    saving.value = '';
  }
}
</script>

<template>
  <TabsRoot v-model="selected">
    <div class="flex items-center gap-2">
      <TabsList class="flex min-w-0 flex-1 gap-1 overflow-x-auto py-1" aria-label="按 Harness 筛选">
        <TabsTrigger
          v-for="id in tabs"
          :key="id"
          :value="id"
          @click="selected = id"
          class="flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-[var(--radius-md)] px-3 text-[13px] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] data-[state=active]:bg-[var(--control-selected)] data-[state=active]:font-medium data-[state=active]:text-[var(--text-primary)]"
        >
          <HarnessIcon v-if="id !== 'all'" :harness="id" :size="15" />
          {{ id === 'all' ? '全部 Harness' : harnessLabel(id) }}
        </TabsTrigger>
      </TabsList>
      <Button
        variant="ghost"
        size="icon"
        title="刷新项目"
        aria-label="刷新项目"
        :disabled="loading || !!saving"
        @click="load"
      >
        <RefreshCw :size="15" :class="{ 'animate-spin': loading }" />
      </Button>
    </div>
    <p class="mt-3 text-xs leading-relaxed text-[var(--text-secondary)]">
      导入后直接使用原目录，文件改动会保存在该目录中。
    </p>
    <p v-if="readError" role="alert" class="mt-3 text-xs text-[var(--status-danger)]">
      {{ readError }}
    </p>
    <TabsContent
      :key="selected"
      :value="selected"
      class="mt-1 divide-y divide-[var(--border-default)]"
    >
      <ContentSkeleton v-if="loading && !candidates.length" class="py-4" />
      <p v-else-if="!rows.length && !readError" class="py-4 text-sm text-[var(--text-muted)]">
        暂无可导入的项目
      </p>
      <article v-for="row in rows" :key="row.key" class="py-4">
        <div class="flex items-center gap-4">
          <span v-if="selected === 'all'" :title="harnessLabel(row.harness)" class="flex shrink-0">
            <HarnessIcon :harness="row.harness" />
            <span class="sr-only">{{ harnessLabel(row.harness) }}</span>
          </span>
          <div class="min-w-0 flex-1 space-y-1 [overflow-wrap:anywhere]">
            <h3 class="text-sm font-medium">{{ row.title }}</h3>
            <p class="text-xs leading-relaxed text-[var(--text-secondary)]">{{ row.item.path }}</p>
          </div>
          <Button
            variant="outline"
            size="sm"
            :disabled="!!saving || loading"
            :aria-expanded="
              row.choices.length > 1 || expanded === row.key ? expanded === row.key : undefined
            "
            @click="choose(row)"
          >
            {{ saving === row.key ? '导入中…' : expanded === row.key ? '取消' : '导入' }}
          </Button>
        </div>
        <form
          v-if="expanded === row.key"
          class="mt-3 space-y-2 rounded-[var(--radius-md)] bg-[var(--bg-subtle)] p-3"
          @submit.prevent="save(row, custom)"
          @keydown.esc.stop="reset"
        >
          <p class="text-xs text-[var(--text-secondary)]">
            {{ row.choices.length > 1 ? '选择项目名' : '更换项目名' }}
          </p>
          <template v-if="row.choices.length > 1">
            <Button
              v-for="name in row.choices"
              :key="name"
              variant="outline"
              class="h-auto min-h-9 w-full whitespace-normal bg-[var(--bg-canvas)] [overflow-wrap:anywhere]"
              :disabled="!!saving || loading"
              @click="save(row, name)"
              >{{ name }}</Button
            >
          </template>
          <div class="flex gap-2">
            <Input
              v-model="custom"
              class="min-w-0 flex-1"
              aria-label="自定义项目名"
              placeholder="自定义项目名"
              :disabled="!!saving"
            />
            <Button
              type="submit"
              class="w-9 shrink-0 px-0"
              :disabled="!custom.trim() || !!saving || loading"
              aria-label="使用自定义项目名导入"
            >
              <Check :size="16" />
            </Button>
          </div>
        </form>
        <p
          v-if="failure?.key === row.key"
          role="alert"
          class="mt-2 text-xs text-[var(--status-danger)]"
        >
          {{ failure.message }}
        </p>
      </article>
    </TabsContent>
  </TabsRoot>
</template>

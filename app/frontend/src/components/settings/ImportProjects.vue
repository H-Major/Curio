<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import { RefreshCw } from 'lucide-vue-next';
import ProjectImportPanel from './ProjectImportPanel.vue';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import Button from '@/components/ui/Button.vue';
import { directoryKey, problem, useDevelopment, type ImportCandidate } from '@/lib/development';
import { recoverRead } from '@/lib/readRecovery';
import { useProjectStore } from '@/stores/project';
import { useSettingsStore } from '@/stores/settings';

const projects = useProjectStore();
const settings = useSettingsStore();
const { importCandidates } = useDevelopment();
const lifetime = new AbortController();
onBeforeUnmount(() => lifetime.abort());
const candidates = ref<ImportCandidate[]>([]);
const loading = ref(false);
const readError = ref('');
const sources = computed(() => {
  const ids = new Set(settings.registered.keys());
  ids.delete('fake');
  for (const item of candidates.value) {
    for (const id of Object.keys(item.names)) ids.add(id);
  }
  return [...ids];
});
const available = computed({
  get() {
    const bound = new Set(projects.projects.map((p) => directoryKey(p.development?.path ?? '')));
    return candidates.value.filter((item) => !bound.has(directoryKey(item.path)));
  },
  set(items: ImportCandidate[]) {
    candidates.value = items;
  },
});

async function load() {
  loading.value = true;
  readError.value = '';
  try {
    candidates.value = await recoverRead(
      () => importCandidates(lifetime.signal),
      () => !lifetime.signal.aborted,
    );
  } catch (error) {
    readError.value = problem(error).message;
  } finally {
    loading.value = false;
  }
}
void load();
</script>

<template>
  <ContentSkeleton v-if="loading && !candidates.length" class="py-4" />
  <ProjectImportPanel v-else v-model="available" :sources="sources" :disabled="loading">
    <template #refresh="{ busy }">
      <Button
        variant="ghost"
        size="icon"
        title="刷新项目"
        aria-label="刷新项目"
        :disabled="busy"
        @click="load"
      >
        <RefreshCw :size="15" :class="{ 'animate-spin': loading }" />
      </Button>
    </template>
    <p v-if="readError" role="alert" class="mb-3 text-xs text-[var(--status-danger)]">
      {{ readError }}
    </p>
  </ProjectImportPanel>
</template>

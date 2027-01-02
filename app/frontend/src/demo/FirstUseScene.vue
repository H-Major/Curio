<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ArrowRight, Download } from 'lucide-vue-next';
import FirstUseHarnesses, { type HarnessStatus } from '@/components/views/FirstUseHarnesses.vue';
import ProgramProgress from '@/components/modals/ProgramProgress.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import ProjectImportPanel from '@/components/settings/ProjectImportPanel.vue';
import AppShell from '@/components/layout/AppShell.vue';
import Sidebar from '@/components/layout/Sidebar.vue';
import Button from '@/components/ui/Button.vue';
import { demoHarness, harnesses } from '@/components/intro/harnesses';
import { useProjectImportStore } from '@/stores/projectImport';
import { useDisplayText } from '@/lib/displayText';
import { importProjects, installJob, sources, type FirstUseFrame } from './firstUse';

const props = defineProps<{ frame: FirstUseFrame }>();
const tr = useDisplayText();
const model = demoHarness('codex').models[0];
const scanning = computed(() => props.frame.page === 'scan');
const connections: Record<string, string> = {
  codex: 'ChatGPT Plus',
  opencode: 'DeepSeek API Key',
  antigravity: 'Google AI Pro',
  dsh: tr('DeepSeek 订阅'),
};
const installed = computed(() => props.frame.download === 'installed');
const available = computed(
  () => new Set(Object.keys(connections).filter((id) => id !== 'opencode' || installed.value)),
);
function status(id: string): HarnessStatus {
  if (scanning.value) return { text: tr('检测中'), tone: 'pending' };
  if (!available.value.has(id)) return { text: tr('未安装'), tone: 'uninstalled' };
  return { text: connections[id] };
}
const rows = computed(() =>
  harnesses.map((h) => ({
    h: { ...h, harness_id: h.icon_key },
    status: status(h.icon_key),
  })),
);

const projects = ref(importProjects(tr).map((item) => item.candidate));
const importer = useProjectImportStore();
// The tour only operates the in-memory selection controls. Neither install nor submit is invoked.
watch(
  () => props.frame.page,
  (page) => {
    importer.progress = page === 'importing' ? tr('正在导入…') : '';
  },
);
</script>

<template>
  <div v-if="frame.page === 'sidebar'" class="result h-full">
    <AppShell>
      <template #sidebar><Sidebar :active-branch-id="null" /></template>
    </AppShell>
  </div>
  <div
    v-else-if="frame.page === 'projects' || frame.page === 'importing'"
    class="projects h-full px-4 sm:px-8"
  >
    <ProjectImportPanel v-model="projects" first-use :sources="sources" :disabled="false" />
  </div>
  <main
    v-else
    :class="{ scanning, focused: frame.focus }"
    class="welcome mx-auto flex h-full max-w-[42rem] flex-col justify-center px-4"
  >
    <header class="mb-4 flex items-center justify-center gap-3">
      <img src="/favicon.svg" alt="" class="size-9" />
      <h1 class="text-xl font-medium tracking-tight">{{ tr('欢迎使用 Curio') }}</h1>
    </header>
    <section
      class="rounded-3xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-4 shadow-sm sm:p-6"
    >
      <FirstUseHarnesses
        :rows="rows"
        :loading="scanning"
        has-detected-harness
        :harness-id="scanning ? '' : 'codex'"
        :available="available"
        :installable="() => true"
      >
        <template #install>
          <div class="mt-1.5 text-xs text-[var(--text-secondary)]">
            <ProgramProgress
              v-if="frame.download && frame.download !== 'installed'"
              :job="installJob(frame.download)"
              compact
              installing
              disabled
            />
            <template v-else>
              <p class="mb-1.5 text-[var(--text-muted)]">{{ tr('未安装') }}</p>
              <Button size="sm" variant="outline" data-first-install>
                <Download :size="14" />{{ tr('一键安装') }}
              </Button>
            </template>
          </div>
        </template>
      </FirstUseHarnesses>
      <div class="choice">
        <div class="min-h-0 overflow-hidden">
          <div
            class="mt-3 grid grid-cols-[minmax(0,1fr)_minmax(0,0.8fr)] gap-3 border-t border-[var(--border-default)] pt-3"
          >
            <ModelEffortPicker
              harness-id="codex"
              :model="model.id"
              :effort="model.default_effort"
              embedded
              form-fields
            />
          </div>
          <Button class="mt-4 h-11 w-full rounded-xl" data-first-projects>
            {{ tr('导入项目') }}<ArrowRight :size="16" />
          </Button>
        </div>
      </div>
    </section>
  </main>
</template>

<style scoped>
.welcome {
  --accent-primary: var(--text-primary);
  --accent-primary-soft: var(--bg-subtle);
}
.welcome :deep(progress) {
  appearance: none;
  overflow: hidden;
  border-radius: 999px;
}
.welcome :deep(progress::-webkit-progress-bar) {
  background: var(--border-default);
}
.welcome :deep(progress::-webkit-progress-value) {
  border-radius: inherit;
  background: var(--text-primary);
  transition: width 130ms linear;
}
.welcome :deep(.scan-fill) {
  animation-duration: 1.35s;
}
.welcome :deep(li:nth-child(even) .scan-fill) {
  animation-delay: 150ms;
}
.choice {
  display: grid;
  grid-template-rows: 1fr;
}
.scanning .choice {
  grid-template-rows: 0fr;
}
.welcome :deep(li:nth-child(2)) {
  min-height: 112px;
}
.scanning :deep(li:nth-child(2)) {
  min-height: 76px;
}
.focused :deep(li:not(:nth-child(2))),
.focused .choice,
.focused header,
.focused :deep(h2) {
  opacity: 0.42;
}
.focused :deep(li:nth-child(2)) {
  border-color: #ffffff52;
  box-shadow: 0 12px 32px #0004;
  transform: scale(1.04);
  z-index: 1;
}
@media (min-width: 640px) and (pointer: coarse) {
  .projects :deep(section) {
    padding-block: 18px;
  }
}
@media (prefers-reduced-motion: no-preference) {
  .choice,
  .welcome header,
  .welcome :deep(h2),
  .welcome :deep(li) {
    transition:
      opacity 360ms,
      min-height 420ms var(--ease-standard),
      grid-template-rows 420ms var(--ease-standard),
      transform 420ms var(--ease-standard),
      border-color 320ms,
      box-shadow 360ms;
  }
  .projects,
  .result :deep(.project-block),
  .result :deep([data-branch-id]) {
    animation: reveal 400ms var(--ease-standard) backwards;
  }
  .result :deep([data-branch-id]) {
    animation-delay: 360ms;
  }
  .result :deep(.project-block:not(:first-child)) {
    animation-delay: 510ms;
  }
}
@keyframes reveal {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
}
</style>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ArrowRight, Download } from 'lucide-vue-next';
import FirstUseHarnesses, { type HarnessStatus } from '@/components/views/FirstUseHarnesses.vue';
import ProgramProgress from '@/components/modals/ProgramProgress.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import ProjectImportPanel from '@/components/settings/ProjectImportPanel.vue';
import AppShell from '@/components/layout/AppShell.vue';
import HomeWorkspaceView from '@/components/views/HomeWorkspaceView.vue';
import BranchPane from '@/components/workspace/BranchPane.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import WorkspaceSplit from '@/components/workspace/WorkspaceSplit.vue';
import { useBranchStore, useProjectStore, useTreeStore } from '@/stores';
import { CHATS } from '@/engine/catalog';
import Sidebar from '@/components/layout/Sidebar.vue';
import Button from '@/components/ui/Button.vue';
import { demoHarness, harnesses } from '@/components/intro/harnesses';
import { useProjectImportStore } from '@/stores/projectImport';
import { useDisplayText } from '@/lib/displayText';
import {
  compactConversationWidth,
  importProjects,
  installJob,
  sources,
  type FirstUseFrame,
} from './firstUse';
import { importedConversation } from './fixtures';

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
const projectStore = useProjectStore();
const branches = useBranchStore();
const trees = useTreeStore();
branches.homeDrafts[CHATS] = {
  text: '',
  choice: { harnessId: 'codex', model: model.id, effort: model.default_effort },
};

function openImportedChat(id: string) {
  const branch = importedConversation(tr);
  if (id !== branch.id) return;
  projectStore.currentId = trees.summaries[branch.tree_id].project_id;
  branches.branchesById[id] = branch;
  branches.currentBranchId = id;
}

// The tour only operates the in-memory selection controls. Neither install nor submit is invoked.
watch(
  () => props.frame.page,
  (page) => {
    importer.progress = page === 'importing' ? tr('正在导入…') : '';
    if (page === 'sidebar') {
      projectStore.currentId = CHATS;
      branches.currentBranchId = null;
    }
  },
  { immediate: true },
);
</script>

<template>
  <Transition name="step">
    <div v-if="frame.page === 'sidebar'" class="result absolute inset-0">
      <AppShell>
        <template #sidebar>
          <Sidebar :active-branch-id="branches.currentBranchId" @select-branch="openImportedChat" />
        </template>
        <template #main>
          <WorkspaceSplit
            v-if="branches.currentBranch"
            class="imported-chat flex-1"
            :style="{ maxWidth: frame.wide ? undefined : compactConversationWidth + 'px' }"
          >
            <template #header>
              <WorkspaceHeader
                :title="branches.currentBranch.title"
                :is-mobile="false"
                :is-sidebar-collapsed="false"
              />
            </template>
            <BranchPane :branch-id="branches.currentBranch.id" role="single" />
          </WorkspaceSplit>
          <HomeWorkspaceView v-else />
        </template>
      </AppShell>
    </div>
    <main
      v-else-if="frame.page === 'projects' || frame.page === 'importing'"
      class="welcome first-use-projects absolute inset-0 flex overflow-hidden px-4"
      :class="{ closing: frame.closingDialog }"
    >
      <ProjectImportPanel v-model="projects" first-use :sources="sources" :disabled="false" />
    </main>
    <main v-else class="welcome absolute inset-0 flex px-4 py-8" :class="{ scanning }">
      <div class="m-auto w-full max-w-[40rem]">
        <header class="mb-6 text-center">
          <img src="/favicon.svg" alt="" class="mx-auto mb-4 size-11" />
          <h1 class="text-2xl font-medium tracking-tight">{{ tr('欢迎使用 Curio') }}</h1>
        </header>
        <section
          class="rounded-3xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-7 shadow-sm"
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
              <div class="install mt-1.5 text-xs text-[var(--text-secondary)]">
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
                class="mt-3 grid grid-cols-[minmax(0,1fr)_minmax(0,0.8fr)] gap-3 border-t border-[var(--border-default)] pt-5"
              >
                <ModelEffortPicker
                  harness-id="codex"
                  :model="model.id"
                  :effort="model.default_effort"
                  embedded
                  form-fields
                />
              </div>
              <p class="mt-3 text-xs text-[var(--text-secondary)]">
                {{ tr('使用连接') }} · {{ connections.codex }}
              </p>
              <Button class="mt-6 h-11 w-full rounded-xl" data-first-projects>
                {{ tr('导入项目') }}<ArrowRight :size="16" />
              </Button>
            </div>
          </div>
        </section>
      </div>
    </main>
  </Transition>
</template>

<style scoped>
.result {
  --text-sm: 15px;
}
.result :deep(.sidebar-action) {
  display: none;
}
.imported-chat {
  --reading-font-size: 18px;
  --reading-line-height: 1.5;
}
.imported-chat :deep([data-answer-card]) {
  margin-top: 20px;
}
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
.welcome :deep(progress:indeterminate::-webkit-progress-bar) {
  background: var(--text-primary);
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
/* Only the install controls need the extra row height. Return to the shared card size. */
.scanning :deep(li) {
  min-height: 78px;
}
.welcome :deep(.harness-card-uninstalled) {
  min-height: 112px;
}
@media (prefers-reduced-motion: no-preference) {
  .imported-chat {
    animation: reveal-chat 300ms ease-out;
  }
  @keyframes reveal-chat {
    from {
      opacity: 0;
    }
  }
  .install {
    overflow: hidden;
    animation: expand 420ms var(--ease-standard);
  }
  @keyframes expand {
    from {
      max-height: 25px;
    }
    to {
      max-height: 72px;
    }
  }
  .choice,
  .welcome :deep(li) {
    transition:
      min-height 460ms var(--ease-standard),
      grid-template-rows 460ms var(--ease-standard),
      border-color 320ms,
      background-color 320ms;
  }
  .step-enter-active,
  .step-leave-active {
    transition:
      opacity 380ms ease,
      transform 460ms var(--ease-standard);
  }
  .step-enter-from {
    opacity: 0;
    transform: translateX(40px);
  }
  .step-leave-to {
    opacity: 0;
    transform: translateX(-40px);
  }
}
</style>

<style>
/* The real session dialog teleports to the isolated document body. */
@media (prefers-reduced-motion: no-preference) {
  body:has(.first-use-projects) [role='dialog'] {
    animation: first-use-open 260ms ease-out;
    transition: opacity 200ms ease;
  }
  body:has(.first-use-projects.closing) [role='dialog'] {
    opacity: 0;
  }
}
@keyframes first-use-open {
  from {
    opacity: 0;
  }
}
/* A touch screen can host this desktop recording. Keep its controls at mouse size. */
@media (pointer: coarse) {
  .first-use-projects .session-button {
    height: 2rem;
  }
  body:has(.first-use-projects) .filters button,
  body:has(.first-use-projects) .recent-picker button {
    min-width: 0;
    min-height: 0;
  }
  body:has(.first-use-projects) .recent-picker + button {
    height: 1.75rem;
  }
}
</style>

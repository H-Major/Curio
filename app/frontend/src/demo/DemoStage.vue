<script setup lang="ts">
import { computed, watch, nextTick } from 'vue';
import ModelScene from './ModelScene.vue';
import AppShell from '@/components/layout/AppShell.vue';
import Sidebar from '@/components/layout/Sidebar.vue';
import WorkspaceSplit from '@/components/workspace/WorkspaceSplit.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import BranchPane from '@/components/workspace/BranchPane.vue';
import RightSidebar from '@/components/workspace/RightSidebar.vue';
import MaterialsPanel from '@/components/attachments/MaterialsPanel.vue';
import MachineStrip from '@/remote/MachineStrip.vue';
import MachineChoices from '@/remote/MachineChoices.vue';
import { provideSidebarLayout, useWorkspaceViewport } from '@/composables/useSidebarLayout';
import { provideRightSidebar } from '@/composables/useRightSidebar';
import { tabView } from '@/composables/useSidebarTabs';
import { useAuthStore } from '@/stores/auth';
import { useBranchStore, useProjectStore, useSettingsStore } from '@/stores';
import { useDisplayText } from '@/lib/displayText';
import { createEmptyQuestionDraftSlot } from '@/lib/attachmentHelpers';
import { fileSlideMs } from '@/components/intro/previewTour';
import { apiProject, uiProject } from '@/components/intro/conversation';
import { catalog, conversation, reference } from './fixtures';
import { provideDemoDirectory } from './directory';
import type { DemoState } from './frame';

const props = defineProps<{ snapshot: DemoState }>();
const tr = useDisplayText();
const mobile = computed(() => !!props.snapshot.mobile);
const bar = computed(() => !mobile.value && !props.snapshot.localOnly);
const scene = computed(() => props.snapshot.scene);
const tools = computed(() => props.snapshot.tools);
const auth = useAuthStore();
auth.view = {
  state: 'authenticated',
  entry: 'local',
  user_access_enabled: false,
  csrf_token: '',
  user: { id: 'preview', role: 'admin', email: '' },
  permissions: ['workspace'],
  session: {
    id: 'preview',
    remember: false,
    access_expires_at: '',
    idle_expires_at: '',
    absolute_expires_at: '',
    reauth_until: '',
  },
};
auth.masked = false;
const settings = useSettingsStore();
settings.accountCapabilities = { harnesses: catalog(!!props.snapshot.model) };
settings.isInitialized = true;
const projects = useProjectStore();
const branches = useBranchStore();
const { linux, all, current } = provideDemoDirectory(() => props.snapshot);
const layout = provideSidebarLayout({ ...useWorkspaceViewport(), isMobile: mobile });
const right = provideRightSidebar(mobile);
const id = computed(() => (linux.value ? 'source' : 'client'));
const machines = computed(() => [
  { id: 'linux', name: 'Linux', status: tr('已连接'), light: '已连接' as const },
]);

watch(
  () => props.snapshot,
  (snapshot) => {
    if (snapshot.model) return;
    const branch = conversation(snapshot.scene, linux.value, !!snapshot.paging, tr);
    projects.currentId = linux.value ? apiProject.name : uiProject.name;
    branches.currentBranchId = branch.id;
    branches.branchesById[branch.id] = branch;
    const draft = createEmptyQuestionDraftSlot(branch.id);
    draft.question = snapshot.scene.draft;
    if (snapshot.tools?.referenced) draft.focusAttachmentIds = ['0'];
    branches.questionDraftsByBranch[branch.id] = draft;
    branches.referenceDrafts[branch.id] = snapshot.scene.reference ? [reference(tr)] : [];
  },
  { immediate: true },
);

watch(
  [() => scene.value.files, () => tools.value?.tab, id],
  ([files, tab]) => {
    if (!files && !tab) return right.change(false);
    layout.resizeRight(tab === 'materials' ? 390 : 650);
    if (tab) {
      for (const kind of ['files', 'terminal', 'git', 'materials'] as const) right.tabs.open(kind);
    }
    right.show(tab ?? 'files');
    if (right.active.value === 'files') {
      const view = tabView(right.tabs.current.value);
      view.folders = ['src', 'tests'];
      view.path = tab && !tools.value?.opened ? 'src/api.ts' : 'src/search.ts';
    }
  },
  { immediate: true },
);
watch(
  () => scene.value.testFile,
  (test) => {
    if (test) right.openFile('tests/search.test.ts');
  },
);
watch(
  () => tools.value?.opened,
  (opened) => {
    if (tools.value) right.openFile(opened ? 'src/search.ts' : 'src/api.ts');
  },
);
watch(
  () => tools.value?.diff,
  async (diff) => {
    await nextTick();
    if (diff) document.querySelector<HTMLButtonElement>('button[title="src/search.ts"]')?.click();
  },
);
</script>

<template>
  <ModelScene v-if="snapshot.model" v-bind="snapshot.model" :mobile="mobile" />
  <div v-else class="machine-shell" :class="{ multi: bar, 'pb-5': mobile }">
    <div v-if="!mobile" class="demo-lights" aria-hidden="true" />
    <MachineStrip
      v-if="bar"
      :local-name="uiProject.host"
      :tabs="machines"
      :all="all"
      :current="current"
    />
    <div class="frame relative">
      <AppShell :mobile-drawer-open="mobile && scene.drawer && !scene.closingDrawer">
        <template #sidebar><Sidebar :active-branch-id="id" /></template>
        <template #main>
          <WorkspaceSplit class="flex-1">
            <template #header>
              <WorkspaceHeader
                :title="branches.branchesById[id]?.title"
                :is-mobile="mobile"
                :is-sidebar-collapsed="mobile"
              />
            </template>
            <BranchPane :key="id" :branch-id="id" role="single" />
            <template #sidebar>
              <RightSidebar :mobile="mobile">
                <MaterialsPanel
                  :is-mobile="mobile"
                  :is-dual-active="false"
                  active-pane="current"
                  :current-branch-id="id"
                  :parent-branch-id="null"
                />
              </RightSidebar>
            </template>
          </WorkspaceSplit>
        </template>
      </AppShell>
    </div>
    <div
      v-if="scene.menu"
      class="device-menu fixed top-[calc(var(--workspace-top-inset)+var(--workspace-header-height))] z-50 rounded-xl border border-[var(--border-default)] bg-[var(--bg-canvas)] p-2 text-sm shadow-lg"
      :class="mobile ? 'inset-x-3' : 'left-4 w-72'"
    >
      <MachineChoices :tabs="machines" :all="all" :current="current" />
    </div>
  </div>
</template>

<style scoped>
/* 放慢演示中的开合，沿用工作区的滑动和对话区让位。 */
.machine-shell :deep(.right-sidebar-inline) {
  --duration: v-bind("fileSlideMs + 'ms'");
}

:root:not([data-curio-chrome='macos']) .demo-lights {
  display: none;
}
.demo-lights {
  position: fixed;
  z-index: 170;
  top: calc(var(--window-top) / 2 - 6px);
  left: var(--sidebar-content-inset);
  pointer-events: none;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #ff5f57;
  box-shadow:
    20px 0 #febc2e,
    40px 0 #28c840;
}
</style>

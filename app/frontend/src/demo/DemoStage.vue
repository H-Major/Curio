<script setup lang="ts">
import { computed, watch, nextTick } from 'vue';
import FirstUseScene from './FirstUseScene.vue';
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
import { compactWidth } from '@/lib/workspaceLayout';
import { createEmptyQuestionDraftSlot } from '@/lib/attachmentHelpers';
import { fileSlideMs } from '@/components/intro/previewTour';
import { stories } from '@/components/intro/conversation';
import { agentConversation, catalog, conversation, reference } from './fixtures';
import { provideDemoDirectory } from './directory';
import type { DemoState } from './frame';

const props = defineProps<{ snapshot: DemoState }>();
const tr = useDisplayText();
const story = stories[props.snapshot.story ?? 'preview'];
const agents = props.snapshot.story === 'agents';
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
const { linux, all, current } = provideDemoDirectory(() => props.snapshot, story);
const { viewportWidth } = useWorkspaceViewport();
// Keep the sidebar mounted for drag and selection even in the smaller demo window.
const layout = provideSidebarLayout({
  viewportWidth: agents
    ? computed(() => Math.max(compactWidth, viewportWidth.value))
    : viewportWidth,
  isMobile: mobile,
}, true);
if (props.snapshot.firstUse) layout.resize(240);
const right = provideRightSidebar(mobile);
const id = computed(() => (agents ? scene.value.agent : linux.value ? 'source' : 'client'));
const machines = computed(() => [
  { id: 'linux', name: story.remote.host, status: tr('已连接'), light: '已连接' as const },
]);

watch(
  () => props.snapshot,
  (snapshot) => {
    if (snapshot.model || snapshot.firstUse) return;
    const branch = agents
      ? agentConversation(snapshot.scene, tr)
      : conversation(snapshot.scene, linux.value, story, tr);
    projects.currentId = linux.value ? story.remote.name : story.local.name;
    branches.currentBranchId = branch.id;
    branches.branchesById[branch.id] = branch;
    const draft = createEmptyQuestionDraftSlot(branch.id);
    draft.question = snapshot.scene.draft;
    if (snapshot.tools?.referenced) draft.focusAttachmentIds = ['0'];
    branches.questionDraftsByBranch[branch.id] = draft;
    branches.referenceDrafts[branch.id] = snapshot.scene.reference ? [reference(story, tr)] : [];
  },
  { immediate: true },
);

watch(
  [() => scene.value.files, () => tools.value?.tab, () => tools.value?.narrow, id],
  ([files, tab, narrow]) => {
    if (!files && !tab) return right.change(false);
    layout.resizeRight(narrow ? 418 : tab === 'materials' ? 390 : 650);
    if (tab) {
      for (const kind of ['files', 'terminal', 'git', 'materials'] as const) right.tabs.open(kind);
    }
    right.show(tab ?? 'files');
    if (right.active.value === 'files') {
      const view = tabView(right.tabs.current.value);
      view.folders = ['src', 'tests'];
      if (tab) view.tree = !tools.value?.opened;
      if (!tab) view.path = 'src/search.ts';
      else if (tools.value?.opened) view.path = 'src/oxygen.ts';
      else view.path = narrow ? undefined : 'src/dive.ts';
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
    if (opened) right.openFile('src/oxygen.ts');
  },
);
watch(
  () => tools.value?.diff,
  async (diff) => {
    await nextTick();
    if (diff) document.querySelector<HTMLButtonElement>('button[title="src/oxygen.ts"]')?.click();
  },
);
</script>

<template>
  <ModelScene v-if="snapshot.model" v-bind="snapshot.model" :mobile="mobile" />
  <div v-else class="machine-shell" :class="{ multi: bar, agents, 'tools-closeup': tools?.narrow, 'pb-5': mobile }">
    <div v-if="!mobile" class="demo-lights" aria-hidden="true" />
    <MachineStrip
      v-if="bar"
      :local-name="story.local.host"
      :tabs="machines"
      :all="all"
      :current="current"
    />
    <div class="frame relative">
      <FirstUseScene v-if="snapshot.firstUse" :frame="snapshot.firstUse" />
      <AppShell v-else :mobile-drawer-open="mobile && scene.drawer && !scene.closingDrawer">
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
.tools-closeup :deep(.right-sidebar-inline) {
  --text-xs: 15px;
  --text-sm: 16px;
}
.tools-closeup :deep([role='tab']) {
  padding-inline: 5px;
}
.tools-closeup :deep([role='tabpanel'] textarea) {
  padding-inline: 8px;
}
@media (prefers-reduced-motion: no-preference) {
  .tools-closeup :deep([role='tabpanel'] div:has(> textarea)) {
    animation: open-source 350ms var(--ease-standard);
  }
  @keyframes open-source {
    from {
      opacity: 0;
      transform: translateX(32px);
    }
  }
}
.agents {
  --reading-font-size: 18px;
  --reading-line-height: 1.5;
  --composer-font-size: var(--reading-font-size);
  --text-sm: 16px;
  --text-xs: 14px;
}
/* Keep desktop hover actions out of the way on touch screens too. */
.agents :deep(.sidebar-row > .sidebar-action) {
  display: none;
}
/* Let the question and reply use the available line before wrapping. */
.agents :deep(article > :has([data-session-note])) {
  max-width: 100%;
}
.agents :deep(.session-note > span) {
  word-break: normal;
}
.agents :deep([data-answer-card]) {
  margin-top: 12px;
}

/* Keep the exchange and the rewrite in view together in shorter desktop frames. */
@media (height < 600px) {
  .agents :deep(article:not(:last-of-type) > [data-testid='answer-actions']) {
    display: none;
  }
}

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

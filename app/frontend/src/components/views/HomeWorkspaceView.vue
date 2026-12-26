<script setup lang="ts">
import RightSidebar from '@/components/workspace/RightSidebar.vue';
import WorkspaceSplit from '@/components/workspace/WorkspaceSplit.vue';
import { inject, ref } from 'vue';
import Composer from '@/components/workspace/Composer.vue';
import FirstQuestionLayout from '@/components/workspace/FirstQuestionLayout.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import { useNavigation } from '@/composables/workspaceNavigation';
import { useBranchStore, useProjectStore, useSettingsStore } from '@/stores';

const projects = useProjectStore();
const branches = useBranchStore();
const settings = useSettingsStore();
const navigation = useNavigation();
const composer = ref<InstanceType<typeof Composer>>();
const actions = inject<{
  isMobile: { value: boolean };
  isSidebarCollapsed: { value: boolean };
  openSidebar: () => void;
}>('workspaceActions');
</script>

<template>
  <div class="flex h-full min-h-0 flex-col" data-testid="home-workspace">
    <WorkspaceSplit class="min-h-0 flex-1">
      <template #header>
        <WorkspaceHeader
          :title="projects.current?.title ?? '新聊天'"
          :is-mobile="actions?.isMobile.value ?? false"
          :is-sidebar-collapsed="actions?.isSidebarCollapsed.value ?? false"
          :view-mode="settings.localPrefs.workspaceViewMode"
          @open-sidebar="actions?.openSidebar()"
          @update:view-mode="settings.setWorkspaceViewMode"
        />
      </template>
      <FirstQuestionLayout
        data-attachment-pane
        class="min-w-0"
        :inert="navigation?.blocked.value"
        @finish-editing="composer?.finishEditing()"
      >
        <Composer
          v-if="projects.currentId"
          :key="projects.currentId"
          ref="composer"
          :home-project-id="projects.currentId"
        />
      </FirstQuestionLayout>
      <template #sidebar>
        <RightSidebar
          v-if="!branches.activeSession"
          :inert="navigation?.blocked.value"
          :mobile="actions?.isMobile.value"
        />
      </template>
    </WorkspaceSplit>
  </div>
</template>

<script setup lang="ts">
import { inject, ref } from 'vue';
import SidebarTrigger from '@/components/layout/SidebarTrigger.vue';
import Composer from '@/components/workspace/Composer.vue';
import FirstQuestionLayout from '@/components/workspace/FirstQuestionLayout.vue';
import SidebarModeToggle from '@/components/workspace/SidebarModeToggle.vue';
import MobileNewChatButton from '@/components/workspace/MobileNewChatButton.vue';
import { useNavigation } from '@/composables/workspaceNavigation';
import { useProjectStore } from '@/stores';

const projects = useProjectStore();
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
    <header
      class="workspace-header flex h-[var(--workspace-header-height)] shrink-0 items-center px-3 sm:px-4"
    >
      <SidebarTrigger
        v-if="actions?.isMobile.value || actions?.isSidebarCollapsed.value"
        :mobile="actions.isMobile.value"
        @click="actions.openSidebar()"
      />
      <span
        class="ml-2 truncate text-sm font-medium text-[var(--text-secondary)]"
        :title="projects.current?.title"
        >{{ projects.current?.title ?? '新聊天' }}</span
      >
      <SidebarModeToggle class="ml-auto" />
      <MobileNewChatButton />
    </header>
    <FirstQuestionLayout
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
  </div>
</template>

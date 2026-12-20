<script setup lang="ts">
import { inject, ref } from 'vue';
import SidebarTrigger from '@/components/layout/SidebarTrigger.vue';
import Composer from '@/components/workspace/Composer.vue';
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
    <header class="flex h-12 shrink-0 items-center px-3 sm:px-4">
      <SidebarTrigger
        v-if="actions?.isMobile.value || actions?.isSidebarCollapsed.value"
        :mobile="actions.isMobile.value"
        @click="actions.openSidebar()"
      />
    </header>
    <div
      :inert="navigation?.blocked.value"
      class="flex min-h-0 flex-1 flex-col overflow-y-auto pb-[12dvh]"
      @pointerdown.self="composer?.finishEditing()"
    >
      <h1
        class="pointer-events-none mt-auto mb-7 text-center text-2xl font-semibold tracking-tight text-[var(--text-primary)] sm:text-3xl"
      >
        想聊点什么？
      </h1>
      <Composer
        v-if="projects.currentId"
        :key="projects.currentId"
        ref="composer"
        class="mb-auto"
        :home-project-id="projects.currentId"
      />
    </div>
  </div>
</template>

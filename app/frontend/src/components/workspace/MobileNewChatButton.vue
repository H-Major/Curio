<script setup lang="ts">
import { computed, inject, type Ref } from 'vue';
import { SquarePen } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { CHATS } from '@/engine/catalog';

const actions = inject<{
  isMobile: Readonly<Ref<boolean>>;
  newSessionProject: Readonly<Ref<string>>;
  createTree: (projectId: string) => void;
} | null>('workspaceActions', null);
const projectId = actions?.newSessionProject;
const label = computed(() => (projectId?.value === CHATS ? '新聊天' : '在当前项目中新建会话'));
</script>

<template>
  <Button
    v-if="actions?.isMobile.value && projectId"
    variant="ghost"
    size="iconSm"
    class="ml-auto size-9 rounded-full"
    :aria-label="label"
    :title="label"
    @click="actions.createTree(projectId)"
  >
    <SquarePen :size="18" :stroke-width="1.7" aria-hidden="true" />
  </Button>
</template>

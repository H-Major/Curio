<script setup lang="ts">
import { computed, inject, type Ref } from 'vue';
import { List, ListTree } from 'lucide-vue-next';
import WorkspaceModeToggle from './WorkspaceModeToggle.vue';

const workspace = inject<{
  isMobile: Readonly<Ref<boolean>>;
  treeMode: Readonly<Ref<boolean>>;
  toggleTreeMode: () => void;
} | null>('workspaceActions', null);
const treeMode = workspace?.treeMode;
const hint = computed(() =>
  treeMode?.value
    ? '当前为树形排列，点击按最近使用平铺会话'
    : '当前按最近使用平铺会话，点击切换为树形排列',
);
</script>

<template>
  <WorkspaceModeToggle
    v-if="workspace && !workspace.isMobile.value && treeMode !== undefined"
    :icons="[List, ListTree]"
    :right-active="treeMode"
    role="switch"
    aria-label="树形排列"
    :aria-checked="treeMode"
    :aria-description="hint"
    :title="hint"
    @click="workspace.toggleTreeMode"
  />
</template>

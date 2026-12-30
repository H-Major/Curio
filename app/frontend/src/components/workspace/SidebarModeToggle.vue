<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, inject, type Ref } from 'vue';
import { List, ListTree } from 'lucide-vue-next';
import WorkspaceModeToggle from './WorkspaceModeToggle.vue';

const tr = useDisplayText();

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
    :icon="treeMode ? ListTree : List"
    role="switch"
    :aria-label="tr('树形排列')"
    :aria-checked="treeMode"
    :aria-description="tr(hint)"
    :title="tr(hint)"
    @click="workspace.toggleTreeMode"
  />
</template>

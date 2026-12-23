<script setup lang="ts">
import { computed, inject, type Ref } from 'vue';
import { List, ListTree } from 'lucide-vue-next';

const workspace = inject<{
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
  <button
    v-if="workspace && treeMode !== undefined"
    type="button"
    role="switch"
    aria-label="树形排列"
    :aria-checked="treeMode"
    :aria-description="hint"
    :title="hint"
    class="inline-flex h-9 shrink-0 cursor-pointer items-center rounded-full bg-[var(--bg-subtle)] p-0.5 text-[var(--text-secondary)] hover:bg-[var(--border-default)]"
    @click="workspace.toggleTreeMode"
  >
    <span
      v-for="(icon, i) in [List, ListTree]"
      :key="i"
      aria-hidden="true"
      class="inline-flex size-8 items-center justify-center rounded-full transition-colors max-sm:size-7"
      :class="
        treeMode === (i === 1) ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm' : ''
      "
    >
      <component :is="icon" :size="17" :stroke-width="1.75" />
    </span>
  </button>
</template>

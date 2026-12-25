<script setup lang="ts">
import { ref, watch } from 'vue';
import { MoreHorizontal, Settings } from 'lucide-vue-next';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import SidebarTitle from './SidebarTitle.vue';

defineProps<{ email: string; mobile: boolean }>();
const emit = defineEmits<{ 'open-settings': [] }>();
const menu = ref<InstanceType<typeof DropdownMenu>>();
const trigger = ref<HTMLButtonElement>();
const settingsItem = ref<HTMLButtonElement>();

watch(settingsItem, (item) => item?.focus({ preventScroll: true }));

function dismiss() {
  menu.value?.close();
  trigger.value?.focus({ preventScroll: true });
}
</script>

<template>
  <button
    v-if="mobile"
    type="button"
    class="sidebar-settings flex h-11 flex-1 cursor-pointer items-center gap-2 rounded-[var(--radius-md)] pr-1.5 pl-3.5 text-base font-medium text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)]"
    @click="emit('open-settings')"
  >
    <Settings :size="18" :stroke-width="1.75" aria-hidden="true" />
    设置
  </button>
  <DropdownMenu v-else ref="menu" side="top" wrapper-class="min-w-0 flex-1" class="w-full min-w-0">
    <template #trigger="{ open }">
      <button
        ref="trigger"
        type="button"
        aria-haspopup="menu"
        :aria-expanded="open"
        :aria-label="'账号菜单，' + email"
        class="flex h-11 w-full cursor-pointer items-center gap-2.5 rounded-[var(--radius-md)] px-2 text-sm font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-subtle)] aria-expanded:bg-[var(--bg-subtle)]"
        @keydown.down.prevent="menu?.toggle()"
        @keydown.up.prevent="menu?.toggle()"
      >
        <span
          aria-hidden="true"
          class="grid size-7 shrink-0 place-items-center rounded-full bg-[var(--accent-primary)] font-semibold text-[var(--accent-primary-foreground)]"
        >
          {{ email.charAt(0).toUpperCase() }}
        </span>
        <SidebarTitle :title="email">{{ email }}</SidebarTitle>
        <MoreHorizontal :size="16" class="shrink-0 text-[var(--text-muted)]" aria-hidden="true" />
      </button>
    </template>
    <template #default>
      <button
        ref="settingsItem"
        type="button"
        role="menuitem"
        class="flex h-10 w-full cursor-pointer items-center gap-2.5 rounded-[var(--radius-sm)] px-3 hover:bg-[var(--bg-subtle)] focus-visible:bg-[var(--bg-subtle)]"
        @keydown.esc.stop.prevent="dismiss"
        @keydown.tab="dismiss"
        @click="
          dismiss();
          emit('open-settings');
        "
      >
        <Settings :size="18" :stroke-width="1.75" aria-hidden="true" />
        设置
      </button>
    </template>
  </DropdownMenu>
</template>

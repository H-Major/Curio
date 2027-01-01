<script setup lang="ts">
import { Monitor, Check, Ellipsis } from 'lucide-vue-next';
import { useDisplayText } from '@/lib/displayText';
import { taskSignal, type Machine } from './deviceDirectory';
import AllDevicesIcon from './AllDevicesIcon.vue';
import ConnectionDot from './ConnectionDot.vue';
withDefaults(
  defineProps<{
    mobile?: boolean;
    multi?: boolean;
    portal?: boolean;
    username?: string;
    all: boolean;
    current: string;
    tabs: (Machine & { alias?: string; status: string })[];
  }>(),
  { mobile: true, multi: true, username: undefined },
);
const emit = defineEmits<{
  all: [];
  local: [];
  select: [index: number];
  manage: [index: number];
  close: [index: number];
}>();
const tr = useDisplayText();
</script>
<template>
  <button v-if="multi && mobile" class="pick" :aria-current="all" @click="emit('all')">
    <AllDevicesIcon :size="16" /> {{ tr('全部设备')
    }}<Check v-if="all" class="ml-auto" :size="16" />
  </button>
  <p v-if="username" class="break-all px-2 py-1 text-xs text-[var(--text-muted)]">
    {{ username }}
  </p>
  <button v-if="!portal" class="pick" :class="{ 'min-h-11': mobile }" @click="emit('local')">
    <Monitor :size="16" /> {{ tr('本机')
    }}<Check v-if="!current && !all" class="ml-auto" :size="16" />
  </button>
  <template v-if="mobile">
    <div v-for="(t, i) in tabs" :key="t.id" class="flex items-center">
      <button
        class="pick min-w-0 flex-1"
        :aria-current="!all && t.id === current"
        @click="emit('select', i)"
      >
        <ConnectionDot :state="t.light" />
        <Monitor class="shrink-0" :size="16" />
        <span class="min-w-0 flex-1">
          <span class="block truncate">{{ t.alias || t.name }}</span>
          <small class="block text-[var(--text-secondary)]" role="status">
            {{ t.status }}
            {{ t.id === current ? '' : taskSignal(t.activity)?.label }}
          </small>
        </span>
        <Check v-if="!all && t.id === current" :size="16" />
      </button>
      <button
        class="grid size-11 place-items-center"
        :aria-label="'连接详情 ' + t.name"
        @click="emit('manage', i)"
      >
        <Ellipsis :size="17" />
      </button>
      <button
        class="h-11 px-2 text-sm text-[var(--text-secondary)]"
        :aria-label="'断开 ' + t.name"
        @click="emit('close', i)"
      >
        {{ tr('断开') }}
      </button>
    </div>
  </template>
</template>
<style scoped>
.pick {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 9px;
  border-radius: 8px;
  text-align: left;
}
.pick:hover,
.pick:focus-visible {
  background: var(--bg-subtle);
}
.pick:where([aria-current]) {
  min-height: 44px;
}
</style>

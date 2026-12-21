<script setup lang="ts">
import { computed } from 'vue';
import { RefreshCw } from 'lucide-vue-next';
import { useRunStore } from '@/stores';

defineProps<{ error: string }>();
defineEmits<{ retry: [] }>();
const runs = useRunStore();
const failure = computed(() => Object.keys(runs.syncFailures)[0]);
</script>

<template>
  <button
    v-if="runs.wsState === 'connected' && (failure || error)"
    type="button"
    class="grid size-11 shrink-0 place-items-center text-[var(--text-secondary)]"
    aria-label="同步失败，重新同步"
    title="同步失败，重新同步"
    @click="failure ? runs.retrySync(failure) : $emit('retry')"
  >
    <RefreshCw :size="16" aria-hidden="true" />
  </button>
</template>

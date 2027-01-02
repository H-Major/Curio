<script setup lang="ts">
import { Check } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { useDisplayText } from '@/lib/displayText';
import FirstUseRecommendation from './FirstUseRecommendation.vue';

export type HarnessStatus = { text: string; tone?: 'pending' | 'uninstalled' };
interface HarnessRow {
  h: { harness_id: string; icon_key: string; display_name: string };
  status: HarnessStatus;
}

defineProps<{
  rows: HarnessRow[];
  loading: boolean;
  hasDetectedHarness: boolean;
  harnessId: string;
  available: Set<string>;
  installable: (id: string) => boolean;
  disabled?: boolean;
  recommendOpenCode?: boolean;
}>();
const emit = defineEmits<{ choose: [id: string] }>();
const tr = useDisplayText();
</script>

<template>
  <h2 v-if="loading" class="text-base font-medium">
    <span role="status">{{ tr('正在检测 Harness 和连接') }}</span>
  </h2>
  <h2 v-else class="text-sm font-medium">
    {{ tr(hasDetectedHarness ? '检测到的 Harness 和连接' : '还没有检测到可用的 Harness') }}
  </h2>
  <ul
    class="mt-3 grid gap-2 sm:grid-cols-2"
    :aria-label="loading ? '各 Harness 检测进度' : undefined"
  >
    <li
      v-for="{ h, status } in rows"
      :key="h.harness_id"
      class="relative flex min-h-16 min-w-0 items-start gap-2.5 rounded-xl border px-3 py-2.5 transition-colors"
      :class="[
        h.harness_id === harnessId
          ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)]'
          : 'border-[var(--border-default)]',
        !disabled && available.has(h.harness_id) && 'hover:bg-[var(--bg-subtle)]',
        status.tone === 'uninstalled' && 'harness-card-uninstalled',
      ]"
    >
      <HarnessIcon :harness="h.icon_key" :size="21" class="mt-0.5 shrink-0" />
      <div class="min-w-0 flex-1">
        <h3 class="text-sm font-medium">
          <button
            v-if="!loading && available.has(h.harness_id)"
            type="button"
            :disabled="disabled"
            :aria-pressed="h.harness_id === harnessId"
            :aria-label="'选择 ' + h.display_name"
            class="text-left after:absolute after:inset-0 after:rounded-xl enabled:cursor-pointer"
            @click="emit('choose', h.harness_id)"
          >
            {{ h.display_name }}
          </button>
          <template v-else>{{ h.display_name }}</template>
          <FirstUseRecommendation v-if="recommendOpenCode && h.harness_id === 'opencode'" />
        </h3>
        <div
          v-if="loading && status.tone === 'pending'"
          class="scan-track mt-2.5"
          aria-hidden="true"
        >
          <div class="scan-fill" />
        </div>
        <slot
          v-if="status.tone === 'uninstalled' && installable(h.harness_id)"
          :id="h.harness_id"
          name="install"
          :label="h.display_name"
        />
        <p
          v-else
          class="harness-status mt-0.5 text-xs leading-relaxed [overflow-wrap:anywhere]"
          :class="{ 'harness-status-pending': status.tone === 'pending' }"
        >
          {{ status.text }}
        </p>
      </div>
      <Check
        v-if="h.harness_id === harnessId"
        :size="17"
        class="mt-0.5 shrink-0 text-[var(--accent-primary)]"
        aria-hidden="true"
      />
    </li>
  </ul>
</template>

<style scoped>
.harness-status {
  color: var(--text-secondary);
}

.harness-status-pending {
  color: color-mix(in srgb, var(--status-caution) 80%, var(--text-primary));
}

.harness-card-uninstalled {
  border-color: color-mix(in srgb, var(--border-default), var(--bg-sidebar));
  background-color: var(--bg-sidebar);
  color: var(--text-muted);
}

.harness-card-uninstalled .harness-status {
  color: inherit;
}

.scan-track {
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--border-default);
}

.scan-fill {
  height: 100%;
  border-radius: inherit;
  background: var(--accent-primary);
  transform: scaleX(0.35);
  transform-origin: left;
}

@media (prefers-reduced-motion: no-preference) {
  .scan-fill {
    animation: scan-progress 30s linear both;
  }
}

@keyframes scan-progress {
  0% {
    transform: scaleX(0.08);
  }
  100% {
    transform: scaleX(0.9);
  }
}
</style>

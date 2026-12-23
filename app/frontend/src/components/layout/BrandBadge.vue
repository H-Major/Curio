<script setup lang="ts">
import { APP_VERSION } from '@/lib/appVersion';

defineProps<{ prominent?: boolean; icon?: string }>();
</script>

<template>
  <div class="flex min-w-0 items-center gap-2" :class="{ 'max-[380px]:gap-1': prominent }">
    <img
      :src="icon ?? '/favicon.svg'"
      alt=""
      aria-hidden="true"
      width="26"
      height="26"
      draggable="false"
      data-testid="brand-icon"
      class="shrink-0 rounded-[var(--radius-sm)] select-none"
      :class="{ 'size-8 min-[380px]:size-9 sm:size-10': prominent }"
    />
    <div class="flex min-w-0 items-baseline gap-1.5">
      <span
        class="brand-name truncate font-semibold tracking-tight text-[var(--text-primary)]"
        :class="prominent ? 'text-xl min-[380px]:text-[22px] sm:text-2xl' : 'text-base'"
      >
        Curio
      </span>
      <span
        v-if="APP_VERSION"
        data-testid="app-version"
        :class="{ 'max-[380px]:text-[11px]': prominent }"
        class="shrink-0 text-[13px] font-normal leading-none tabular-nums text-[var(--text-muted)]"
      >
        {{ APP_VERSION }}
      </span>
    </div>
  </div>
</template>

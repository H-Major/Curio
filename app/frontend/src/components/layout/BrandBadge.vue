<script setup lang="ts">
import { APP_VERSION } from '@/lib/appVersion';
</script>

<template>
  <div class="flex min-w-0 items-center gap-2">
    <img
      src="/favicon.svg"
      alt=""
      aria-hidden="true"
      width="26"
      height="26"
      draggable="false"
      data-testid="brand-icon"
      class="shrink-0 rounded-[var(--radius-sm)] select-none"
    />
    <div class="flex min-w-0 items-baseline gap-1.5">
      <span class="truncate text-base font-semibold tracking-tight text-[var(--text-primary)]">
        CurioTree
      </span>
      <span
        v-if="APP_VERSION"
        data-testid="app-version"
        class="shrink-0 text-[13px] font-normal leading-none tabular-nums text-[var(--text-muted)]"
      >
        {{ APP_VERSION }}
      </span>
    </div>
  </div>
</template>

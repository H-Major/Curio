<script setup lang="ts">
withDefaults(
  defineProps<{
    size?: number | string;
    strokeWidth?: number | string;
  }>(),
  {
    size: 24,
    strokeWidth: 2,
  },
);
</script>

<template>
  <svg
    xmlns="http://www.w3.org/2000/svg"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    class="lucide lucide-all-devices"
    aria-hidden="true"
  >
    <path d="M7 7V5a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-3" />
    <rect width="15" height="11" x="2" y="7" rx="2" />
    <line x1="9.5" x2="9.5" y1="18" y2="21" />
    <line x1="6.5" x2="12.5" y1="21" y2="21" />
  </svg>
</template>

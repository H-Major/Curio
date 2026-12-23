<script setup lang="ts">
import { inject } from 'vue';
import { experienceKey } from '@/lib/experience';
import { workspacePath } from '@/router';
const demo = inject(experienceKey, null);
defineProps<{ label: string }>();
</script>
<template>
  <button
    v-if="demo"
    type="button"
    aria-describedby="shared-notice"
    class="cursor-pointer disabled:opacity-60"
    :disabled="demo.busy"
    @click="demo.enter"
  >
    立即体验 <slot />
  </button>
  <a v-else :href="workspacePath">{{ label }} <slot /></a>
</template>

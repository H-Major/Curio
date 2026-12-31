<script setup lang="ts">
import { CodeXml, Plug } from 'lucide-vue-next';
import codexLight from '@/assets/icons/harness/light/codex.svg';
import codexDark from '@/assets/icons/harness/dark/codex.svg';
import opencodeLight from '@/assets/icons/harness/light/opencode.svg';
import opencodeDark from '@/assets/icons/harness/dark/opencode.svg';
import antigravityLight from '@/assets/icons/harness/light/antigravity.svg';
import antigravityDark from '@/assets/icons/harness/dark/antigravity.svg';
import deepseekLight from '@/assets/icons/harness/light/deepseek-harness.svg';
import deepseekDark from '@/assets/icons/harness/dark/deepseek-harness.svg';

withDefaults(defineProps<{ harness: string; size?: number }>(), { size: 19 });

const icons: Record<string, { light: string; dark: string }> = {
  codex: { light: codexLight, dark: codexDark },
  opencode: { light: opencodeLight, dark: opencodeDark },
  antigravity: { light: antigravityLight, dark: antigravityDark },
  dsh: { light: deepseekLight, dark: deepseekDark },
};
</script>

<template>
  <span
    v-if="icons[harness]"
    class="harness-icon shrink-0"
    :style="{ width: `${size}px`, height: `${size}px` }"
    aria-hidden="true"
  >
    <img :src="icons[harness].light" alt="" class="harness-icon-light" />
    <img :src="icons[harness].dark" alt="" class="harness-icon-dark" />
  </span>
  <CodeXml v-else-if="harness === 'workbuddy-code-cn'" :size="size" aria-hidden="true" />
  <Plug v-else :size="size" :stroke-width="1.75" aria-hidden="true" class="shrink-0" />
</template>

<style scoped>
.harness-icon {
  display: inline-grid;
  place-items: center;
}
.harness-icon img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.harness-icon-dark,
:root.dark .harness-icon-light {
  display: none;
}
:root.dark .harness-icon-dark {
  display: block;
}
</style>

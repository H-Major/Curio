<script setup lang="ts">
import { computed } from 'vue';
import { Plug } from 'lucide-vue-next';
import codexLight from '@/assets/icons/harness/light/codex.svg';
import codexDark from '@/assets/icons/harness/dark/codex.svg';
import opencodeLight from '@/assets/icons/harness/light/opencode.svg';
import opencodeDark from '@/assets/icons/harness/dark/opencode.svg';
import antigravityLight from '@/assets/icons/harness/light/antigravity.svg';
import antigravityDark from '@/assets/icons/harness/dark/antigravity.svg';
import deepseekLight from '@/assets/icons/harness/light/deepseek-harness.svg';
import deepseekDark from '@/assets/icons/harness/dark/deepseek-harness.svg';
import codexMono from '@/assets/icons/harness/mono/codex.svg';
import opencodeMono from '@/assets/icons/harness/mono/opencode.svg';
import antigravityMono from '@/assets/icons/harness/mono/antigravity.svg';
import codebuddyMono from '@/assets/icons/harness/mono/codebuddy.svg';
import deepseekMono from '@/assets/icons/harness/mono/deepseek.svg';

const props = withDefaults(
  defineProps<{ harness: string; size?: number; monochrome?: boolean }>(),
  { size: 19 },
);

type Icon = { mono: string; themed?: { light: string; dark: string } };
const icons: Record<string, Icon> = {
  codex: { mono: codexMono, themed: { light: codexLight, dark: codexDark } },
  opencode: { mono: opencodeMono, themed: { light: opencodeLight, dark: opencodeDark } },
  antigravity: {
    mono: antigravityMono,
    themed: { light: antigravityLight, dark: antigravityDark },
  },
  'workbuddy-code-cn': { mono: codebuddyMono },
  dsh: { mono: deepseekMono, themed: { light: deepseekLight, dark: deepseekDark } },
};
const icon = computed(() => icons[props.harness]);
const dimensions = computed(() => ({ width: props.size + 'px', height: props.size + 'px' }));
const mask = computed(() => `url("${icon.value?.mono}")`);
</script>

<template>
  <span
    v-if="icon?.themed && !monochrome"
    class="harness-icon shrink-0"
    :style="dimensions"
    aria-hidden="true"
  >
    <img :src="icon.themed.light" alt="" class="harness-icon-light" />
    <img :src="icon.themed.dark" alt="" class="harness-icon-dark" />
  </span>
  <span
    v-else-if="icon?.mono"
    class="harness-mono shrink-0"
    :style="{ ...dimensions, maskImage: mask }"
    aria-hidden="true"
  />
  <Plug v-else :size="size" :stroke-width="1.75" aria-hidden="true" class="shrink-0" />
</template>

<style scoped>
.harness-mono {
  display: inline-block;
  background-color: currentColor;
  mask: center / contain no-repeat;
}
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

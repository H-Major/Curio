<script setup lang="ts">
import { computed } from 'vue';
import { resolveModelIcon } from '@/lib/modelIcon';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import ProviderIcon from '@/components/modals/opencode/ProviderIcon.vue';

const props = defineProps<{ provider: string; name: string }>();
const brands: Record<string, string> = { openai: 'GPT', volcengine: '豆包' };
const model = computed(() => brands[props.provider] ?? props.name);
</script>

<template>
  <HarnessIcon v-if="provider.startsWith('opencode')" harness="opencode" />
  <ModelIcon v-else-if="resolveModelIcon(model) !== 'default'" :model="model" :size="19" />
  <ProviderIcon v-else :provider="provider" :name="name" />
</template>

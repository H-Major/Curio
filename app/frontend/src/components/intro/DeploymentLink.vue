<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';

import { ArrowUpRight, Github } from 'lucide-vue-next';
import { deploymentGuide, repository } from '@/lib/projectLinks';

const tr = useDisplayText();
const english = useIntroEnglish();
</script>

<template>
  <a :href="english ? repository + '/blob/main/README.en.md#quick-start' : deploymentGuide" target="_blank" rel="noopener noreferrer">
    <Github :size="19" aria-hidden="true" />
    <slot>{{ tr('去 GitHub 下载并部署') }}</slot>
    <ArrowUpRight :size="16" aria-hidden="true" />
  </a>
</template>

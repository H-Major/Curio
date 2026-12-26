<script setup lang="ts">
import { ArrowUpRight, Github } from 'lucide-vue-next';
import { deploymentGuide } from '@/lib/projectLinks';
</script>

<template>
  <a :href="deploymentGuide" target="_blank" rel="noopener noreferrer">
    <Github :size="19" aria-hidden="true" />
    <slot>去 GitHub 下载并部署</slot>
    <ArrowUpRight :size="16" aria-hidden="true" />
  </a>
</template>

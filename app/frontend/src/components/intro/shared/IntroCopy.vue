<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

const tr = useDisplayText();
</script>

<template>
  <p class="intro-copy">
    {{ tr('开箱即用，一键接入你的Harness') }}<br />
    {{ tr('桌面端与移动端无缝互联') }}<br />
    {{ tr('让你的 Agent 跨会话、跨设备直接交流') }}
  </p>
</template>

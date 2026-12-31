<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

const tr = useDisplayText();
</script>

<template>
  <p class="intro-copy">
    {{ tr('同时调用多款主流 Harness') }}<br />
    {{ tr('桌面端与移动端无缝互联') }}<br />
    {{ tr('让你的 Agent 跨会话、跨设备直接交流') }}
  </p>
</template>

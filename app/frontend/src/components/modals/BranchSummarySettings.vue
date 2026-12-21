<script setup lang="ts">
import BackgroundModelControls from './BackgroundModelControls.vue';
</script>

<template>
  <BackgroundModelControls purpose="summary">
    新分支优先使用问答原文。仅超出预算时，所选摘要服务才会收到需要压缩的早期问答。会话重建使用本轮问答模型。
  </BackgroundModelControls>
</template>

<script setup lang="ts">
import BackgroundModelControls from './BackgroundModelControls.vue';
</script>

<template>
  <BackgroundModelControls purpose="summary">
    新建分支时优先保留完整对话原文。只有历史对话太长、超出模型字数上限时，才会用这里选的模型把早期对话浓缩一下。
  </BackgroundModelControls>
</template>

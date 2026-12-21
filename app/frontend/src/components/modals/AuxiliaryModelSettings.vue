<script setup lang="ts">
import BackgroundModelControls from './BackgroundModelControls.vue';
</script>

<template>
  <BackgroundModelControls purpose="title">
    新建对话或分支发出第一个问题后，自动用这里选的模型起一个 10 字以内的简短标题。不设置时，直接截取问题开头作为标题。
  </BackgroundModelControls>
</template>

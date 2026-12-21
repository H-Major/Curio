<script setup lang="ts">
import BackgroundModelControls from './BackgroundModelControls.vue';
</script>

<template>
  <BackgroundModelControls purpose="title">
    后台会将「新建会话」和未命名子分支的首问发给所选模型，生成约 10
    字的标题。未设置时，新会话用首问开头命名。
  </BackgroundModelControls>
</template>

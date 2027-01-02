<script setup lang="ts">
withDefaults(defineProps<{ light: string; dark: string; size?: number }>(), { size: 16 });
</script>

<template>
  <span
    aria-hidden="true"
    data-brand-icon
    class="brand-icon inline-block shrink-0"
    :style="{
      width: size + 'px',
      height: size + 'px',
      '--icon-light': 'url(' + light + ')',
      '--icon-dark': 'url(' + dark + ')',
    }"
  />
</template>

<style scoped>
.brand-icon {
  background: var(--icon-light) center / contain no-repeat;
}
:root.dark .brand-icon {
  background-image: var(--icon-dark);
}
</style>

<script setup lang="ts">
defineProps<{ open: boolean }>();

function disableLeavingRows(element: Element) {
  element.setAttribute('inert', '');
}
</script>

<template>
  <Transition name="project-collapse" @before-leave="disableLeavingRows">
    <div v-if="open" class="project-collapse">
      <div class="min-h-0 min-w-0 space-y-0.5">
        <slot />
      </div>
    </div>
  </Transition>
</template>

<style scoped>
.project-collapse {
  display: grid;
  grid-template-rows: 1fr;
}

@media (prefers-reduced-motion: no-preference) {
  .project-collapse-enter-active,
  .project-collapse-leave-active {
    overflow: clip;
    transition: grid-template-rows 200ms ease-in-out;
  }

  .project-collapse-enter-from,
  .project-collapse-leave-to {
    grid-template-rows: 0fr;
  }
}
</style>

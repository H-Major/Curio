<template>
  <span aria-hidden="true" class="flex gap-0.5">
    <span
      v-for="i in 3"
      :key="i"
      class="curio-status-pulse size-1 rounded-full bg-current"
      :style="{ animationDelay: `${(i - 3) * 180}ms` }"
    />
  </span>
</template>

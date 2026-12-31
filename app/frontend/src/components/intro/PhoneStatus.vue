<template>
  <div class="status">
    <span>9:41</span><span class="island" />
    <svg viewBox="0 0 78 16" fill="currentColor">
      <rect
        v-for="i in 4"
        :key="i"
        :x="(i - 1) * 5.5"
        :y="12 - i * 2.5"
        width="4"
        :height="4 + i * 2.5"
        rx="1"
      />
      <path
        d="M26 5a14 14 0 0 1 19 0l-2.1 2.2a11 11 0 0 0-14.8 0z M29.5 8.6a9 9 0 0 1 12 0l-2.1 2.2a6 6 0 0 0-7.8 0z M33 12.2a4 4 0 0 1 5 0l-2.5 2.7z"
      />
      <rect x="51" y="2" width="24" height="12" rx="4" />
    </svg>
  </div>
</template>

<style scoped>
.status {
  display: grid;
  grid-template-columns: 1fr 26% 1fr;
  align-items: center;
  justify-items: center;
  height: 56px;
  flex-shrink: 0;
  font-size: 17px;
  font-weight: 600;
}
.status svg {
  width: 72px;
}
.island {
  width: 100%;
  height: 32px;
  border-radius: 999px;
  background: black;
}
</style>

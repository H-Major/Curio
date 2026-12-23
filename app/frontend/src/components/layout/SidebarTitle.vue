<template>
  <span class="sidebar-title"><span><slot /></span></span>
</template>

<style scoped>
.sidebar-title {
  flex: 1;
  min-width: 0;
  container-type: inline-size;
  overflow: hidden;
  white-space: nowrap;
  text-align: left;
}
.sidebar-title > span {
  display: block;
  width: max-content;
  /* 100% 是文字宽度，100cqi 是扣除按钮和状态点后的可用宽度。
     文字放得下时渐隐宽度为零，超出时只在可见末端渐隐。 */
  --fade: clamp(0px, (100% - 100cqi) * 100, 1.6em);
  mask-image: linear-gradient(to right, black calc(100cqi - var(--fade)), transparent 100cqi);
}
</style>

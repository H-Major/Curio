<script setup lang="ts">
import { ArrowUpRight } from 'lucide-vue-next';

defineEmits<{ select: [phone: boolean] }>();
const devices = [
  { label: '电脑端', phone: false },
  { label: '手机端', phone: true },
];
</script>

<template>
  <div class="screens mt-8">
    <a
      v-for="device in devices"
      :key="device.label"
      href="#preview"
      class="group grid min-w-0 justify-items-center gap-3 text-sm text-zinc-400 transition-colors hover:text-white"
      @click="$emit('select', device.phone)"
    >
      <div v-if="!device.phone" class="screen desktop" aria-hidden="true">
        <div class="rail" />
        <div class="pane source">
          <span class="mark" />
        </div>
        <div class="pane active">
          <span class="pill" />
          <span class="line w-4/5" />
          <span class="line w-3/5" />
        </div>
      </div>

      <div v-else class="screen phone" aria-hidden="true">
        <span class="island" />
        <div class="phone-body">
          <span class="pill" />
          <span class="line w-4/5" />
          <span class="line w-3/5" />
        </div>
        <span class="home" />
      </div>

      <span class="inline-flex items-center gap-1">
        体验{{ device.label }} <ArrowUpRight :size="14" aria-hidden="true" />
      </span>
    </a>
  </div>
</template>

<style scoped>
.screens {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 108px;
  align-items: end;
  gap: 24px;
  max-width: 500px;
  margin-inline: auto;
}
.screen {
  display: flex;
  width: 100%;
  overflow: hidden;
  background: var(--bg-canvas);
  transition: border-color 180ms;
}
.desktop {
  aspect-ratio: 16 / 10;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--border-default) 85%, transparent);
}
.group:hover .desktop {
  border-color: var(--border-strong);
}
.rail {
  width: 22%;
  flex-shrink: 0;
  background: var(--bg-sidebar);
}
.pane {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  justify-content: center;
  gap: 10px;
  padding: 20px 18px;
}
.source {
  background: color-mix(in srgb, var(--bg-sidebar) 40%, transparent);
  border-right: 1px solid color-mix(in srgb, var(--border-default) 55%, transparent);
}
.mark {
  width: 48%;
  height: 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 30%, transparent);
  border-bottom: 2px solid color-mix(in srgb, var(--accent-primary) 75%, transparent);
}
.pill {
  align-self: flex-end;
  width: 46%;
  height: 8px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent-primary) 65%, transparent);
}
.line {
  height: 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 26%, transparent);
}
.phone {
  width: 108px;
  aspect-ratio: 71.5 / 149.6;
  flex-direction: column;
  border-radius: 22px;
  border: 3px solid var(--brand-preview-frame);
  outline: 1px solid color-mix(in srgb, var(--border-strong) 80%, transparent);
}
.group:hover .phone {
  outline-color: var(--text-secondary);
}
.island {
  width: 34%;
  height: 8px;
  margin: 8px auto 0;
  border-radius: 999px;
  background: black;
}
.phone-body {
  display: flex;
  flex: 1;
  flex-direction: column;
  justify-content: center;
  gap: 9px;
  padding: 0 12px;
}
.home {
  width: 34%;
  height: 2.5px;
  margin: 0 auto 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-primary) 55%, transparent);
}
@media (max-width: 480px) {
  .screens {
    grid-template-columns: minmax(0, 1fr) 82px;
    gap: 16px;
  }
  .pane {
    padding: 12px 10px;
    gap: 7px;
  }
  .phone {
    width: 82px;
    border-radius: 18px;
  }
  .phone-body {
    padding: 0 9px;
    gap: 7px;
  }
}
</style>

<script setup lang="ts">
import { ArrowUpRight } from 'lucide-vue-next';

defineEmits<{ select: [phone: boolean] }>();
const devices = [
  { label: '电脑端', phone: false },
  { label: '手机端', phone: true },
];
</script>

<template>
  <div class="screens mt-9">
    <a
      v-for="device in devices"
      :key="device.label"
      href="#preview"
      class="group grid min-w-0 justify-items-center gap-3.5 text-sm text-zinc-400 transition-colors hover:text-white"
      @click="$emit('select', device.phone)"
    >
      <div v-if="!device.phone" class="screen desktop" aria-hidden="true">
        <div class="rail">
          <span class="brand" />
          <div class="rail-items">
            <span class="rail-item" />
            <span class="rail-item active" />
            <span class="rail-item short" />
          </div>
        </div>

        <div class="main">
          <div class="topbar">
            <span class="crumb" />
            <span class="crumb current" />
            <span class="view-dot" />
          </div>

          <div class="panes">
            <div class="pane source">
              <span class="bubble w-1/2" />
              <div class="lines">
                <span class="line w-11/12" />
                <span class="line w-4/5"><i class="anchor" /></span>
              </div>
              <div class="composer">
                <span class="send muted" />
              </div>
            </div>

            <div class="pane">
              <span class="quote" />
              <span class="bubble w-3/5" />
              <div class="lines">
                <span class="line w-11/12" />
                <span class="line w-3/4" />
              </div>
              <div class="composer">
                <span class="send" />
              </div>
            </div>
          </div>
        </div>
      </div>

      <div v-else class="screen phone" aria-hidden="true">
        <span class="island" />
        <div class="phone-topbar">
          <span class="menu" />
          <span class="crumb current" />
        </div>
        <div class="phone-body">
          <span class="quote" />
          <span class="bubble w-4/5" />
          <div class="lines">
            <span class="line w-full" />
            <span class="line w-4/5" />
          </div>
          <div class="composer compact">
            <span class="send" />
          </div>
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
  grid-template-columns: minmax(0, 1fr) 150px;
  align-items: end;
  gap: 24px;
  max-width: 680px;
  margin-inline: auto;
}
.screen {
  display: flex;
  width: 100%;
  overflow: hidden;
  background: var(--bg-canvas);
  box-shadow: var(--brand-preview-shadow);
  transition:
    border-color 180ms,
    transform 180ms;
}
.group:hover .screen {
  transform: translateY(-2px);
}
.desktop {
  aspect-ratio: 16 / 10;
  border-radius: 14px;
  border: 1px solid color-mix(in srgb, var(--border-default) 90%, transparent);
}
.group:hover .desktop {
  border-color: var(--border-strong);
}
.rail {
  display: flex;
  width: 21%;
  flex-shrink: 0;
  flex-direction: column;
  gap: 18px;
  padding: 14px 10px;
  background: var(--bg-sidebar);
}
.brand {
  width: 46%;
  height: 8px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-primary) 50%, transparent);
}
.rail-items {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.rail-item {
  height: 16px;
  border-radius: 5px;
  background: color-mix(in srgb, var(--text-muted) 15%, transparent);
}
.rail-item.short {
  width: 72%;
}
.rail-item.active {
  background: var(--accent-primary-soft);
}
.main {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
}
.topbar {
  display: flex;
  height: 32px;
  flex-shrink: 0;
  align-items: center;
  gap: 7px;
  padding: 0 14px;
  border-bottom: 1px solid color-mix(in srgb, var(--border-default) 50%, transparent);
}
.crumb {
  width: 38px;
  height: 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 26%, transparent);
}
.crumb.current {
  width: 48px;
  background: color-mix(in srgb, var(--text-primary) 42%, transparent);
}
.view-dot {
  margin-left: auto;
  width: 14px;
  height: 8px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent-primary) 65%, transparent);
}
.panes {
  display: flex;
  min-height: 0;
  flex: 1;
}
.pane {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 12px;
  padding: 20px 16px 14px;
}
.source {
  background: color-mix(in srgb, var(--bg-sidebar) 38%, transparent);
  border-right: 1px solid color-mix(in srgb, var(--border-default) 55%, transparent);
}
.quote {
  align-self: flex-end;
  width: 38%;
  height: 7px;
  border-radius: 999px;
  background: var(--accent-primary-soft);
  border-left: 2px solid var(--accent-primary);
}
.bubble {
  align-self: flex-end;
  height: 18px;
  border-radius: 999px;
  background: var(--bg-user-bubble);
}
.lines {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.line {
  position: relative;
  display: block;
  height: 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-secondary) 24%, transparent);
}
.anchor {
  position: absolute;
  inset: -1px auto -1px 22%;
  width: 34%;
  border-radius: 3px;
  background: var(--accent-primary-soft);
  border-bottom: 2px solid var(--accent-primary);
}
.composer {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  height: 28px;
  padding: 0 6px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--border-default) 70%, transparent);
  background: var(--bg-surface);
}
.composer.compact {
  height: 24px;
  padding: 0 5px;
}
.send {
  width: 16px;
  height: 16px;
  border-radius: 999px;
  background: var(--accent-primary);
}
.composer.compact .send {
  width: 14px;
  height: 14px;
}
.send.muted {
  background: color-mix(in srgb, var(--text-muted) 28%, transparent);
}
.phone {
  width: 150px;
  aspect-ratio: 71.5 / 149.6;
  flex-direction: column;
  border-radius: 28px;
  border: 4px solid var(--brand-preview-frame);
  outline: 1.5px solid color-mix(in srgb, var(--border-strong) 85%, transparent);
}
.group:hover .phone {
  outline-color: var(--text-secondary);
}
.island {
  width: 32%;
  height: 10px;
  margin: 9px auto 4px;
  border-radius: 999px;
  background: black;
}
.phone-topbar {
  display: flex;
  height: 26px;
  align-items: center;
  gap: 7px;
  padding: 0 11px;
  border-bottom: 1px solid color-mix(in srgb, var(--border-default) 45%, transparent);
}
.menu {
  width: 11px;
  height: 6px;
  flex-shrink: 0;
  border-top: 1.5px solid color-mix(in srgb, var(--text-secondary) 55%, transparent);
  border-bottom: 1.5px solid color-mix(in srgb, var(--text-secondary) 55%, transparent);
}
.phone-body {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  gap: 11px;
  padding: 16px 11px 10px;
}
.home {
  width: 34%;
  height: 3px;
  margin: 0 auto 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-primary) 60%, transparent);
}
@media (max-width: 560px) {
  .screens {
    grid-template-columns: minmax(0, 1fr) 98px;
    gap: 16px;
  }
  .source {
    display: none;
  }
  .rail {
    width: 24%;
    padding: 10px 7px;
  }
  .pane {
    padding: 14px 12px 10px;
  }
  .phone {
    width: 98px;
    border-radius: 20px;
  }
  .phone-body {
    padding: 10px 8px 8px;
    gap: 8px;
  }
}
</style>

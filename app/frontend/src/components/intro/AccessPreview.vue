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
      class="group grid min-w-0 justify-items-center gap-4 text-sm text-zinc-300 transition-colors hover:text-white"
      @click="$emit('select', device.phone)"
    >
      <div
        v-if="!device.phone"
        class="screen desktop transition-transform duration-200 group-hover:-translate-y-0.5"
        aria-hidden="true"
      >
        <div class="sidebar">
          <span class="bar brand-bar" />
          <span class="bar nav-bar mt-3" />
          <span class="bar nav-bar short mt-1.5" />
          <div class="nav-group mt-4">
            <span class="bar item-bar" />
            <span class="bar item-bar active" />
            <span class="bar item-bar short" />
          </div>
          <div class="nav-group mt-4">
            <span class="bar item-bar short" />
            <span class="bar item-bar" />
          </div>
          <div class="account-bar">
            <span class="avatar-dot" />
            <span class="bar flex-1" />
          </div>
        </div>

        <div class="main">
          <div class="topbar">
            <span class="bar crumb-parent" />
            <span class="bar crumb-current" />
            <span class="topbar-actions">
              <span class="dot" />
              <span class="dot active" />
              <span class="dot" />
            </span>
          </div>

          <div class="panes">
            <div class="pane source">
              <span class="bubble w-3/5" />
              <div class="lines">
                <span class="line w-11/12" />
                <span class="line w-full">
                  <i class="anchor-highlight" />
                </span>
                <span class="line w-3/4" />
              </div>
              <div class="code-skeleton" />
              <div class="composer">
                <span class="icon-dot" />
                <span class="bar flex-1" />
                <span class="send-dot muted" />
              </div>
            </div>

            <div class="pane branch">
              <div class="quote-bar" />
              <span class="bubble w-2/3" />
              <div class="lines">
                <span class="line w-11/12" />
                <span class="line w-4/5" />
              </div>
              <span class="bubble w-1/2 mt-2" />
              <div class="lines">
                <span class="line w-10/12" />
                <span class="line w-2/3" />
              </div>
              <div class="composer">
                <span class="icon-dot" />
                <span class="bar flex-1" />
                <span class="send-dot" />
              </div>
            </div>
          </div>
        </div>
      </div>

      <div
        v-else
        class="screen phone transition-transform duration-200 group-hover:-translate-y-0.5"
        aria-hidden="true"
      >
        <div class="notch-row">
          <span class="notch" />
        </div>
        <div class="phone-topbar">
          <span class="menu-lines" />
          <span class="bar crumb-current" />
          <span class="topbar-actions">
            <span class="dot" />
            <span class="dot" />
          </span>
        </div>
        <div class="phone-body">
          <div class="quote-bar" />
          <span class="bubble w-4/5" />
          <div class="lines">
            <span class="line w-full" />
            <span class="line w-5/6" />
          </div>
          <span class="bubble w-3/5 mt-2" />
          <div class="lines">
            <span class="line w-11/12" />
            <span class="line w-2/3" />
          </div>
          <div class="composer phone-composer">
            <span class="icon-dot" />
            <span class="bar flex-1" />
            <span class="send-dot" />
          </div>
        </div>
        <span class="home-indicator" />
      </div>

      <span class="inline-flex items-center gap-1">
        体验{{ device.label }} <ArrowUpRight :size="15" aria-hidden="true" />
      </span>
    </a>
  </div>
</template>

<style scoped>
.screens {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 208px;
  align-items: end;
  gap: 28px;
  width: min(920px, 92vw);
  position: relative;
  left: 50%;
  transform: translateX(-50%);
}
.screen {
  display: flex;
  width: 100%;
  overflow: hidden;
  background: var(--bg-canvas);
  box-shadow: var(--brand-preview-shadow);
}
.desktop {
  aspect-ratio: 16 / 10;
  border: 1px solid var(--brand-preview-border);
  border-radius: 16px;
}
.sidebar {
  display: flex;
  width: 22%;
  min-width: 108px;
  flex-direction: column;
  padding: 16px 12px 12px;
  background: var(--bg-sidebar);
}
.bar {
  display: block;
  height: 7px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 28%, transparent);
}
.brand-bar {
  width: 44%;
  height: 10px;
  background: color-mix(in srgb, var(--text-primary) 55%, transparent);
}
.nav-bar {
  width: 72%;
}
.nav-bar.short {
  width: 50%;
}
.nav-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.item-bar {
  width: 84%;
  height: 20px;
  border-radius: 6px;
  background: color-mix(in srgb, var(--text-muted) 14%, transparent);
}
.item-bar.short {
  width: 62%;
}
.item-bar.active {
  width: 100%;
  background: var(--accent-primary-soft);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent-primary) 35%, transparent);
}
.account-bar {
  margin-top: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 10px;
}
.avatar-dot {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent-primary) 75%, transparent);
}
.main {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
}
.topbar {
  display: flex;
  height: 40px;
  flex-shrink: 0;
  align-items: center;
  gap: 8px;
  padding: 0 16px;
  border-bottom: 1px solid color-mix(in srgb, var(--border-default) 55%, transparent);
}
.crumb-parent {
  width: 56px;
}
.crumb-current {
  width: 72px;
  background: color-mix(in srgb, var(--text-primary) 42%, transparent);
}
.topbar-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 6px;
}
.dot {
  width: 10px;
  height: 10px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 30%, transparent);
}
.dot.active {
  background: var(--accent-primary);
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
  padding: 18px 18px 14px;
}
.source {
  background: color-mix(in srgb, var(--bg-sidebar) 35%, transparent);
  border-right: 1px solid color-mix(in srgb, var(--border-default) 65%, transparent);
}
.bubble {
  align-self: flex-end;
  height: 22px;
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
  height: 7px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-secondary) 24%, transparent);
}
.anchor-highlight {
  position: absolute;
  inset: -2px auto -2px 24%;
  width: 34%;
  border-radius: 4px;
  background: var(--accent-primary-soft);
  border-bottom: 2px solid var(--accent-primary);
}
.code-skeleton {
  height: 54px;
  margin-top: 2px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--border-default) 70%, transparent);
  background: var(--bg-sidebar);
}
.quote-bar {
  align-self: flex-end;
  width: 38%;
  height: 10px;
  border-radius: 999px;
  background: var(--accent-primary-soft);
  border-left: 2px solid var(--accent-primary);
}
.composer {
  margin-top: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 34px;
  padding: 0 7px 0 10px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--border-default) 80%, transparent);
  background: var(--bg-surface);
}
.icon-dot {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent-primary) 55%, transparent);
}
.send-dot {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
  border-radius: 999px;
  background: var(--accent-primary);
}
.send-dot.muted {
  background: color-mix(in srgb, var(--text-muted) 28%, transparent);
}
.phone {
  width: 208px;
  aspect-ratio: 71.5 / 149.6;
  flex-direction: column;
  border: 5px solid var(--brand-preview-frame);
  outline: 2px solid var(--brand-preview-outline);
  border-radius: 34px;
}
.notch-row {
  display: flex;
  justify-content: center;
  padding: 9px 0 4px;
}
.notch {
  width: 34%;
  height: 14px;
  border-radius: 999px;
  background: black;
}
.phone-topbar {
  display: flex;
  height: 30px;
  align-items: center;
  gap: 8px;
  padding: 0 12px;
}
.menu-lines {
  width: 13px;
  height: 8px;
  flex-shrink: 0;
  border-top: 1.5px solid color-mix(in srgb, var(--text-secondary) 60%, transparent);
  border-bottom: 1.5px solid color-mix(in srgb, var(--text-secondary) 60%, transparent);
}
.phone-body {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  gap: 11px;
  padding: 12px 12px 10px;
}
.phone-composer {
  height: 30px;
}
.home-indicator {
  width: 34%;
  height: 3px;
  margin: 0 auto 7px;
  border-radius: 999px;
  background: white;
}
@media (max-width: 860px) {
  .screens {
    grid-template-columns: 1fr;
    max-width: 680px;
  }
  .phone {
    width: min(210px, 64vw);
  }
}
@media (max-width: 600px) {
  .desktop {
    aspect-ratio: 4 / 3;
  }
  .source,
  .crumb-parent {
    display: none;
  }
  .sidebar {
    width: 28%;
    min-width: 86px;
    padding: 12px 8px;
  }
  .pane {
    padding: 14px 12px 12px;
  }
}
</style>

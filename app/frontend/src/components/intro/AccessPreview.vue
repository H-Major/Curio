<template>
  <div class="screens mt-9" data-scene>
    <div
      v-for="phone in [false, true]"
      :key="String(phone)"
      class="grid min-w-0 justify-items-center"
    >
      <div v-if="!phone" class="screen desktop" aria-hidden="true">
        <div class="rail">
          <span class="brand" />
          <div class="rail-items">
            <span class="rail-item" />
            <span class="rail-item active" />
            <span class="rail-item short" />
          </div>
          <div class="rail-footer">
            <span class="avatar" />
            <span class="rail-user" />
          </div>
        </div>

        <div class="main">
          <div class="topbar">
            <span class="crumb" />
            <span class="crumb current" />
            <span class="view-pill" />
          </div>

          <div class="panes">
            <div class="pane">
              <span class="device-name">MacBook Pro</span>
              <span class="bubble w-3/5" />
              <div class="lines">
                <span class="line w-11/12" />
                <span class="line w-3/4" />
              </div>
              <span class="result">GET /api/search?q=curio · 200 OK</span>
              <div class="composer">
                <span class="composer-dot" />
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
          <span class="device-name">MacBook Pro</span>
          <span class="bubble w-4/5" />
          <div class="lines">
            <span class="line w-full" />
            <span class="line w-3/4" />
          </div>
          <span class="result">200 OK</span>
          <div class="composer compact">
            <span class="composer-dot" />
            <span class="send" />
          </div>
        </div>
        <span class="home" />
      </div>
    </div>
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
}
@media (prefers-reduced-motion: no-preference) {
  [data-playing] .result,
  [data-playing] .line {
    transform-origin: left;
    animation: sync 0.6s var(--ease-standard) var(--delay, 0s) backwards;
  }
  .phone-body {
    --delay: 1.15s;
  }
}
@keyframes sync {
  from {
    transform: scaleX(0.15);
    opacity: 0.25;
  }
}
.desktop {
  aspect-ratio: 16 / 10;
  border-radius: 14px;
  border: 1px solid color-mix(in srgb, var(--border-default) 90%, transparent);
}
.rail {
  display: flex;
  width: 21%;
  min-width: 0;
  flex-shrink: 0;
  flex-direction: column;
  gap: 18px;
  padding: 14px 10px 12px;
  background: var(--bg-sidebar);
}
.brand {
  width: 46%;
  height: 8px;
  flex-shrink: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-primary) 52%, transparent);
}
.rail-items {
  display: flex;
  flex-shrink: 0;
  flex-direction: column;
  gap: 7px;
}
.rail-item {
  height: 16px;
  flex-shrink: 0;
  border-radius: 5px;
  background: color-mix(in srgb, var(--text-muted) 15%, transparent);
}
.rail-item.short {
  width: 72%;
}
.rail-item.active {
  background: var(--accent-primary-soft);
}
.rail-footer {
  margin-top: auto;
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 7px;
  padding-top: 8px;
}
.avatar {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent-primary) 68%, transparent);
  box-shadow: 0 0 0 2px var(--accent-primary-soft);
}
.rail-user {
  width: 58%;
  height: 5px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 26%, transparent);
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
  width: 34px;
  height: 6px;
  flex-shrink: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 26%, transparent);
}
.crumb.current {
  width: 44px;
  background: color-mix(in srgb, var(--text-primary) 42%, transparent);
}
.view-pill {
  margin-left: auto;
  width: 14px;
  height: 8px;
  flex-shrink: 0;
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
.device-name,
.result {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: clamp(9px, 1.6vw, 12px);
  color: var(--text-primary);
}
.device-name::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--status-success);
}
.result {
  color: var(--status-success);
  font-family: var(--font-mono);
}
.bubble {
  align-self: flex-end;
  height: 18px;
  flex-shrink: 0;
  border-radius: 999px;
  background: var(--bg-user-bubble);
}
.lines {
  display: flex;
  flex-shrink: 0;
  flex-direction: column;
  gap: 8px;
}
.line {
  display: block;
  height: 6px;
  flex-shrink: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-secondary) 24%, transparent);
}
.composer {
  margin-top: auto;
  display: flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  height: 28px;
  padding: 0 6px 0 8px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--border-default) 70%, transparent);
  background: var(--bg-surface);
}
.composer.compact {
  height: 24px;
  padding: 0 5px 0 7px;
}
.composer-dot {
  width: 8px;
  height: 8px;
  flex-shrink: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 28%, transparent);
}
.send {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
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
  flex-shrink: 0;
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
  flex-shrink: 0;
  margin: 0 auto 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-primary) 60%, transparent);
}
@media (max-width: 560px) {
  .screens {
    grid-template-columns: minmax(0, 1fr) 98px;
    gap: 14px;
  }
  .desktop {
    min-height: 200px;
    aspect-ratio: 4 / 3;
  }
  .crumb:not(.current) {
    display: none;
  }
  .topbar {
    height: 26px;
    padding: 0 10px;
  }
  .rail {
    width: 24%;
    gap: 10px;
    padding: 10px 7px 9px;
  }
  .brand {
    height: 7px;
  }
  .rail-items {
    gap: 6px;
  }
  .rail-item {
    height: 13px;
  }
  .avatar {
    width: 13px;
    height: 13px;
  }
  .pane {
    gap: 8px;
    padding: 12px 10px 9px;
  }
  .bubble {
    height: 14px;
  }
  .composer {
    height: 24px;
    padding: 0 5px 0 7px;
  }
  .send {
    width: 14px;
    height: 14px;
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
@media (max-width: 360px) {
  .screens {
    grid-template-columns: 1fr;
    gap: 20px;
  }
  .desktop {
    aspect-ratio: 16 / 10;
  }
  .phone {
    width: 128px;
    border-radius: 24px;
  }
}
</style>

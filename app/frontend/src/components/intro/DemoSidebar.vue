<script setup lang="ts">
import { computed } from 'vue';
import {
  Check,
  ChevronDown,
  Ellipsis,
  FolderCode,
  Monitor,
  PanelLeft,
  PanelLeftClose,
  Plus,
  SquarePen,
} from 'lucide-vue-next';
import AllDevicesIcon from '@/remote/AllDevicesIcon.vue';
import DeviceTitle from '../layout/DeviceTitle.vue';
import ConnectionDot from '@/remote/ConnectionDot.vue';
import StatusLight from '@/remote/StatusLight.vue';
import BrandBadge from '../layout/BrandBadge.vue';
import SidebarAccountMenu from '../layout/SidebarAccountMenu.vue';
import ModelIcon from '../ui/ModelIcon.vue';
import { useDisplayText } from '@/lib/displayText';
import { backend, frontend, projects } from './conversation';
import { activity, type Scene } from './previewTour';

const props = defineProps<{ scene: Scene; mobile?: boolean; host?: string; linux?: boolean }>();
const visibleProjects = computed(() =>
  projects.filter((project) => !props.host || project.host === props.host),
);
const machine = (name: string) => ({
  id: !props.mobile && name === 'MacBook Pro' ? '' : name,
  name,
  light: '已连接' as const,
});
const tr = useDisplayText();
</script>

<template>
  <aside class="rail" :class="{ drawer: mobile, closing: scene.closingDrawer }">
    <div class="row h-12 shrink-0 justify-between px-1.5">
      <template v-if="mobile">
        <span class="row font-medium" data-tour="picker">
          <component :is="scene.filtered ? Monitor : AllDevicesIcon" :size="19" />
          {{ scene.filtered ? 'Linux' : tr('全部设备') }} <ChevronDown :size="15" />
        </span>
        <PanelLeftClose :size="18" />
      </template>
      <template v-else><BrandBadge /><PanelLeft :size="18" /></template>
    </div>
    <div v-if="mobile && scene.menu" class="device-menu">
      <div class="row h-10 px-2" data-tour="all">
        <AllDevicesIcon :size="16" />{{ tr('全部设备')
        }}<Check v-if="!scene.filtered" class="ml-auto" :size="16" />
      </div>
      <div
        v-for="device in ['MacBook Pro', 'Linux']"
        :key="device"
        class="row h-14 px-2"
        :data-tour="device === 'Linux' ? 'linux' : undefined"
      >
        <ConnectionDot state="已连接" /><Monitor :size="16" />
        <div>
          {{ device }}<small class="block text-[var(--text-secondary)]">{{ tr('已连接') }}</small>
        </div>
        <Check v-if="scene.filtered && device === 'Linux'" class="ml-auto" :size="16" />
        <Ellipsis class="ml-auto" :size="16" />
      </div>
    </div>
    <div v-if="!mobile" class="row h-10 shrink-0 px-1.5 font-medium">
      <SquarePen :size="18" />{{ tr('新聊天') }}
    </div>
    <div class="row h-9 shrink-0 px-1.5 text-[var(--text-secondary)]">
      {{ tr('项目') }}<ChevronDown :size="15" /><Plus class="ml-auto" :size="16" />
    </div>
    <div :key="host" class="projects min-h-0 flex-1 overflow-hidden">
      <div v-for="project in visibleProjects" :key="project.name" class="mb-1">
        <div class="row item px-1.5 font-medium">
          <FolderCode class="folder shrink-0" :style="project.color" :size="17" />
          <DeviceTitle
            v-if="!host"
            :title="project.name"
            :machine="machine(project.host)"
          />
          <template v-else>
            <span>{{ project.name }}</span>
            <StatusLight v-if="machine(project.host).id" class="ml-auto" state="已连接" />
          </template>
        </div>
        <div
          v-for="session in project.sessions"
          :key="session.title"
          class="row item rounded-xl pl-4"
          :data-tour="session === backend ? 'source' : session === frontend ? 'client' : undefined"
          :class="{
            'bg-[var(--accent-primary-soft)]': session === (linux ? backend : frontend),
            'bg-[var(--bg-subtle)]': scene.dragging && session === backend,
          }"
        >
          <ModelIcon :model="session.model" :size="18" />
          <span class="truncate">{{ tr(session.title) }}</span>
          <template v-if="session === frontend || session === backend">
            <span
              v-if="activity(scene, project.host).generating"
              class="sidebar-spinner mr-2 ml-auto size-3 shrink-0 text-[var(--text-muted)] motion-safe:animate-spin"
            />
            <span
              v-else-if="activity(scene, project.host).unread_completed"
              class="unread mr-2 ml-auto size-[7px] shrink-0 rounded-full bg-[var(--status-success)]"
            />
          </template>
        </div>
      </div>
      <template v-if="host !== 'MacBook Pro'">
        <div class="row item px-1.5 text-[var(--text-secondary)]">{{ tr('聊天') }}</div>
        <div class="row item px-1.5">
          <ModelIcon model="DeepSeek" :size="18" />
          <DeviceTitle v-if="!host" :title="tr('周报摘要')" :machine="machine('Linux')" />
          <span v-else>{{ tr('周报摘要') }}</span>
        </div>
      </template>
    </div>
    <div class="bottom">
      <span
        v-if="mobile"
        class="row rounded-full bg-[var(--accent-primary)] px-5 text-[var(--accent-primary-foreground)]"
        ><SquarePen :size="19" />{{ tr('新聊天') }}</span
      >
      <SidebarAccountMenu :mobile="!!mobile" />
    </div>
  </aside>
</template>

<style scoped>
.folder {
  color: var(--folder-light);
}
.dark .folder {
  color: var(--folder-dark);
}
.sidebar-spinner {
  background: conic-gradient(color-mix(in srgb, currentColor 25%, transparent), currentColor);
  mask-image: radial-gradient(closest-side, transparent 65%, black 80% 90%, transparent);
}
.rail {
  width: 256px;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  padding-inline: 14px;
  background: var(--bg-sidebar);
  font-size: 14px;
}
.row,
.bottom {
  display: flex;
  align-items: center;
  gap: 8px;
}
.item {
  height: 32px;
}
.bottom {
  flex-shrink: 0;
  padding-block: 8px;
}
.drawer {
  position: absolute;
  z-index: 2;
  inset: 0 auto 0 0;
  width: 84%;
  box-shadow: 100px 0 0 rgb(0 0 0 / 55%);
  font-size: 16px;
}
.drawer .item {
  height: 40px;
}
.drawer .bottom {
  justify-content: space-between;
  padding: 16px 6px;
}
.drawer .bottom > * {
  height: 48px;
}
.drawer :deep(.sidebar-settings) {
  flex: none;
  width: 48px;
  justify-content: center;
  padding: 0;
  border-radius: 50%;
  background: var(--bg-surface);
}
.device-menu {
  position: absolute;
  z-index: 1;
  inset: 48px 12px auto;
  border-radius: 16px;
  padding: 8px;
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  box-shadow: var(--shadow-popover);
}
@media (prefers-reduced-motion: no-preference) {
  .drawer {
    animation: slide-in var(--drawer-slide, 240ms) ease-out;
  }
  .drawer.closing {
    animation: slide-out var(--drawer-slide, 240ms) ease-in-out forwards;
  }
  .projects,
  .device-menu {
    animation: reveal var(--drawer-reveal, 160ms) ease-out;
  }
}
@keyframes slide-in {
  from {
    transform: translateX(-100%);
  }
}
@keyframes slide-out {
  to {
    transform: translateX(-100%);
    box-shadow: 0 0 0 transparent;
  }
}
@keyframes reveal {
  from {
    opacity: 0;
    transform: translateY(-5px);
  }
}
</style>

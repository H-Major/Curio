<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import {
  ArrowUp,
  Copy,
  Ellipsis,
  FolderCode,
  Layers,
  LoaderCircle,
  Menu,
  MessagesSquare,
  Mic,
  Monitor,
  PanelRight,
  Plus,
  X,
} from 'lucide-vue-next';
import StatusLight from '@/remote/StatusLight.vue';
import DemoSidebar from './DemoSidebar.vue';
import ModelIcon from '../ui/ModelIcon.vue';
import SessionNote from '../workspace/SessionNote.vue';
import { effortLabel } from '@/lib/effortOrder';
import { useDisplayText } from '@/lib/displayText';
import { sharedSessionMessage } from '@/lib/sessionMessages';
import {
  frontend,
  backend,
  exchange,
  pagination,
  requests,
  uiProject,
  apiProject,
} from './conversation';
import { activity, type Scene } from './previewTour';
import DemoRightSidebar from './DemoRightSidebar.vue';

const props = defineProps<{ scene: Scene; mobile?: boolean; host?: string; paging?: boolean }>();
const tr = useDisplayText();
const host = computed(() => (props.mobile && props.scene.filtered ? 'Linux' : props.host));
const linux = computed(() =>
  props.host === undefined ? props.scene.linux : props.host === 'Linux',
);
const story = props.paging ? pagination : { frontend, backend, exchange };
const topic = computed(() => (linux.value ? story.backend : story.frontend));
const backendLabel = computed(() => ({
  name: tr(backend.title),
  remote_device: 'Linux',
  project: apiProject.name,
  model: { native_id: backend.model },
}));
const sharedSession = computed(() => sharedSessionMessage([backendLabel.value]));

const messages = ref<HTMLElement>();
const notes = computed(() => {
  if (!props.scene.sent) return [];
  const peer = linux.value
    ? {
        name: tr(frontend.title),
        remote_device: 'MacBook Pro',
        project: uiProject.name,
        model: { native_id: frontend.model },
      }
    : backendLabel.value;
  const reply = props.scene.replied ? tr(story.exchange[1]) : props.scene.replyDraft;
  const contents = [tr(story.exchange[0])];
  if (reply) contents.push(reply);
  return contents.map((content, i) => ({
    direction: (i === 0) !== linux.value ? ('sent' as const) : ('received' as const),
    ...peer,
    content,
    references: [],
  }));
});
function showLatest() {
  const feed = messages.value;
  if (feed) feed.scrollTop = feed.scrollHeight;
}
onMounted(showLatest);
watch([() => props.scene, linux], showLatest, { deep: true, flush: 'post' });
</script>

<template>
  <div class="workspace flex min-h-0 flex-1 flex-col text-base" :class="{ mobile }">
    <div v-if="!mobile" class="hosts">
      <span data-tour="all" :class="{ selected: !host }"
        ><Layers :size="15" />{{ tr('全部设备') }}</span
      >
      <span data-tour="mac" :class="{ selected: host === 'MacBook Pro' }"
        ><Monitor :size="15" />{{ tr('本机') }} · MacBook Pro<StatusLight
          state="已连接"
          :activity="activity(scene, 'MacBook Pro')"
      /></span>
      <span data-tour="linux" :class="{ selected: host === 'Linux' }"
        >Linux<StatusLight state="已连接" :activity="activity(scene, 'Linux')"
      /></span>
      <Plus :size="17" />
    </div>
    <div class="relative flex min-h-0 flex-1">
      <DemoSidebar
        v-if="!mobile || scene.drawer"
        :scene="scene"
        :mobile="mobile"
        :host="host"
        :linux="linux"
      />
      <div class="pane flex min-w-0 flex-1 flex-col">
        <div class="row h-13 shrink-0 px-5 font-medium">
          <Menu v-if="mobile" data-tour="drawer" :size="18" />
          <span class="truncate">{{ tr(topic.title) }}</span>
          <PanelRight v-if="!$slots.tools" class="ml-auto shrink-0" data-tour="tools" :size="19" />
        </div>
        <div
          ref="messages"
          :key="topic.title"
          class="feed min-h-0 flex-1 overflow-hidden px-5 pt-3 pb-2 leading-relaxed"
        >
          <template v-if="!paging || !scene.asked || linux">
            <p class="question">{{ tr(topic.question) }}</p>
            <p>{{ tr(topic.answer) }}</p>
            <div class="row mt-2 mb-4 text-[var(--text-muted)]">
              <Copy :size="15" /><Ellipsis :size="17" />
            </div>
          </template>
          <template v-if="scene.asked && !linux">
            <SessionNote
              v-if="sharedSession"
              :message="sharedSession"
              :style="apiProject.color"
              class="ml-auto mb-1.5 w-fit"
            />
            <p class="question">{{ tr(story.frontend.followUp) }}</p>
            <p v-if="scene.acknowledgment">{{ scene.acknowledgment }}</p>
          </template>
          <template v-for="note in notes" :key="note.direction">
            <SessionNote :message="note" :style="linux ? uiProject.color : apiProject.color" />
            <template v-if="linux && note.direction === 'received' && scene.check">
              <p class="my-3">{{ scene.check }}</p>
              <div v-if="scene.requestCount" class="requests">
                <div
                  v-for="(request, index) in requests.slice(0, scene.requestCount)"
                  :key="request.path"
                  class="row"
                >
                  <code>GET {{ request.path }}</code>
                  <LoaderCircle
                    v-if="scene.pending && index === scene.requestCount - 1"
                    class="ml-auto motion-safe:animate-spin"
                    :size="15"
                  />
                  <span
                    v-else
                    class="ml-auto font-medium"
                    :class="
                      request.status === 200
                        ? 'text-[var(--status-success)]'
                        : 'text-[var(--status-danger)]'
                    "
                    >{{ request.status }}</span
                  >
                </div>
              </div>
            </template>
          </template>
          <p v-if="scene.result && !linux" class="mt-3">{{ scene.result }}</p>
        </div>
        <div class="mx-4 mb-3 shrink-0">
          <div class="row mb-2 text-xs text-[var(--text-secondary)]">
            <FolderCode :size="14" />{{ linux ? apiProject.name : uiProject.name }}
            <span v-if="!host" class="ml-auto">{{ linux ? 'Linux' : 'MacBook Pro' }}</span>
          </div>
          <div
            data-tour="drop"
            class="composer-surface relative @container"
            :class="{ dropping: !mobile && scene.hovering }"
          >
            <span
              v-if="!mobile && scene.reference"
              :style="apiProject.color"
              class="reference mb-2 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs"
            >
              <ModelIcon :model="backendLabel.model" :size="14" />{{ backendLabel.name }}
              <Monitor :size="13" />{{ backendLabel.remote_device }}<X :size="13" />
            </span>
            <span
              v-if="!mobile && scene.hovering"
              class="absolute inset-0 z-1 grid place-items-center rounded-[inherit] bg-[var(--bg-surface)] text-sm text-[var(--accent-primary)]"
              >{{ tr('松开引用会话') }}</span
            >
            <div class="row compose-row px-1 py-1">
              <MessagesSquare :size="19" class="shrink-0" />
              <Plus :size="20" class="shrink-0" />
              <span v-if="!mobile && scene.draft" class="draft flex-1 text-sm">{{
                scene.draft
              }}</span>
              <span v-else class="flex-1 truncate text-[var(--text-muted)]">{{
                tr('输入你的问题…')
              }}</span>
              <span
                class="flex shrink-0 items-center rounded-full text-sm text-[var(--text-muted)]"
                :class="mobile ? 'h-9 gap-1 px-1' : 'h-8 gap-1.5 bg-[var(--bg-subtle)] px-3'"
              >
                <ModelIcon :model="topic.model" :size="mobile ? 19 : 16" />
                {{ effortLabel(topic.effort) }}
              </span>
              <ArrowUp
                v-if="!mobile && scene.draft"
                data-tour="send"
                class="size-8 shrink-0 rounded-full bg-white p-1.5 text-black"
              />
              <Mic v-else :size="19" />
            </div>
          </div>
        </div>
      </div>
      <slot name="tools" />
      <DemoRightSidebar v-if="!mobile && scene.files" :test-file="scene.testFile" />
    </div>
  </div>
</template>

<style scoped>
.row,
.hosts,
.hosts > span {
  display: flex;
  align-items: center;
  gap: 10px;
}
.hosts {
  height: 36px;
  flex: none;
  gap: 4px;
  padding-inline: 8px;
  background: var(--bg-sidebar);
  border-bottom: 1px solid var(--border-default);
}
.hosts > span {
  height: 28px;
  font-size: 13px;
  gap: 6px;
  padding-inline: 12px;
  border-radius: 8px;
  white-space: nowrap;
  transition: background-color 180ms;
}
.hosts .selected {
  background: var(--bg-canvas);
  box-shadow: 0 0 0 1px var(--border-default);
}
.reference,
.feed :deep([data-session-note]) {
  --project-fill: color-mix(in srgb, var(--folder-light) 10%, var(--bg-surface));
}
.dark .reference,
.dark .feed :deep([data-session-note]) {
  --project-fill: color-mix(in srgb, var(--folder-dark) 16%, var(--bg-surface));
}
.reference,
.feed :deep([data-session-note='shared'] > span),
.feed :deep(.session-note > span:first-child) {
  width: fit-content;
  max-width: 100%;
  border-radius: 10px;
  padding: 6px 10px;
  background: var(--project-fill);
}
.feed :deep(.session-note) {
  padding: 0;
  background: none;
  border: 0;
}
.feed :deep(.session-tag .identity) {
  padding: 0;
  background: none;
}
.feed :deep([data-session-note='received'] > span:first-child) {
  margin-left: auto;
}
@container (width < 455px) {
  .compose-row:has(.draft) {
    flex-wrap: wrap;
  }
  .draft {
    order: -1;
    flex-basis: 100%;
  }
  .draft + span {
    margin-left: auto;
  }
}
.dropping {
  box-shadow: 0 0 0 1px var(--accent-primary);
}
.question {
  margin: 0 0 16px auto;
  max-width: 85%;
  width: fit-content;
  padding: 9px 16px;
  border-radius: 22px;
  background: var(--bg-user-bubble);
}
.requests {
  max-width: 380px;
  margin-block: 12px 16px;
  padding: 6px 14px;
  border-radius: 12px;
  background: var(--bg-subtle);
  font: 13px/2.2 var(--font-mono);
}
.feed {
  overflow-wrap: anywhere;
}
.feed :deep(.break-all) {
  word-break: normal;
}
@media (prefers-reduced-motion: no-preference) {
  .requests .row,
  .feed > :deep(button),
  .question {
    animation: arrive 0.28s ease-out;
  }
}
@keyframes arrive {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
}
</style>

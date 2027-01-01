<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import {
  ArrowUp,
  Copy,
  Ellipsis,
  FolderCode,
  LoaderCircle,
  Menu,
  MessagesSquare,
  Mic,
  Monitor,
  PanelRight,
  Plus,
  X,
} from 'lucide-vue-next';
import AllDevicesIcon from '@/remote/AllDevicesIcon.vue';
import StatusLight from '@/remote/StatusLight.vue';
import DemoSidebar from './DemoSidebar.vue';
import ModelIcon from '../ui/ModelIcon.vue';
import ComposerContext from '../workspace/ComposerContext.vue';
import SessionNote from '../workspace/SessionNote.vue';
import { effortLabel } from '@/lib/effortOrder';
import { useDisplayText } from '@/lib/displayText';
import type { SessionLabel, SessionMessage } from '@/types/api';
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
const project = computed(() => (linux.value ? apiProject : uiProject));
const story = props.paging ? pagination : { frontend, backend, exchange };
const topic = computed(() => (linux.value ? story.backend : story.frontend));
function sessionLabel(chat: { title: string; model: string }, project: typeof apiProject) {
  return {
    name: tr(chat.title),
    remote_device: project.host,
    project: project.name,
    icon_color: project.icon_color,
    model: { native_id: chat.model },
  };
}
const backendLabel = computed(() => sessionLabel(story.backend, apiProject));
const sharedSession = computed(() => sharedSessionMessage([backendLabel.value]));

const docsLabel = computed(() => ({
  ...sessionLabel(pagination.documentation, apiProject),
  remote_device: undefined,
}));
const docsReference = computed(() =>
  props.paging && linux.value ? sharedSessionMessage([docsLabel.value]) : undefined,
);
const messages = ref<HTMLElement>();
const notes = computed(() => {
  if (!props.scene.sent) return [];
  const peer = linux.value ? sessionLabel(story.frontend, uiProject) : backendLabel.value;
  const note = (label: SessionLabel, direction: 'sent' | 'received', text: string): SessionMessage =>
    ({ ...label, direction, content: tr(text), references: [] });
  const [question, reply] = story.exchange;
  const items = [note(peer, linux.value ? 'received' : 'sent', question)];
  if (props.paging && linux.value) {
    if (props.scene.reviewSent) items.push(note(docsLabel.value, 'sent', pagination.review[0]));
    if (props.scene.reviewReceived) items.push(note(docsLabel.value, 'received', pagination.review[1]));
  }
  if (props.scene.replied) items.push(note(peer, linux.value ? 'sent' : 'received', reply));
  return items;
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
        ><AllDevicesIcon :size="15" />{{ tr('全部设备') }}</span
      >
      <span data-tour="mac" :class="{ selected: host === 'MacBook Pro' }"
        ><Monitor :size="15" />{{ tr('本机') }} · MacBook Pro<StatusLight
          v-if="host === 'Linux'"
          :activity="activity(scene, 'MacBook Pro')"
          :task-label="tr('有未读回答')"
          hide-generating
      /></span>
      <span data-tour="linux" :class="{ selected: host === 'Linux' }"
        >Linux<StatusLight
          state="已连接"
          :activity="host === 'MacBook Pro' ? activity(scene, 'Linux') : undefined"
          :task-label="tr('有未读回答')"
          hide-generating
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
            <SessionNote v-if="docsReference" :message="docsReference" class="question">
              <span class="mt-1 block">{{ tr(topic.question) }}</span>
            </SessionNote>
            <p v-else class="question">{{ tr(topic.question) }}</p>
            <p>{{ tr(topic.answer) }}</p>
            <div class="row mt-2 mb-4 text-[var(--text-muted)]">
              <Copy :size="15" /><Ellipsis :size="17" />
            </div>
          </template>
          <template v-if="scene.asked && !linux">
            <SessionNote v-if="sharedSession" :message="sharedSession" class="question">
              <span class="mt-1 block whitespace-pre-wrap break-words">{{
                tr(story.frontend.followUp)
              }}</span>
            </SessionNote>
            <p v-if="scene.acknowledgment" class="answer">{{ scene.acknowledgment }}</p>
          </template>
          <template v-for="note in notes" :key="note.name + note.direction">
            <SessionNote :message="note" />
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
          <p v-if="scene.result && !linux" class="answer mt-3">{{ scene.result }}</p>
        </div>
        <div class="mx-4 mb-3 shrink-0">
          <ComposerContext class="mb-2" :device-name="host ? undefined : project.host">
            <span class="flex max-w-full items-center gap-1.5">
              <FolderCode :size="14" class="shrink-0" aria-hidden="true" />
              <bdi class="truncate">{{ project.name }}</bdi>
            </span>
          </ComposerContext>
          <div data-tour="drop" class="composer-surface relative @container">
            <span
              v-if="!mobile && scene.reference"
              :style="apiProject.color"
              class="reference mb-2 inline-flex max-w-full items-center gap-1.5 rounded-full pl-2.5 text-xs text-[var(--text-primary)]"
            >
              <ModelIcon :model="backendLabel.model" :size="14" />
              <span class="truncate">{{ backendLabel.name }}</span>
              <span class="inline-flex shrink-0 items-center gap-1 text-[var(--text-secondary)]">
                <Monitor :size="13" />{{ backendLabel.remote_device }}
              </span>
              <span class="grid size-[26px] shrink-0 place-items-center"><X :size="15" /></span>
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
.reference {
  background: color-mix(in srgb, var(--folder-light) 10%, var(--bg-surface));
}
.dark .reference {
  background: color-mix(in srgb, var(--folder-dark) 16%, var(--bg-surface));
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
@media (prefers-reduced-motion: no-preference) {
  .requests .row,
  .requests .row > span {
    animation: arrive 0.46s ease-out;
  }
  .answer,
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

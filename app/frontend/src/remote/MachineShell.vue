<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  provide,
  ref,
  shallowRef,
  watch,
} from 'vue';
import { CHATS } from '@/engine/catalog';
import { useWorkspaceViewport } from '@/composables/useSidebarLayout';
import { platformName } from '@/lib/platformName';
import { Monitor, Plus, X, Check, Ellipsis, LogOut, ArrowRight } from 'lucide-vue-next';
import AllDevicesIcon from './AllDevicesIcon.vue';
import { deviceDirectory, taskSignal } from './deviceDirectory';
import StatusLight from './StatusLight.vue';
import { useRunStore } from '@/stores/run';
import ConnectionDot from './ConnectionDot.vue';
import OfflineNotice from './OfflineNotice.vue';
import { type ConnectionLight, controlsKey, layerKey, type Controls } from './controller';
import { version, type Machine, type Login, type Link, idPath, reason } from './protocol';
import { useMachines, type Tab } from './connection';
import WorkspaceHost from './WorkspaceHost.vue';
import { generateUuid } from '@/lib/utils';
import { useRouter } from 'vue-router';
import { useProjectStore } from '@/stores/project';
import { APP_VERSION } from '@/lib/appVersion';

const props = defineProps<{ portal?: { base: string; login: Login } }>();
const emit = defineEmits<{ exit: [] }>();
const viewport = useWorkspaceViewport();
// The native iOS host keeps the picker in the sidebar at every width.
const isMobile = computed(
  () => viewport.isMobile.value || document.documentElement.hasAttribute('data-curio-ios'),
);
const {
  gate,
  tabs,
  usage,
  activate,
  allDevices,
  setAllDevices,
  current,
  machines,
  node,
  open,
  close,
  warning,
  stop,
  rename,
  move,
  action,
  state,
} = useMachines(props.portal, () => emit('exit'), !isMobile.value);
const overlay = document.createElement('div');
const overlayHost = ref<HTMLElement>();
const strip = ref<HTMLElement>();
const picker = ref<{ top: number; left: number }>();
const drawer = shallowRef<() => void>();
const anchor = shallowRef<HTMLElement>();
const detail = shallowRef<Tab>();
const settingsRequest = shallowRef<{ page: 'public' }>();
const username = computed(() => state.value?.account?.username ?? props.portal?.login.username);
const busy = ref(false);
const notice = ref('');
const alias = ref('');
const name = ref('');
const dragging = shallowRef<Tab>();
const extra = ref(false);
const active = computed(() => tabs.find((t) => t.id === current.value));
const multi = computed(() => tabs.length + (props.portal ? 0 : 1) > 1);
const bar = computed(() => !isMobile.value && multi.value);
const all = computed(() => multi.value && allDevices.value);
const creating = ref<'chat' | 'project'>();
const localRuns = props.portal ? undefined : useRunStore();
const directory = deviceDirectory(
  all,
  computed(() => [
    ...(!props.portal
      ? [
          {
            id: '',
            name: state.value?.name || '本机',
            light: '已连接' as const,
            activity: localRuns?.machineActivity,
          },
        ]
      : []),
    ...tabs.map((t) => ({
      id: t.id,
      name: t.alias || t.name,
      light: light(t),
      activity: t.activity.value,
      legacy: t.renderer === 'host',
    })),
  ]),
  current,
  activate,
  (event, kind) => {
    menu(event);
    creating.value = kind;
  },
);
function selectAll() {
  dismiss();
  setAllDevices(true);
  if (active.value?.renderer === 'host' || (!active.value?.endpoint && current.value)) {
    const available = directory.owners.value.find((o) => directory.valid(o));
    if (available) activate(available.machine.id);
  }
}
function single(id: string) {
  if (multi.value) setAllDevices(false);
  activate(id);
}
function createOn(id: string) {
  const owner = directory.owners.value.find((o) => o.machine.id === id);
  const action = creating.value;
  if (!owner || !action) return;
  dismiss();
  directory.run(owner, (s) =>
    action === 'project' ? s.actions.project('create') : s.createTree(CHATS),
  );
}
const pending = shallowRef<Tab>();
let pendingAddition = false;
const adding = ref(false);
const candidates = computed(() =>
  isMobile.value
    ? machines.value.filter((m) => !tabs.some((t) => t.id === m.machine_id))
    : machines.value,
);
watch(isMobile, dismiss);
watch(() => node?.upgrade?.request.value, (request) => {
  if (request?.cancel && (picker.value || detail.value)) dismiss();
});
watch(
  () => {
    const tab = pending.value;
    if (!tab) return;
    if (!tabs.includes(tab)) return 'closed';
    if (tab.endpoint?.available.value) return 'ready';
    if (tab.error || tab.link?.state === 'incompatible' || tab.link?.state === 'offline')
      return 'failed';
  },
  (result) => {
    const tab = pending.value;
    if (!tab || !result) return;
    pending.value = undefined;
    if (result === 'ready') {
      if (pendingAddition && all.value) dismiss();
      else switchTo(tab);
    }
    if (result === 'closed') notice.value = '无法连接到「' + tab.name + '」。';
  },
);
function switchTo(tab: Tab) {
  dismiss();
  drawer.value?.();
  single(tab.id);
}
function selectTab(tab: Tab) {
  if (tab === active.value || tab.endpoint) return switchTo(tab);
  pendingAddition = false;
  pending.value = tab;
  if (tab.error || tab.link?.state === 'offline') void action(tab, 'reconnect');
}
function pickerOpen(button: HTMLElement | undefined) {
  return !!picker.value && !!button && anchor.value === button;
}
function menu(event: Pick<MouseEvent, 'currentTarget'>, closeDrawer?: () => void) {
  if (picker.value) {
    dismiss();
    return;
  }
  adding.value = false;
  anchor.value = event.currentTarget as HTMLElement;
  drawer.value = closeDrawer;
  const box = anchor.value.getBoundingClientRect();
  picker.value = {
    top: Math.max(8, Math.min(box.bottom + 5, window.innerHeight - 160)),
    left: isMobile.value ? 8 : Math.max(8, Math.min(box.left - 18, window.innerWidth - 286)),
  };
  notice.value = '';
  node?.checkSignal?.(() => !!picker.value);
  if (!props.portal && !gate.value) void node?.refresh().catch(() => {});
  nextTick(() =>
    document.querySelector<HTMLElement>('.machine-menu button:not(:disabled)')?.focus(),
  );
}
function dismiss() {
  pending.value = undefined;
  creating.value = undefined;
  if (picker.value) anchor.value?.focus();
  detail.value = undefined;
  picker.value = undefined;
  notice.value = '';
}
function configure() {
  choose();
  settingsRequest.value = { page: 'public' };
}
function choose(machine?: Machine) {
  if (machine && tabs.length === 5 && !tabs.some((t) => t.id === machine.machine_id)) {
    extra.value = true;
    setTimeout(() => (extra.value = false), 5500);
  }
  const addingNew = machine && !tabs.some((t) => t.id === machine.machine_id);
  if (addingNew && allDevices.value && (tabs.length || !props.portal) && !isMobile.value) {
    dismiss();
    open(machine, false);
    return;
  }
  // Keep the visible workspace until the new host has authorized its workspace.
  if (machine && isMobile.value && picker.value) {
    pendingAddition = true;
    pending.value = open(machine, false);
    return;
  }
  dismiss();
  drawer.value?.();
  if (machine) {
    if (!addingNew && multi.value) setAllDevices(false);
    open(machine);
  } else single('');
}
function manage(tab: Tab) {
  dismiss();
  alias.value = tab.alias ?? '';
  name.value = tab.name;
  detail.value = tab;
}
const router = props.portal ? undefined : useRouter();
const localProjects = props.portal ? undefined : useProjectStore();
function jump(library: string, treeId: string, branchId: string) {
  if (localProjects?.libraryId === library) {
    activate('');
    void router?.push({ name: 'branch', params: { treeId, branchId } });
    return true;
  }
  const dest = tabs.find((t) => t.endpoint?.library === library && t.endpoint.available.value);
  if (!dest?.handle?.jump) return false;
  dismiss();
  drawer.value?.();
  activate(dest.id);
  dest.handle.jump(treeId, branchId);
  return true;
}
function projectColor(library: string, project: string) {
  if (localProjects?.libraryId === library)
    return localProjects.projects.find((p) => p.id === project)?.icon_color ?? undefined;
  return tabs.find((t) => t.endpoint?.library === library)?.handle?.projectColor?.(project);
}
function connected() {
  const devices = tabs.flatMap((t) =>
    t.endpoint?.available.value && t.info?.features?.includes('session_channel_v1')
      ? [{ machine: t.id, library: t.endpoint.library }]
      : [],
  );
  if (localProjects?.libraryId && state.value?.machine_id) {
    devices.push({ library: localProjects.libraryId, machine: state.value.machine_id });
  }
  return devices;
}
const controls: Controls = {
  directory,
  machineId: '',
  connected,
  projectColor,
  jump,
  node,
  pickerOpen,
  picker: menu,
  name: () => state.value?.name || '本机',
  localActive: () => !current.value,
  settingsRequest,
};
function target(tab: Tab): Controls {
  return {
    ...(tab.renderer !== 'host' && { directory, machineId: tab.id }),
    pickerOpen,
    picker: menu,
    jump,
    connected,
    projectColor,
    watchConnection: (update, location) =>
      watch(
        () => (location === 'project' && isMobile.value && !multi.value ? undefined : light(tab)),
        update,
        { immediate: true },
      ),
    close: () => close(tab),
    name: () => tab.alias || tab.name,
    manage: () => manage(tab),
    offline: () => tab.link?.state === 'offline',
  };
}
provide(controlsKey, controls);
provide(layerKey, overlay);
const modes = { relay: '加密中转', lan: '局域网直连', p2p: '公网直连' };
const labels = {
  connecting: '连接中',
  reconnecting: '正在恢复',
  waiting: '等待中转名额',
  offline: '离线',
  incompatible: '版本不兼容',
  ready: '已连接',
  closed: '已断开',
} as const;
function light(tab: Tab): ConnectionLight {
  if (tab.error && tab.link?.state !== 'offline') return '连接失败';
  const phase = tab.link?.state;
  if (!phase) return '连接中';
  if (phase === 'closed') return '未连接';
  if (phase === 'offline' && tab.recovering) return '正在恢复';
  if (phase === 'ready' && !tab.endpoint?.available.value) return '连接中';
  return labels[phase];
}
function status(link?: Link, { hideRelayMode = false } = {}) {
  if (!link) return '连接中';
  if (link.state === 'ready' && link.mode) {
    const latency = link.rtt_ms == null ? '' : Math.round(link.rtt_ms) + ' ms';
    if (hideRelayMode && link.mode === 'relay') return latency;
    return modes[link.mode] + (latency ? ' · ' + latency : '');
  }
  return (labels[link.state] ?? '连接中') + (link.position ? ' · 第 ' + link.position + ' 位' : '');
}
function drop(at: number) {
  if (dragging.value) {
    move(dragging.value, at);
    dragging.value = undefined;
  }
}
function key(e: KeyboardEvent) {
  if (e.defaultPrevented || e.isComposing) return;
  if (e.key === 'Escape' && (detail.value || picker.value)) {
    e.preventDefault();
    dismiss();
    return;
  }
  if (!bar.value) return;
  const items = props.portal ? tabs.map((t) => t.id) : ['', ...tabs.map((t) => t.id)];
  items.unshift('@all');
  const i = items.indexOf(all.value ? '@all' : current.value);
  let at = -1;
  if (document.documentElement.hasAttribute('data-curio-desktop') && (e.ctrlKey || e.metaKey)) {
    if (/^[1-9]$/.test(e.key)) at = Number(e.key);
    if (e.key === 'Tab') at = (i + (e.shiftKey ? -1 : 1) + items.length) % items.length;
  } else if (strip.value?.contains(e.target as Node)) {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      const offset = e.key === 'ArrowRight' ? 1 : -1;
      if (e.shiftKey && !all.value && active.value) {
        move(active.value, tabs.indexOf(active.value) + offset);
        e.preventDefault();
        return;
      }
      at = (i + offset + items.length) % items.length;
    }
    if (e.key === 'Home') at = 0;
    if (e.key === 'End') at = items.length - 1;
  }
  if (at < 0 || at >= items.length) return;
  e.preventDefault();
  if (at === 0) selectAll();
  else single(items[at]!);
  nextTick(() => strip.value?.querySelector<HTMLElement>('[aria-selected=true]')?.focus());
}
watch([current, all], () =>
  nextTick(() =>
    strip.value
      ?.querySelector<HTMLElement>('[aria-selected=true]')
      ?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' }),
  ),
);
watch(
  () => tabs.length,
  () => {
    if (detail.value && !tabs.includes(detail.value)) dismiss();
  },
);
onMounted(() => {
  overlayHost.value?.append(overlay);
  window.addEventListener('keydown', key);
});
onBeforeUnmount(() => {
  overlay.remove();
  window.removeEventListener('keydown', key);
});
async function exit() {
  const g = gate.value;
  if (!g || busy.value) return;
  busy.value = true;
  try {
    await g.call('/session', 'DELETE');
    stop(true);
    emit('exit');
  } catch (e) {
    notice.value = reason(e);
  } finally {
    busy.value = false;
  }
}
async function host(tab: Tab, op: 'rename' | 'disable_inbound' | 'logout' | 'shutdown') {
  const link = tab.link,
    info = tab.info,
    g = gate.value;
  if (!link || !info || !g || busy.value) return;
  const title = {
    rename: '改名',
    disable_inbound: '关闭远程接入',
    logout: '退出中转账号',
    shutdown: '停止服务',
  };
  if (
    op !== 'rename' &&
    !window.confirm(
      '确定在「' +
        tab.name +
        '」' +
        title[op] +
        '？这将立即断开连接。' +
        (op === 'shutdown' ? '正在运行的任务也将停止。' : ''),
    )
  )
    return;
  busy.value = true;
  try {
    const path = '/links/' + idPath(link.link_id) + '/host';
    const headers = { 'If-Match': '"' + info.management_revision + '"' };
    if (op === 'rename') {
      const update = await g.call<{ machine: Machine; management_revision: number }>(
        path,
        'PATCH',
        { name: name.value.trim() },
        headers,
      );
      if (tab.link?.link_id !== link.link_id || update.machine?.machine_id !== tab.id) return;
      tab.info = { ...info, ...update };
      tab.name = update.machine.name;
    } else {
      await g.call(
        path + '/actions',
        'POST',
        { action: op, confirmed: true },
        { ...headers, 'Idempotency-Key': generateUuid() },
      );
      close(tab, true);
    }
    dismiss();
  } catch (e) {
    notice.value = op === 'rename' ? reason(e) : '操作结果尚未确认，请先核对目标电脑状态。';
  } finally {
    busy.value = false;
  }
}
async function browser(tab: Tab) {
  if (!tab.link || !state.value) return;
  const desktop = document.documentElement.hasAttribute('data-curio-desktop');
  const page = desktop ? null : window.open('about:blank', '_blank');
  if (page) page.opener = null;
  try {
    const data = await gate.value?.call<{ url: string }>(
      '/links/' + idPath(tab.link.link_id) + '/browser',
      'POST',
      {},
    );
    if (!data || (!page && !desktop)) throw Error();
    const url = new URL(data.url);
    if (
      url.protocol !== 'https:' ||
      url.origin !== new URL(state.value.origin).origin ||
      url.pathname !== '/connect' ||
      url.search ||
      url.username ||
      url.password ||
      !/^#handoff=[A-Za-z0-9_-]+$/.test(url.hash)
    )
      throw Error();
    if (page) page.location.replace(url.href);
    else {
      const a = document.createElement('a');
      a.rel = 'noopener noreferrer';
      a.target = '_blank';
      a.href = url.href;
      // The desktop handoff only accepts the active, validated login destination.
      a.hidden = true;
      a.dataset.curioLogin = '';
      document.body.prepend(a);
      a.click();
      window.setTimeout(() => a.remove(), 1500);
    }
  } catch {
    page?.close();
    tab.error = '无法打开浏览器，请检查站点、证书信任和弹窗权限。';
  }
}
let longPress: number | undefined;
function hold(e: PointerEvent, t: Tab) {
  if (e.pointerType === 'touch')
    longPress = window.setTimeout(() => {
      if (tabs.includes(t)) manage(t);
    }, 550);
}
function end() {
  clearTimeout(longPress);
}
onBeforeUnmount(end);
</script>
<template>
  <div class="machine-shell" :class="{ multi: bar }">
    <nav v-if="bar" ref="strip" class="machine-strip" role="tablist" aria-label="机器标签">
      <button
        type="button"
        role="tab"
        class="machine-tab"
        :aria-selected="all"
        :aria-controls="current ? 'machine-' + current : 'machine-local'"
        :tabindex="all ? 0 : -1"
        @click="selectAll"
      >
        <AllDevicesIcon :size="15" />全部设备
      </button>
      <button
        v-if="!portal"
        type="button"
        role="tab"
        class="machine-tab"
        :aria-selected="!current && !all"
        :tabindex="!current && !all ? 0 : -1"
        aria-controls="machine-local"
        :title="state?.name || '本机'"
        @click="single('')"
      >
        <Monitor :size="15" />
        <span class="max-w-44 truncate">{{ state?.name ? `本机 · ${state.name}` : '本机' }}</span>
        <StatusLight
          v-if="!all && current"
          :activity="localRuns?.machineActivity"
          hide-generating
        />
      </button>
      <div
        v-for="(t, i) in tabs"
        :key="t.id"
        class="machine-unit"
        :class="{ selected: !all && t === active }"
        draggable="true"
        @dragstart="dragging = t"
        @dragend="dragging = undefined"
        @dragover.prevent
        @drop.prevent="drop(i)"
        @contextmenu.prevent="manage(t)"
        @pointerdown="hold($event, t)"
        @pointerup="end"
        @pointermove="end"
        @pointercancel="end"
      >
        <button
          type="button"
          role="tab"
          :aria-selected="!all && t === active"
          :tabindex="!all && t === active ? 0 : -1"
          :aria-controls="'machine-' + t.id"
          :title="t.name + ' · ' + status(t.link)"
          class="machine-tab"
          @click="single(t.id)"
        >
          <span class="max-w-44 truncate">{{ t.alias || t.name }}</span>
          <StatusLight
            :state="light(t)"
            :activity="all || t === active ? undefined : t.activity.value"
            hide-generating
          />
        </button>
        <button class="tab-close" type="button" :aria-label="'关闭 ' + t.name" @click="close(t)">
          <X :size="14" />
        </button>
      </div>
      <button class="add" type="button" aria-label="添加电脑" @click="menu($event)">
        <Plus :size="17" />
      </button>
    </nav>
    <div
      v-if="!portal"
      v-show="!current"
      id="machine-local"
      ref="overlayHost"
      class="frame"
      :role="bar ? 'tabpanel' : undefined"
      :inert="!!current"
    >
      <slot />
    </div>
    <section v-else-if="!tabs.length" class="frame grid place-content-center">
      <div
        class="w-[min(90vw,420px)] rounded-2xl border border-[var(--border-default)] bg-[var(--bg-sidebar)] p-5 shadow-sm"
      >
        <div class="mb-4 flex items-center justify-between">
          <h1 class="text-lg font-semibold">我的在线电脑</h1>
          <button class="flex items-center gap-1 text-xs" @click="exit">
            <LogOut :size="14" />退出远程
          </button>
        </div>
        <p v-if="username" class="mb-2 break-all text-sm text-[var(--text-secondary)]">
          {{ username }}
        </p>
        <button v-for="m in machines" :key="m.machine_id" class="pick" @click="choose(m)">
          <Monitor :size="17" />{{ m.name }}<small>{{ platformName(m.platform) }}</small
          ><ArrowRight class="ml-auto" :size="16" />
        </button>
        <p v-if="!machines.length" class="text-sm leading-6 text-[var(--text-secondary)]">
          {{
            warning ||
            '在另一台电脑上登录同一中转账号。若已登录，请检查「允许其他设备连接本机」是否开启。'
          }}
        </p>
        <p role="alert">{{ notice }}</p>
      </div>
    </section>
    <template v-if="gate">
      <section
        v-for="t in tabs"
        v-show="t === active"
        :id="'machine-' + t.id"
        :key="t.id"
        class="frame relative"
        :role="bar ? 'tabpanel' : undefined"
        :inert="t !== active"
      >
        <WorkspaceHost
          v-if="t.endpoint"
          :key="t.generation"
          :tab="t"
          :gateway="gate"
          :controls="target(t)"
        />
        <div
          v-else
          class="grid h-full place-content-center justify-items-center gap-4 px-4 text-center text-sm"
        >
          <button class="flex items-center gap-2 text-lg font-semibold" @click="menu($event)">
            <Monitor :size="18" />{{ t.alias || t.name }} <Ellipsis :size="16" />
          </button>
          <p v-if="t.link?.state === 'waiting'">
            中转连接已满，有空位后自动连接。{{ status(t.link) }}
          </p>
          <template v-else-if="t.link?.state === 'incompatible'">
            <p>
              当前版本 {{ APP_VERSION }} 与远端
              {{ t.link.peer_version?.app_version }} 不兼容。
              {{ (t.link.peer_version?.api_protocol_major ?? version.api_protocol_major) < version.api_protocol_major
                ? '请升级目标电脑上的 Curio。'
                : '请升级本机 Curio。' }}
            </p>
            <button v-if="!portal" class="underline" @click="browser(t)">
              在浏览器中打开远程页面
            </button>
          </template>
          <p v-else-if="!t.error">{{ status(t.link) }}</p>
          <p v-if="t.error" role="alert">{{ t.error }}</p>
          <div class="flex gap-4">
            <button v-if="t.error || t.link?.state === 'offline'" @click="action(t, 'reconnect')">
              立即重试</button
            ><button @click="close(t)">{{ isMobile ? '断开连接' : '关闭标签' }}</button>
          </div>
        </div>
        <OfflineNotice v-if="t.endpoint?.available.value === false" :name="t.name" />
      </section>
    </template>
    <div
      v-if="extra"
      role="status"
      class="fixed top-12 left-1/2 z-[220] -translate-x-1/2 rounded-lg bg-[var(--bg-sidebar)] px-4 py-2 text-sm shadow-lg"
    >
      连接较多，内存和网络用量可能增加。
    </div>
    <div
      v-if="picker || detail"
      class="fixed inset-0 z-[230]"
      :class="{ 'bg-[var(--overlay-backdrop)]': !picker, 'mobile-menu': isMobile }"
      @click.self="dismiss"
    >
      <section
        v-if="picker"
        class="panel machine-menu fixed"
        :style="{
          left: picker.left + 'px',
          top: picker.top + 'px',
          '--menu-top': picker.top + 'px',
        }"
        :aria-label="creating ? '选择目标设备' : '切换电脑'"
      >
        <template v-if="creating">
          <button
            v-for="m in directory.machines.value"
            :key="m.id"
            class="pick"
            :disabled="
              !all ||
              !directory.owners.value.some((o) => o.machine.id === m.id && directory.valid(o))
            "
            @click="createOn(m.id)"
          >
            <Monitor :size="16" /><span class="truncate">{{ m.name }}</span>
            <small v-if="m.light !== '已连接'">{{ m.light }}</small>
            <small v-else-if="m.legacy">请单独查看</small>
          </button>
        </template>
        <template v-else>
          <button v-if="multi && isMobile" class="pick" :aria-current="all" @click="selectAll">
            <AllDevicesIcon :size="16" />全部设备<Check v-if="all" class="ml-auto" :size="16" />
          </button>
          <p v-if="username" class="break-all px-2 py-1 text-xs text-[var(--text-muted)]">
            {{ username }}
          </p>
          <button v-if="!portal" class="pick" @click="choose()">
            <Monitor :size="16" />本机<Check v-if="!current && !all" class="ml-auto" :size="16" />
          </button>
          <template v-if="isMobile">
            <div v-for="t in tabs" :key="t.id" class="flex items-center">
              <button
                class="pick min-w-0 flex-1"
                :aria-current="!all && t === active"
                @click="selectTab(t)"
              >
                <ConnectionDot :state="light(t)" />
                <Monitor class="shrink-0" :size="16" />
                <span class="min-w-0 flex-1">
                  <span class="block truncate">{{ t.alias || t.name }}</span>
                  <small class="block text-[var(--text-secondary)]" role="status">
                    {{
                      t.error ||
                      (t.recovering && t.link?.state === 'offline' && labels.reconnecting) ||
                      (t === pending && t.link?.state === 'ready'
                        ? '正在打开工作区'
                        : status(t.link, { hideRelayMode: true }))
                    }}
                    {{ t === active ? '' : taskSignal(t.activity.value)?.label }}
                  </small>
                </span>
                <Check v-if="!all && t === active" :size="16" />
              </button>
              <button
                class="grid size-11 place-items-center"
                :aria-label="'连接详情 ' + t.name"
                @click="manage(t)"
              >
                <Ellipsis :size="17" />
              </button>
              <button
                class="h-11 px-2 text-sm text-[var(--text-secondary)]"
                :aria-label="'断开 ' + t.name"
                @click="
                  close(t);
                  dismiss();
                "
              >
                断开
              </button>
            </div>
            <button v-if="portal" class="pick" :aria-expanded="adding" @click="adding = !adding">
              <Plus :size="16" />添加连接
            </button>
          </template>
          <template v-if="!portal || !isMobile || adding">
            <button v-for="m in candidates" :key="m.machine_id" class="pick" @click="choose(m)">
              <ConnectionDot v-if="isMobile" state="未连接" />
              <Monitor class="shrink-0" :size="16" /><span class="truncate">{{ m.name }}</span
              ><small
                >{{ platformName(m.platform) }}
                {{
                  machines.filter((item) => item.name === m.name).length > 1
                    ? m.machine_id.slice(-5)
                    : ''
                }}</small
              ><Check v-if="!all && current === m.machine_id" class="ml-auto" :size="16" />
            </button>
            <p v-if="gate && !candidates.length" class="p-3 text-xs text-[var(--text-muted)]">
              {{ warning || (isMobile && tabs.length ? '暂无其他在线电脑' : '暂无在线电脑') }}
            </p>
          </template>
          <hr class="my-1 border-[var(--border-default)]" />
          <template v-if="active && !isMobile"
            ><button class="pick" @click="manage(active)">连接详情 · {{ active.name }}</button
            ><button
              class="pick"
              @click="
                close(active);
                dismiss();
              "
            >
              关闭连接
            </button></template
          >
          <button v-if="!portal" class="pick" @click="configure">
            <Plus :size="16" aria-hidden="true" />添加连接
          </button>
          <button v-else class="pick" @click="exit">退出远程</button>
          <p role="alert">{{ notice }}</p>
        </template>
      </section>
      <section v-else-if="detail" class="panel sheet space-y-3" role="dialog" aria-label="连接详情">
        <button class="float-right p-1" aria-label="关闭" @click="dismiss"><X :size="16" /></button>
        <h3 class="font-medium">远端电脑 · {{ detail.name }}</h3>
        <p>{{ status(detail.link) }}</p>
        <form
          class="flex items-center gap-2"
          @submit.prevent="
            rename(detail, alias);
            dismiss();
          "
        >
          <input
            v-model="alias"
            class="field"
            maxlength="64"
            placeholder="此设备上的别名"
            aria-label="此设备上的别名"
          /><button>重命名</button>
        </form>
        <form
          v-if="detail.info?.permissions.includes('remote.rename')"
          class="flex items-center gap-2"
          @submit.prevent="host(detail, 'rename')"
        >
          <input
            v-model="name"
            maxlength="64"
            required
            class="field"
            aria-label="目标主机名"
          /><button>修改主机名</button>
        </form>
        <button
          v-if="!portal && detail.link?.mode === 'relay'"
          class="pick"
          @click="action(detail, 'probe')"
        >
          立即尝试直连
        </button>
        <button class="pick" @click="action(detail, 'reconnect')">重新连接</button>
        <button
          v-if="detail.info?.permissions.includes('remote.disable_inbound')"
          class="pick"
          @click="host(detail, 'disable_inbound')"
        >
          关闭目标机接入
        </button>
        <button
          v-if="detail.info?.permissions.includes('remote.logout')"
          class="pick"
          @click="host(detail, 'logout')"
        >
          退出目标中转账号
        </button>
        <button
          v-if="detail.info?.permissions.includes('remote.shutdown')"
          class="pick text-[var(--status-danger)]"
          @click="host(detail, 'shutdown')"
        >
          停止目标服务
        </button>
        <button
          class="pick"
          @click="
            close(detail);
            dismiss();
          "
        >
          关闭连接
        </button>
        <p v-if="usage">{{ usage.active }} / {{ usage.slots }} 条中转连接</p>
        <p role="alert">{{ notice }}</p>
      </section>
    </div>
  </div>
</template>
<style scoped>
.machine-shell {
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--bg-canvas);
  color: var(--text-primary);
}
.frame {
  flex: 1;
  min-height: 0;
  min-width: 0;
}
.machine-shell.multi {
  --machine-bar-height: 36px;
}
.machine-strip {
  height: var(--machine-bar-height);
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
  padding-inline: 8px;
  overflow-x: auto;
  scrollbar-width: none;
  touch-action: pan-x;
  border-bottom: 1px solid var(--border-default);
  background: var(--bg-sidebar);
  z-index: 160;
}
.machine-strip button,
.machine-unit {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
  height: 28px;
  gap: 6px;
  font-size: 13px;
  border-radius: 8px;
}
.machine-strip > [role='tab'] {
  padding-inline: 12px;
}
.machine-unit:hover,
.machine-strip > [role='tab']:hover,
.pick:hover,
.pick:focus-visible {
  background: var(--bg-subtle);
}
.selected,
.machine-strip > [role='tab'][aria-selected='true'] {
  background: var(--bg-canvas);
  box-shadow: 0 0 0 1px var(--border-default);
}
.machine-unit .machine-tab {
  padding-left: 10px;
}
.pick:disabled {
  opacity: 0.55;
}
.tab-close,
.add {
  width: 26px;
}
@media (hover: hover) {
  .machine-unit:not(:hover, :focus-within, .selected) .tab-close {
    opacity: 0;
  }
}
.mobile-menu {
  .panel.machine-menu {
    width: min(360px, calc(100vw - 16px));
  }
  .pick {
    min-height: 44px;
  }
}
.panel {
  font-size: 14px;
  padding: 8px;
  background: var(--bg-canvas);
  color: var(--text-primary);
  border: 1px solid var(--border-default);
  border-radius: 14px;
  box-shadow: 0 12px 44px rgb(0 0 0 / 0.14);
  overflow: auto;
  overscroll-behavior: contain;
  max-height: 75dvh;
}
.multi .frame {
  --workspace-top-inset: 0px;
}
.machine-menu {
  width: min(270px, 95vw);
  max-height: min(75dvh, calc(100dvh - var(--menu-top) - 8px));
}
.sheet {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  width: min(420px, 95vw);
  padding: 20px;
}
.pick {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 9px;
  border-radius: 8px;
  text-align: left;
}
.field {
  min-width: 0;
  flex: 1;
  padding: 6px;
  border: 1px solid var(--border-default);
  border-radius: 6px;
}
</style>

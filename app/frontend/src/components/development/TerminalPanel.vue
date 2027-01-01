<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import { machineActive } from '@/remote/scope'
import { watch as watchActive } from 'vue'
const machine = machineActive()
import {
  onMounted,
  onBeforeUnmount,
  onActivated,
  onDeactivated,
  ref,
  computed,
  nextTick,
} from 'vue';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { Plus, Square, RefreshCw } from 'lucide-vue-next';
import { ApiError } from '@/lib/errorMessages';
import { interruptedRead } from '@/lib/readRecovery';
import { useLatestRead } from '@/composables/useLatestRead';
import PulseDots from '@/components/ui/PulseDots.vue';
import ActionNotice from './ActionNotice.vue';
import Button from '@/components/ui/Button.vue';
import { terminalCommand, type SidebarTab } from '@/composables/useSidebarTabs';
import type { Project } from '@/types/api';
import { useDevelopment,problem, type Notice, type Program} from '@/lib/development';
const {start, io, request} = useDevelopment();

const props = defineProps<{ project: Project; tab: SidebarTab }>();
const tab = props.tab;
const canStart = computed(() => props.project.state === 'active' && !!props.project.development);
const jobs = ref<Program[]>([]);
const id = ref('');
const selected = computed(() => jobs.value.find((job) => job.id === id.value));
const command = terminalCommand(tab);
const error = ref<Notice>();
const { read, reading: listing, cancel } = useLatestRead();
const loaded = ref(false);
const connecting = ref(false);
const busy = ref(false);
let cursor = 0;
let ended = false;
const screen = ref<HTMLElement>();
const tokens = getComputedStyle(document.documentElement);
const terminal = new Terminal({
  fontSize: 14,
  cursorBlink: true,
  scrollback: 6000,
  theme: {
    background: tokens.getPropertyValue('--terminal-background').trim(),
    foreground: tokens.getPropertyValue('--terminal-foreground').trim(),
    cursor: tokens.getPropertyValue('--terminal-cursor').trim(),
  },
});
const fit = new FitAddon();
terminal.loadAddon(fit);
let observer: ResizeObserver | undefined;
let reading: AbortController | undefined;
let closed = false;
let visible = true;
let input = '';
let debounce: ReturnType<typeof setTimeout> | undefined;
let writes = Promise.resolve();

function send(target: string, action: 'input' | 'resize', text = '') {
  const size = { cols: terminal.cols, rows: terminal.rows };
  writes = writes.then(async () => {
    try {
      await io(target, action, { ...size, text });
    } catch (e) {
      if (closed || target !== id.value || (action === 'resize' && interruptedRead(e))) return;
      error.value = problem(e, '尚未确认终端是否收到输入，请先核对输出。');
    }
  });
}
function flush() {
  clearTimeout(debounce);
  if (id.value && input) send(id.value, 'input', input);
  input = '';
}
function type(text: string) {
  if (!selected.value || selected.value.exit_code !== null) return;
  input += text;
  if (!debounce)
    debounce = setTimeout(() => {
      debounce = undefined;
      flush();
    }, 30);
}
function resize() {
  if (screen.value?.clientWidth && screen.value.clientHeight && visible) fit.fit();
}
async function connect(target: string, focus = true) {
  flush();
  debounce = undefined;
  reading?.abort();
  if (!target) return;
  tab.terminalId = target;
  if (!machine.value || !visible || closed) return;
  const controller = (reading = new AbortController());
  if (id.value === target && ended) return;
  connecting.value = true;
  if (id.value !== target) {
    id.value = target;
    cursor = 0;
    ended = false;
    terminal.reset();
  }
  await nextTick();
  if (controller.signal.aborted) return;
  resize();
  if (selected.value?.exit_code === null) send(target, 'resize');
  if (focus) terminal.focus();
  while (!controller.signal.aborted) {
    try {
      const page = await io(target, 'read', { cursor, wait: !connecting.value }, controller.signal);
      if (controller.signal.aborted) return;
      connecting.value = false;
      if (page.lost) terminal.writeln('[仅显示最近的输出]');
      if (page.data) terminal.write(page.data);
      cursor = page.cursor;
      if (page.done) {
        ended = true;
        if (selected.value) selected.value.exit_code = page.exit_code ?? 0;
        terminal.write('\r\n[已退出 · ' + page.exit_code + ']\r\n');
        return;
      }
    } catch (e) {
      if (controller.signal.aborted) return;
      if (!interruptedRead(e) && !(e instanceof ApiError && e.status === 429)) {
        connecting.value = false;
        controller.abort();
        error.value = problem(e);
        return;
      }
      connecting.value = true;
      await new Promise((resolve) => setTimeout(resolve, 1200));
    }
  }
}
async function list() {
  if (!machine.value || busy.value || listing.value || !visible || closed) return;
  error.value = undefined;
  try {
    const result = await read((signal) =>
      request<Program[]>(
        'terminals',
        {
          action: 'list',
          project_id: props.project.id,
          development_id: props.project.development?.id,
        },
        signal,
      ),
    );
    if (!result) return;
    jobs.value = result;
    loaded.value = true;
    // 只接续本标签选中的程序。额外标签等待用户选取或显式新建终端。
    const current = tab.terminalId
      ? result.find((job) => job.id === tab.terminalId)
      : tab.number === 1 ? result.find((job) => job.exit_code === null) ?? result.at(-1) : undefined;
    if (current && (current.id !== id.value || reading?.signal.aborted)) void connect(current.id, false);
  } catch (e) {
    error.value = problem(e);
  }
}
async function launch(background = false) {
  if (busy.value || listing.value || (background && !command.value.trim())) return;
  busy.value = true;
  error.value = undefined;
  const submitted = background ? command.value : '';
  try {
    const job = await start(props.project, submitted);
    jobs.value.push(job);
    if (background && command.value === submitted) command.value = '';
    void connect(job.id);
  } catch (e) {
    if (interruptedRead(e)) {
      busy.value = false;
      void list();
    }
    error.value = problem(e, '尚未确认是否启动，请先核对终端列表。');
  } finally {
    busy.value = false;
  }
}
async function stop() {
  if (!id.value || busy.value) return;
  busy.value = true;
  try {
    error.value = undefined;
    await io(id.value, 'stop');
  } catch (e) {
    error.value = problem(e, '尚未确认程序是否停止，请核对退出状态。');
  } finally {
    busy.value = false;
  }
}
// xterm caches cell measurements. Switch only after the native font has loaded.
function applyDesktopFont() {
  terminal.options.fontFamily = getComputedStyle(document.documentElement)
    .getPropertyValue('--font-mono').trim();
  resize();
}
onMounted(() => {
  terminal.open(screen.value!);
  if (document.documentElement.hasAttribute('data-curio-mono')) applyDesktopFont();
  else document.addEventListener('curio-mono-ready', applyDesktopFont, { once: true });
  terminal.onData(type);
  terminal.onResize(() => {
    if (selected.value?.exit_code === null) send(id.value, 'resize');
  });
  observer = new ResizeObserver(resize);
  observer.observe(screen.value!);
  void list();
});
watchActive(machine,active=>{
  if (!active) { reading?.abort();cancel();flush();debounce=undefined; }
  else if (visible) void list();
},{flush:'sync'})
onActivated(() => {
  if (!visible) {
    visible = true;
    void list();
  }
});
onDeactivated(() => {
  visible = false;
  cancel();
  reading?.abort();
  flush();
  debounce = undefined;
});
onBeforeUnmount(() => {
  closed = true;
  flush();
  observer?.disconnect();
  reading?.abort();
  document.removeEventListener('curio-mono-ready', applyDesktopFont);
  terminal.dispose();
});
</script>
<template>
  <section class="flex h-full flex-col gap-2" @keydown.esc.stop>
    <div class="flex flex-wrap items-center gap-2">
      <select
        class="curio-select h-8 min-w-0 flex-1 truncate pl-2.5 text-sm"
        aria-label="当前终端"
        :aria-busy="listing"
        :value="id"
        @change="connect(($event.target as HTMLSelectElement).value)"
      >
        <option v-if="jobs.length && !selected" value="" disabled>选择终端</option>
        <option v-if="!jobs.length" value="">{{ loaded && !listing ? '暂无终端' : '终端' }}</option>
        <option v-for="(job, i) in jobs" :key="job.id" :value="job.id">
          {{ job.exit_code === null ? '●' : '○' }} {{ job.command || '终端 ' + (i + 1) }}
        </option>
      </select>
      <Button
        title="刷新终端列表"
        size="iconSm"
        variant="ghost"
        :disabled="busy || listing"
        @click="list"
        ><PulseDots v-if="listing || busy || connecting" /><RefreshCw v-else :size="15" :stroke-width="1.75"
      /></Button>
      <Button v-if="canStart" size="sm" :disabled="busy || listing" @click="launch()"
        ><Plus :size="15" :stroke-width="1.75" />{{ tr('新终端') }}</Button
      >
      <Button
        v-if="selected?.exit_code === null"
        size="sm"
        variant="destructiveOutline"
        :disabled="busy"
        @click="stop"
        ><Square :size="12" :stroke-width="1.75" />{{ tr('停止') }}</Button
      >
    </div>
    <p
      v-if="selected"
      class="truncate font-mono text-xs text-[var(--text-secondary)]"
      :title="selected.path"
    >
      {{ tr('启动目录') }} · {{ selected.path }}
    </p>
    <ActionNotice :notice="error" />
    <div class="relative min-h-0 flex-1 rounded-lg bg-[var(--terminal-background)] p-2">
      <div ref="screen" data-no-sidebar-swipe class="h-full w-full overflow-hidden" />
      <button
        v-if="canStart && !selected && !busy && !listing"
        class="absolute inset-0 w-full cursor-pointer text-center text-sm text-[var(--terminal-foreground)]"
        @click="launch()"
      >
        在此工作目录打开交互终端
      </button>
    </div>
    <div
      v-if="selected?.exit_code === null"
      class="flex gap-1 overflow-auto text-xs desktop:hidden [@media(any-pointer:coarse)]:flex"
    >
      <Button
        v-for="[label, data] of [
          ['Ctrl+C', '\x03'],
          ['Tab', '\t'],
          ['Esc', '\x1b'],
          ['↑', '\x1b[A'],
          ['↓', '\x1b[B'],
          ['Enter', '\r'],
        ]"
        :key="label"
        variant="secondary"
        size="xs"
        @click="
          type(data);
          terminal.focus();
        "
        >{{ label }}</Button
      >
    </div>
    <form v-if="canStart" class="flex items-center gap-2" @submit.prevent="launch(true)">
      <input
        v-model="command"
        :placeholder="tr('输入要在后台运行的命令')"
        aria-label="后台命令"
        autocorrect="off"
        autocapitalize="off"
        class="curio-input h-8 min-w-0 flex-1 px-2.5 font-mono text-base sm:text-sm"
      />
      <Button
        type="submit"
        size="sm"
        variant="outline"
        :disabled="busy || listing || !command.trim()"
        >{{ tr('后台运行') }}</Button
      >
    </form>
  </section>
</template>

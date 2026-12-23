<script setup lang="ts">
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
import { ApiError } from '@/api/errors';
import Button from '@/components/ui/Button.vue';
import type { Project } from '@/types/api';
import { start, io, request, problem, type Program } from '@/api/development';

const props = defineProps<{ project: Project }>();
const canStart = computed(() => props.project.state === 'active' && !!props.project.development);
const jobs = ref<Program[]>([]);
const id = ref('');
const selected = computed(() => jobs.value.find((job) => job.id === id.value));
const command = ref(''),
  error = ref(''),
  busy = ref(false);
const screen = ref<HTMLElement>();
const terminal = new Terminal({
  fontSize: 14,
  cursorBlink: true,
  scrollback: 6000,
  theme: { background: '#10141c', foreground: '#e3e9f2', cursor: '#9ecbff' },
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
      if (!closed && target === id.value) error.value = problem(e);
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
async function connect(target: string) {
  flush();
  debounce = undefined;
  reading?.abort();
  if (!target || closed || !visible) return;
  const controller = (reading = new AbortController());
  id.value = target;
  terminal.reset();
  await nextTick();
  resize();
  if (selected.value?.exit_code === null) send(target, 'resize');
  terminal.focus();
  let cursor = 0;
  while (!controller.signal.aborted) {
    try {
      const page = await io(target, 'read', { cursor, wait: true }, controller.signal);
      if (controller.signal.aborted) return;
      if (page.lost) terminal.writeln('[仅显示最近的输出]');
      if (page.data) terminal.write(page.data);
      cursor = page.cursor;
      if (page.done) {
        if (selected.value) selected.value.exit_code = page.exit_code ?? 0;
        terminal.write('\r\n[已退出 · ' + page.exit_code + ']\r\n');
        return;
      }
    } catch (e) {
      if (controller.signal.aborted) return;
      if (e instanceof ApiError && e.status > 0 && e.status < 500 && e.status !== 429) {
        error.value = problem(e);
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 1200));
    }
  }
}
async function list() {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    jobs.value = await request<Program[]>('terminals', {
      action: 'list',
      project_id: props.project.id,
    });
    const current =
      selected.value ?? jobs.value.find((job) => job.exit_code === null) ?? jobs.value.at(-1);
    if (current) void connect(current.id);
  } catch (e) {
    error.value = problem(e);
  } finally {
    busy.value = false;
  }
}
async function launch(background = false) {
  if (busy.value || (background && !command.value.trim())) return;
  busy.value = true;
  error.value = '';
  try {
    const job = await start(props.project, background ? command.value : '');
    jobs.value.push(job);
    if (background) command.value = '';
    void connect(job.id);
  } catch (e) {
    error.value = problem(e);
  } finally {
    busy.value = false;
  }
}
async function stop() {
  if (!id.value || busy.value) return;
  busy.value = true;
  try {
    await io(id.value, 'stop');
  } catch (e) {
    error.value = problem(e);
  } finally {
    busy.value = false;
  }
}
onMounted(() => {
  terminal.open(screen.value!);
  terminal.onData(type);
  terminal.onResize(() => {
    if (selected.value?.exit_code === null) send(id.value, 'resize');
  });
  observer = new ResizeObserver(resize);
  observer.observe(screen.value!);
  void list();
});
onActivated(() => {
  if (!visible) {
    visible = true;
    void list();
  }
});
onDeactivated(() => {
  visible = false;
  reading?.abort();
  flush();
  debounce = undefined;
});
onBeforeUnmount(() => {
  closed = true;
  flush();
  observer?.disconnect();
  reading?.abort();
  terminal.dispose();
});
</script>
<template>
  <section class="flex h-full flex-col gap-2" @keydown.esc.stop>
    <div class="flex flex-wrap items-center gap-2">
      <select
        class="min-w-0 flex-1 truncate rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 text-sm"
        aria-label="当前终端"
        :value="id"
        @change="connect(($event.target as HTMLSelectElement).value)"
      >
        <option v-if="!jobs.length" value="">暂无终端</option>
        <option v-for="(job, i) in jobs" :key="job.id" :value="job.id">
          {{ job.exit_code === null ? '●' : '○' }} {{ job.command || '终端 ' + (i + 1) }}
        </option>
      </select>
      <Button title="刷新终端列表" size="iconSm" variant="ghost" :disabled="busy" @click="list"
        ><RefreshCw :size="15"
      /></Button>
      <Button v-if="canStart" size="sm" :disabled="busy" @click="launch()"
        ><Plus :size="15" />新终端</Button
      >
      <Button
        v-if="selected?.exit_code === null"
        size="sm"
        variant="destructiveOutline"
        :disabled="busy"
        @click="stop"
        ><Square :size="12" />停止</Button
      >
    </div>
    <p
      v-if="selected"
      class="truncate font-mono text-xs text-[var(--text-secondary)]"
      :title="selected.path"
    >
      {{ selected.path }}
    </p>
    <p v-if="error" class="text-xs text-[var(--status-danger)]" role="alert">{{ error }}</p>
    <div class="relative min-h-0 flex-1 rounded-lg bg-[#10141c] p-2">
      <div ref="screen" class="h-full w-full overflow-hidden" />
      <button
        v-if="canStart && !id && !busy"
        class="absolute inset-0 w-full text-center text-sm text-slate-200"
        @click="launch()"
      >
        在此工作目录打开交互终端
      </button>
    </div>
    <div v-if="selected?.exit_code === null" class="flex gap-1 overflow-auto text-xs">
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
        placeholder="输入要在后台运行的命令"
        aria-label="后台命令"
        autocorrect="off"
        autocapitalize="off"
        class="min-w-0 flex-1 rounded-md border border-[var(--border-default)] bg-transparent px-2 py-1.5 font-mono text-base sm:text-sm"
      />
      <Button type="submit" size="sm" variant="outline" :disabled="busy || !command.trim()"
        >后台运行</Button
      >
    </form>
  </section>
</template>

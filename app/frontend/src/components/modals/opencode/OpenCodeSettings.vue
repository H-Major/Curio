<script setup lang="ts">
import {
  computed,
  nextTick,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  onMounted,
  ref,
  watch,
} from 'vue';
import { ChevronDown, Download, RefreshCw } from 'lucide-vue-next';
import { manageOpenCode } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import Switch from '@/components/ui/Switch.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import { FREE_WARNING } from '@/lib/opencode';
import { formatDateTime } from '@/lib/utils';
import { useSettingsStore, useUsageStore } from '@/stores';
import type { OpenCodeCommand, OpenCodeConnection, OpenCodeState } from '@/types/opencode';
import ConfirmDialog from '../ConfirmDialog.vue';
import AccountUsage from './AccountUsage.vue';
import ConnectionForm from './ConnectionForm.vue';
import ModelCatalog from './ModelCatalog.vue';

const settings = useSettingsStore();
const usage = useUsageStore();
const state = ref<OpenCodeState>();
const path = ref('');
const progress = ref('');
const error = ref('');
const alert = ref<HTMLElement>();
const catalog = ref<InstanceType<typeof ModelCatalog>>();
const form = ref<{ account: boolean; replacing?: OpenCodeConnection }>();
const confirmation = ref<{
  kind: 'replace' | 'disconnect' | 'share';
  connection: OpenCodeConnection;
}>();
const loginPending = computed(() => state.value?.login.state === 'pending');
const busy = computed(
  () =>
    !!progress.value || state.value?.installing || loginPending.value || settings.isSavingSettings,
);
const free = computed(() => state.value?.connections.find((c) => c.kind === 'free'));
const account = computed(() => state.value?.connections.find((c) => c.kind === 'console'));
const affected = computed(() => {
  const c = confirmation.value?.connection;
  if (!c) return '';
  const s = settings.globalSettings;
  const affectedModels = [
    ['问答默认', s.harness_preferences?.opencode?.model],
    ['标题辅助', s.title_config?.model],
    ['分支摘要', s.branch_summary?.model],
  ]
    .filter(([, id]) => id?.startsWith('oc:' + c.id + ':'))
    .map(([label]) => label);
  const impacts = affectedModels.length ? affectedModels.join('、') + '将失效。' : '';
  return (
    impacts +
    c.nodes +
    ' 个节点当前选择此连接。原任务重试不会改用新账号。对话记录保留，不会退订或撤销供应商侧 Key。'
  );
});
const confirmationContent = computed(() => {
  const target = confirmation.value;
  if (!target) return { title: '', description: '', button: '' };
  if (target.kind === 'share') {
    const cost =
      target.connection.kind === 'console'
        ? '包括 Go、Zen 和免费模型，可能消耗订阅及工作区余额。'
        : target.connection.kind === 'free'
          ? '将消耗有限的免费额度。'
          : '可能产生供应商费用。';
    return {
      title: '允许局域网使用「' + target.connection.alias + '」？',
      description:
        '开启全局局域网访问后，同一网络中的设备可使用此连接问答、生成摘要及标题。' + cost,
      button: '允许使用',
    };
  }
  const button = target.kind === 'replace' ? '替换' : '断开';
  return {
    title: button + '「' + target.connection.alias + '」？',
    description: affected.value,
    button,
  };
});

const progressLabel = {
  status: '正在读取连接…',
  check: '正在检测程序和模型…',
  install: '正在下载、校验并安装…',
  program: '正在更新程序设置…',
  connect: '正在读取可用模型…',
  login: '正在申请授权…',
  cancel: '正在取消授权…',
  share: '正在更新局域网权限…',
  disconnect: '正在断开连接…',
};
let active = false;
let timer: ReturnType<typeof setTimeout> | undefined;

watch(
  error,
  (message) => {
    if (message && active) alert.value?.scrollIntoView?.({ block: 'nearest' });
  },
  { flush: 'post' },
);

// 安装期间只读取公开状态，关闭面板后允许重开继续查看。
function trackDownload() {
  clearTimeout(timer);
  if (!active) return;
  timer = setTimeout(async () => {
    const tracking = () =>
      active && (progress.value === progressLabel.install || state.value?.installing);
    if (!tracking()) return;
    try {
      const next = await manageOpenCode({ action: 'status' });
      if (!tracking()) return;
      state.value = next;
      if (!next.installing && !progress.value) await settings.refreshCapabilities();
    } catch {
      // 安装请求负责报告最终结果。
    }
    if (tracking()) trackDownload();
  }, 1500);
}

async function run(command: OpenCodeCommand, polling = false): Promise<boolean> {
  if (progress.value) return false;
  clearTimeout(timer);
  if (!polling) progress.value = progressLabel[command.action];
  if (command.action === 'install') trackDownload();
  error.value = '';
  try {
    const previous = state.value;
    const next = await manageOpenCode(command);
    if (polling && (!active || !loginPending.value)) return false;
    state.value = next;
    if (!previous || command.action === 'program' || command.action === 'install')
      path.value = next.path;
    if (next.installing) {
      trackDownload();
    } else if (next.login.state === 'pending') {
      if (active) timer = setTimeout(() => void run({ action: 'status' }, true), 1500);
    } else {
      if (polling && next.login.state !== 'complete') {
        error.value =
          next.login.state === 'expired'
            ? '授权已超时，请重试。'
            : '未能连接工作区，请重新授权或改用 Key。';
      }
      for (const c of next.connections) if (c.quota) usage.applyQuota(c.quota);
      await settings.refreshCapabilities();
      if (command.action === 'connect' || (polling && next.login.state === 'complete')) {
        const added = next.connections.find(
          (c) => !previous?.connections.some((old) => old.id === c.id),
        );
        if (added && active) {
          await nextTick();
          catalog.value?.view(added.id);
        }
      }
    }
    return true;
  } catch (err) {
    error.value = err instanceof Error ? err.message : '无法读取 OpenCode，请重试。';
    if (active && loginPending.value)
      timer = setTimeout(() => void run({ action: 'status' }, true), 3000);
    return false;
  } finally {
    if (!polling) progress.value = '';
    if (command.action === 'install') {
      clearTimeout(timer);
      if (state.value) state.value.installing = false;
    }
  }
}

async function activate() {
  if (active) return;
  active = true;
  if (progress.value === progressLabel.install) trackDownload();
  if (!(await run({ action: 'status' }))) return;
  if (active && state.value?.local && !state.value.version && !state.value.error && !busy.value) {
    await run({ action: 'check' });
  }
}

function deactivate() {
  active = false;
  clearTimeout(timer);
  form.value = confirmation.value = undefined;
  if (state.value) state.value.login = { state: 'idle', url: null };
}
onMounted(activate);
onActivated(activate);
onDeactivated(deactivate);
onBeforeUnmount(deactivate);

function confirm() {
  const action = confirmation.value;
  if (!action) return;
  const c = action.connection;
  confirmation.value = undefined;
  if (action.kind === 'replace') {
    form.value = { account: c.kind === 'console', replacing: c };
  } else if (action.kind === 'disconnect') {
    void run({ action: 'disconnect', id: c.id });
  } else {
    void run({ action: 'share', id: c.id, enabled: true });
  }
}

function share(connection: OpenCodeConnection, enabled: boolean) {
  if (enabled) confirmation.value = { kind: 'share', connection };
  else void run({ action: 'share', id: connection.id, enabled: false });
}
</script>

<template>
  <section class="space-y-4 text-xs text-[var(--text-primary)]" data-testid="opencode-settings">
    <header class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-sm font-semibold">
        OpenCode
        <span v-if="state?.version" class="font-normal text-[var(--text-muted)]"
          >v{{ state.version }}</span
        >
      </h3>
      <div v-if="state?.local" class="flex items-center gap-3">
        <Button variant="outline" size="xs" :disabled="busy" @click="run({ action: 'check' })">
          <RefreshCw :size="12" :class="{ 'animate-spin': !!progress }" /> 重新检测
        </Button>
        <label v-if="state.enabled || state.connections.length" class="flex items-center gap-1.5">
          启用
          <Switch
            aria-label="启用 OpenCode"
            :model-value="state.enabled"
            :disabled="busy"
            @update:model-value="run({ action: 'program', data: { enabled: $event } })"
          />
        </label>
      </div>
    </header>
    <p v-if="progress" role="status" class="text-[var(--text-secondary)]">{{ progress }}</p>
    <div v-if="error" ref="alert" role="alert" class="leading-relaxed text-[var(--status-danger)]">
      {{ error }}
      <Button v-if="!state" size="xs" variant="outline" @click="run({ action: 'status' })"
        >重试</Button
      >
    </div>
    <template v-if="state">
      <p v-if="!state.local" class="leading-relaxed text-[var(--text-secondary)]">
        连接和模型展示设置由服务所在电脑管理。局域网只能调用已单独授权的连接。
      </p>
      <div v-else class="space-y-2">
        <p v-if="state.error" role="alert" class="text-[var(--status-warning)]">
          {{ DEFAULT_ERROR_MESSAGES[state.error] }}
        </p>
        <div v-if="state.download_size && (state.installing || state.downloaded)" class="space-y-1">
          <progress
            aria-label="OpenCode 安装包下载进度"
            class="block h-1.5 w-full accent-[var(--accent-primary)]"
            :value="state.downloaded"
            :max="state.download_size"
          />
          <p class="text-[var(--text-secondary)]">
            已下载 {{ (state.downloaded / 1048576).toFixed(1) }} /
            {{ (state.download_size / 1048576).toFixed(1) }} MiB
            {{ state.installing ? '' : '，重试会从上次中断处继续。' }}
          </p>
        </div>
        <Button
          v-if="state.error === 'OPENCODE_MISSING' || state.error === 'OPENCODE_VERSION'"
          size="sm"
          :disabled="busy"
          @click="run({ action: 'install' })"
        >
          <Download :size="14" /> {{ state.downloaded ? '继续安装' : '一键安装' }} OpenCode
          {{ state.install_version }}
        </Button>
        <details class="group">
          <summary
            class="flex cursor-pointer list-none items-center gap-1 text-[var(--text-secondary)]"
          >
            <ChevronDown :size="13" class="-rotate-90 group-open:rotate-0" />指定程序路径
          </summary>
          <div class="mt-2 flex items-center gap-2">
            <Input
              v-model="path"
              class="h-8 min-w-0 text-xs"
              aria-label="OpenCode 程序路径"
              placeholder="独立程序绝对路径，留空自动检测"
            />
            <Button
              size="xs"
              variant="outline"
              :disabled="busy"
              @click="run({ action: 'program', data: { path: path.trim() } })"
              >保存并检测</Button
            >
          </div>
        </details>
        <p class="leading-relaxed text-[var(--text-muted)]">
          使用独立环境，检测不会发送问题。当前支持纯文本问答，未开放附件、联网搜索与命令执行。
        </p>
      </div>

      <div v-if="loginPending" class="space-y-2 rounded-lg bg-[var(--bg-subtle)] p-3" role="status">
        <p v-if="!state.login.url">正在获取授权地址…</p>
        <template v-else>
          <p>请在 OpenCode 网页上完成授权并选择工作区。请勿将授权码发给他人。</p>
          <code v-if="state.login.code" class="block select-all text-base font-semibold">{{
            state.login.code
          }}</code>
          <a
            :href="state.login.url"
            target="_blank"
            rel="noopener noreferrer"
            class="mr-2 text-[var(--accent-primary)] underline"
            >打开授权页 ↗</a
          >
        </template>
        <Button
          size="xs"
          variant="outline"
          :disabled="!!progress"
          @click="run({ action: 'cancel' })"
          >取消授权</Button
        >
      </div>
      <template
        v-else-if="state.local && state.version && (state.enabled || !state.connections.length)"
      >
        <ConnectionForm
          v-if="form"
          :account="form.account"
          :replacing="form.replacing"
          :state="state"
          :busy="busy"
          :submit="run"
          @close="form = undefined"
        />
        <div v-else class="space-y-2">
          <h4 class="text-sm font-medium">
            {{ state.connections.length ? '添加连接' : '选择一种开始方式' }}
          </h4>
          <div class="flex flex-wrap gap-2">
            <Button
              v-if="!free"
              size="sm"
              :disabled="busy"
              @click="run({ action: 'connect', data: { kind: 'free' } })"
              >免费试用</Button
            >
            <Button
              v-if="!account"
              size="sm"
              variant="outline"
              :disabled="busy"
              @click="form = { account: true }"
              >连接 OpenCode 账户</Button
            >
            <Button size="sm" variant="outline" :disabled="busy" @click="form = { account: false }"
              >添加供应商</Button
            >
          </div>
          <p v-if="!free" class="leading-relaxed text-[var(--text-secondary)]">
            {{ FREE_WARNING }}
            <a
              href="https://opencode.ai/docs/console/models/"
              target="_blank"
              rel="noopener noreferrer"
              class="text-[var(--accent-primary)] underline"
              >免费模型条款</a
            >
          </p>
        </div>
      </template>

      <article
        v-for="c in state.connections"
        :key="c.id"
        class="space-y-2 rounded-lg border border-[var(--border-default)] p-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-1">
          <h4 class="break-all text-sm font-semibold">{{ c.alias }}</h4>
          <Button
            v-if="state.local && state.enabled"
            size="xs"
            variant="subtle"
            @click="catalog?.view(c.id)"
            >查看模型</Button
          >
        </div>
        <p class="break-all text-[var(--text-secondary)]">
          {{ c.base_url ?? state.providers[c.provider] ?? 'OpenCode' }} ·
          {{ c.method === 'oauth' ? '网页授权' : c.method === 'key' ? '已配置 API Key' : '免登录' }}
          {{
            !c.last_call_error && !Object.keys(c.last_success).length ? ' · 本次启动后尚未调用' : ''
          }}
          {{ c.checked_at ? ' · 上次检测 ' + formatDateTime(c.checked_at) : '' }}
        </p>
        <p v-if="c.error || c.last_call_error" class="text-[var(--status-danger)]">
          {{ DEFAULT_ERROR_MESSAGES[(c.error ?? c.last_call_error)!] }}
        </p>
        <AccountUsage v-if="c.kind === 'console'" :connection="c" />
        <p v-else-if="c.kind === 'free'" class="leading-relaxed text-[var(--text-secondary)]">
          {{ FREE_WARNING }}
          <a
            href="https://opencode.ai/docs/console/models/"
            target="_blank"
            rel="noopener noreferrer"
            class="text-[var(--accent-primary)] underline"
            >查看条款</a
          >
        </p>
        <p v-else class="text-[var(--text-secondary)]">费用和限额以供应商账单为准。</p>
        <div class="flex flex-wrap items-center gap-1">
          <label class="mr-auto flex items-center gap-2">
            <Switch
              :model-value="c.lan_enabled"
              :disabled="!state.local || busy || !!form"
              :aria-label="'允许局域网使用 ' + c.alias"
              @update:model-value="share(c, $event)"
            />
            允许局域网使用
          </label>
          <template v-if="state.local">
            <Button
              v-if="c.kind !== 'free' && state.enabled && state.version"
              variant="ghost"
              size="xs"
              :disabled="busy || !!form"
              @click="confirmation = { kind: 'replace', connection: c }"
              >{{ c.error ? '重新连接' : '替换' }}</Button
            >
            <Button
              variant="ghost"
              size="xs"
              class="text-[var(--status-danger)]"
              :disabled="busy || !!form"
              @click="confirmation = { kind: 'disconnect', connection: c }"
              >断开</Button
            >
          </template>
        </div>
      </article>
      <ModelCatalog
        v-if="state.local && state.connections.length"
        ref="catalog"
        :connections="state.connections"
        :disabled="busy || !state.enabled"
      />
    </template>
    <ConfirmDialog
      :open="!!confirmation"
      :title="confirmationContent.title"
      :description="confirmationContent.description"
      :confirm-label="confirmationContent.button"
      :danger="confirmation?.kind !== 'share'"
      @update:open="!$event && (confirmation = undefined)"
      @confirm="confirm"
    />
  </section>
</template>

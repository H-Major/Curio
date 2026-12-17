<script setup lang="ts">
import { computed, onDeactivated, ref } from 'vue';
import { ChevronDown, Import, ListChecks, Plus, Search, Trash2 } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Dialog from '@/components/ui/Dialog.vue';
import Switch from '@/components/ui/Switch.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import { FREE_WARNING, openCodeUses, providerId, providerName } from '@/lib/opencode';
import { formatDateTime } from '@/lib/utils';
import { useSettingsStore } from '@/stores';
import type { OpenCodeCommand, OpenCodeConnection, OpenCodeState } from '@/types/opencode';
import ConfirmDialog from '../ConfirmDialog.vue';
import AccountUsage from './AccountUsage.vue';
import ConnectionForm from './ConnectionForm.vue';
import LocalProviderDialog from './LocalProviderDialog.vue';
import ProviderIcon from './ProviderIcon.vue';

const props = defineProps<{
  state: OpenCodeState;
  ready: boolean;
  busy: boolean;
  error: string;
  submit: (command: OpenCodeCommand) => Promise<boolean>;
}>();
const emit = defineEmits<{ models: [id: string]; clearError: [] }>();
const settings = useSettingsStore();
const query = ref('');
const configured = ref<HTMLElement>();
const addedId = ref('');
const importing = ref(false);
const form = ref<{ provider: string; name: string; replacing?: OpenCodeConnection }>();
const confirmation = ref<{
  kind: 'replace' | 'disconnect' | 'share';
  connection: OpenCodeConnection;
}>();

const options = computed(() => [
  { id: 'free', name: 'OpenCode Free', detail: '免登录 · 免费额度有限' },
  { id: 'console', name: 'OpenCode', detail: 'Go 订阅、Zen 余额 · 网页授权或工作区 Key' },
  ...Object.entries(props.state.providers).map(([id, name]) => ({ id, name, detail: id })),
  { id: 'custom', name: '自定义提供商', detail: 'OpenAI 兼容服务' },
]);
const choices = computed(() => {
  const configured = new Set(props.state.connections.map(providerId));
  const text = query.value.trim().toLowerCase();
  return options.value.filter(
    (item) =>
      (item.id === 'custom' || !configured.has(item.id)) &&
      [item.name, item.id, item.detail].join(' ').toLowerCase().includes(text),
  );
});
function method(c: OpenCodeConnection) {
  const label = c.method === 'oauth' ? '网页授权' : c.method === 'key' ? 'API Key' : '免登录';
  const name = options.value.find((o) => o.id === providerId(c))?.name;
  return [name !== providerName(c) ? name : '', label, c.lan_enabled ? '已授权局域网' : '仅本机']
    .filter(Boolean)
    .join(' · ');
}

const affected = computed(() => {
  const c = confirmation.value?.connection;
  if (!c) return '';
  const affectedModels = openCodeUses(settings.globalSettings)
    .filter(({ id }) => id?.startsWith('oc:' + c.id + ':'))
    .map(({ label }) => label);
  const impacts = affectedModels.length ? affectedModels.join('、') + '将失效。' : '';
  return (
    impacts +
    c.nodes +
    ' 个节点当前选择此连接。原任务重试不会改用新账号。对话记录保留，不会退订或撤销提供商侧 Key。'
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
          : '可能产生提供商费用。';
    return {
      title: '允许局域网使用「' + providerName(target.connection) + '」？',
      description:
        '开启全局局域网访问后，同一网络中的设备可使用此连接问答、生成摘要及标题。' + cost,
      button: '允许使用',
    };
  }
  const button = target.kind === 'replace' ? '替换' : '删除';
  return {
    title: button + '「' + providerName(target.connection) + '」？',
    description: affected.value,
    button,
  };
});

function showConfigured(id: string) {
  query.value = '';
  addedId.value = id;
  configured.value
    ?.querySelector('[data-connection="' + id + '"]')
    ?.scrollIntoView?.({ block: 'nearest' });
}
defineExpose({ showConfigured });

function add(provider: string, name: string) {
  emit('clearError');
  if (provider === 'free') {
    void props.submit({ action: 'connect', data: { kind: 'free' } });
  } else {
    form.value = { provider, name };
  }
}

function closeForm() {
  form.value = undefined;
  emit('clearError');
}
onDeactivated(() => {
  importing.value = false;
  form.value = confirmation.value = undefined;
});

function confirm() {
  const action = confirmation.value;
  if (!action) return;
  const c = action.connection;
  confirmation.value = undefined;
  if (action.kind === 'replace') {
    emit('clearError');
    form.value = { provider: providerId(c), name: providerName(c), replacing: c };
  } else if (action.kind === 'disconnect') {
    void props.submit({ action: 'disconnect', id: c.id });
  } else {
    void props.submit({ action: 'share', id: c.id, enabled: true });
  }
}

function activate(id: string, enabled: boolean) {
  if (addedId.value === id) addedId.value = '';
  void props.submit({ action: 'activate', id, enabled });
}

function share(connection: OpenCodeConnection, enabled: boolean) {
  if (enabled) confirmation.value = { kind: 'share', connection };
  else void props.submit({ action: 'share', id: connection.id, enabled: false });
}
</script>

<template>
  <section class="space-y-5">
    <div ref="configured" class="space-y-2">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-medium">
          已配置
          <span class="ml-1 text-xs text-[var(--text-muted)]">{{ state.connections.length }}</span>
        </h4>
        <Button
          v-if="state.local"
          variant="subtle"
          size="xs"
          :disabled="busy"
          @click="
            emit('clearError');
            importing = true;
          "
        >
          <Import :size="13" /> 从本机导入
        </Button>
      </div>
      <p
        v-if="!state.connections.length"
        class="rounded-lg border border-dashed border-[var(--border-default)] px-3 py-4 text-center text-[var(--text-secondary)]"
      >
        {{ state.local ? '还没有配置提供商，从下方选择一个添加。' : '还没有配置提供商。' }}
      </p>
      <div
        v-else
        class="divide-y divide-[var(--border-default)] rounded-lg border border-[var(--border-default)]"
      >
        <article
          v-for="c in state.connections"
          :key="c.id"
          :data-connection="c.id"
          :aria-label="providerName(c)"
          class="space-y-2 p-3"
        >
          <div class="flex items-center gap-2">
            <ProviderIcon
              :provider="providerId(c)"
              :name="state.providers[c.provider] ?? c.alias"
            />
            <div class="min-w-0 flex-1">
              <h5 class="break-words text-sm font-medium">{{ providerName(c) }}</h5>
              <p class="mt-0.5 break-words text-[11px] text-[var(--text-secondary)]">
                {{ c.enabled ? method(c) : '已停用 · 配置已保留' }}
              </p>
            </div>
            <div class="ml-auto flex items-center gap-1 sm:gap-2">
              <Button
                v-if="c.enabled && ready"
                size="xs"
                variant="ghost"
                :aria-label="'查看 ' + providerName(c) + ' 的模型'"
                @click="emit('models', c.id)"
                ><ListChecks class="sm:hidden" :size="15" /><span class="hidden sm:inline"
                  >查看模型</span
                ></Button
              >
              <template v-if="state.local">
                <Switch
                  :aria-label="'启用 ' + providerName(c)"
                  :model-value="c.enabled"
                  :disabled="busy || (!ready && !c.enabled)"
                  @update:model-value="activate(c.id, $event)"
                />
                <Button
                  size="iconSm"
                  variant="ghost"
                  :disabled="busy"
                  class="hover:text-[var(--status-danger)]"
                  :aria-label="'删除 ' + providerName(c)"
                  title="删除"
                  @click="confirmation = { kind: 'disconnect', connection: c }"
                  ><Trash2 :size="14"
                /></Button>
              </template>
            </div>
          </div>
          <p
            v-if="addedId === c.id && c.enabled"
            role="status"
            class="text-[var(--status-success)]"
          >
            已添加。<button
              class="text-[var(--accent-primary)] hover:underline"
              @click="emit('models', c.id)"
            >
              选择要展示的模型 →
            </button>
          </p>
          <p v-if="c.enabled && (c.error || c.last_call_error)" class="text-[var(--status-danger)]">
            {{ DEFAULT_ERROR_MESSAGES[(c.error ?? c.last_call_error)!] }}
          </p>
          <AccountUsage
            v-if="
              c.kind === 'console' && c.enabled &&
              (state.local || settings.harness('opencode')?.models.some((m) => m.connection_id === c.id && m.available))
            "
            :connection="c"
          />
          <details class="group">
            <summary
              class="flex cursor-pointer list-none items-center gap-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <ChevronDown :size="12" class="-rotate-90 group-open:rotate-0" />{{
                state.local ? '管理连接' : '连接详情'
              }}
            </summary>
            <div class="mt-2 space-y-2 text-[var(--text-secondary)]">
              <p v-if="c.base_url" class="break-all">{{ c.base_url }}</p>
              <p v-if="c.checked_at">
                上次检测 {{ formatDateTime(c.checked_at)
                }}{{
                  !c.last_call_error && !Object.keys(c.last_success).length
                    ? ' · 本次启动后尚未调用'
                    : ''
                }}
              </p>
              <p v-if="c.kind === 'free'" class="leading-relaxed">
                {{ FREE_WARNING }}
                <a
                  href="https://opencode.ai/docs/console/models/"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="text-[var(--accent-primary)] underline"
                  >查看条款</a
                >
              </p>
              <p v-else-if="c.kind !== 'console'">费用和限额以提供商账单为准。</p>
              <div class="flex flex-wrap items-center gap-1.5">
                <label class="mr-auto flex items-center gap-2">
                  <Switch
                    :model-value="c.lan_enabled"
                    :disabled="!state.local || busy || (!c.enabled && !c.lan_enabled)"
                    :aria-label="'允许局域网使用 ' + providerName(c)"
                    @update:model-value="share(c, $event)"
                  />
                  允许局域网使用
                </label>
                <p v-if="state.local && c.kind === 'provider' && !state.providers[c.provider]">
                  如需更换此账户，请删除后从本机重新导入。
                </p>
                <Button
                  v-else-if="state.local && c.kind !== 'free' && ready"
                  variant="outline"
                  size="xs"
                  :disabled="busy"
                  @click="confirmation = { kind: 'replace', connection: c }"
                  >{{ c.error ? '重新连接' : '替换' }}</Button
                >
              </div>
            </div>
          </details>
        </article>
      </div>
    </div>

    <div v-if="state.local" class="space-y-2">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-medium">添加提供商</h4>
        <label
          class="flex h-8 min-w-0 flex-1 items-center gap-1.5 rounded-md border border-[var(--border-default)] px-2 focus-within:border-[var(--accent-primary)] sm:max-w-56"
        >
          <Search :size="14" class="shrink-0 text-[var(--text-muted)]" />
          <input
            v-model="query"
            type="search"
            placeholder="搜索名称或 ID"
            aria-label="搜索提供商"
            class="min-w-0 flex-1 outline-none"
          />
        </label>
      </div>
      <p v-if="!choices.length" class="py-4 text-center text-[var(--text-muted)]">
        没有匹配的可添加提供商。
      </p>
      <div
        v-else
        class="divide-y divide-[var(--border-default)] overflow-hidden rounded-lg border border-[var(--border-default)]"
      >
        <div v-for="item in choices" :key="item.id">
          <button
            type="button"
            :aria-label="'添加 ' + item.name"
            :disabled="busy || !ready"
            class="flex w-full items-center gap-2.5 px-3 py-2.5 text-left transition-colors hover:bg-[var(--bg-subtle)] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-60"
            @click="add(item.id, item.name)"
          >
            <ProviderIcon :provider="item.id" :name="item.name" />
            <span class="min-w-0 flex-1">
              <span class="block text-sm font-medium">{{ item.name }}</span>
              <span class="mt-0.5 block text-[11px] text-[var(--text-secondary)]">{{
                item.detail
              }}</span>
            </span>
            <span
              class="inline-flex shrink-0 items-center gap-1 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1"
            >
              <Plus :size="13" /> 添加
            </span>
          </button>
          <p
            v-if="item.id === 'free'"
            class="px-3 pb-2 text-[11px] leading-relaxed text-[var(--text-secondary)]"
          >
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
      </div>
    </div>

    <LocalProviderDialog
      v-if="importing && state.local"
      :ready="ready"
      :busy="busy"
      :error="error"
      :submit="submit"
      @clear-error="emit('clearError')"
      @close="
        importing = false;
        emit('clearError');
      "
    />
    <Dialog
      :open="!!form"
      :title="form ? (form.replacing ? '替换 ' : '添加 ') + form.name : ''"
      :prevent-close="busy"
      max-width-class="max-w-md"
      @update:open="!$event && closeForm()"
    >
      <ConnectionForm
        v-if="form"
        :provider="form.provider"
        :replacing="form.replacing"
        :state="state"
        :busy="busy"
        :error="error"
        :submit="submit"
        @close="closeForm"
      />
    </Dialog>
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

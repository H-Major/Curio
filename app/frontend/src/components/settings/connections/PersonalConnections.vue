<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch } from 'vue';
import { ChevronDown, Plus, Cable } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import InfoTooltip from '@/components/ui/InfoTooltip.vue';
import { authFailure } from '@/lib/authForms';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import { useAuthStore } from '@/stores/auth';
import { formatDateTime } from '@/lib/utils';
import { FREE_WARNING } from '@/lib/opencode';
import type { PersonalConnection, PersonalPage } from '@/types/api';
import type { Endpoint } from '@/types/auth';
import type { PersonalClient } from '@/stores/auth';
import type { AccountActions } from '../accountActions';
import { canExecute, choices } from './choices';
import ConnectionEditor from './ConnectionEditor.vue';
import LocalConnectionPicker from './LocalConnectionPicker.vue';
import CustomProviderIcon from '../CustomProviderIcon.vue';
import ProviderIcon from '@/components/modals/opencode/ProviderIcon.vue';
import SubscriptionLogin from './SubscriptionLogin.vue';
import type { LoginWindow } from './loginWindow';

const props = defineProps<{
  keysOnly?: boolean;
  nativeCount: number;
  actions: AccountActions;
  client: PersonalClient;
  page: PersonalPage;
  endpoints: Endpoint[];
  permitted: boolean;
  mayCheck: boolean;
  needsCheck: boolean;
}>();
const auth = useAuthStore();
const subscription = ref<InstanceType<typeof SubscriptionLogin>>();
const root = ref<HTMLElement>();
const harness = props.client.harness;
const { flow } = props.client.form;
const single = props.client.features?.connections === 'single';
const visible = computed(() => props.page.connections.filter(c => (c.method === 'api_key') === !!props.keysOnly));
const providerForm = flow === 'provider';
const active = computed(() => !!subscription.value?.current);
const unavailable = computed(
  () => !!props.actions.pending || props.actions.busy || active.value || auth.masked,
);
const mayAdd = computed(
  () =>
    props.permitted && choices(harness, props.page, undefined, props.client.features, props.keysOnly).length > 0,
);
const mayImport = computed(
  () =>
    props.permitted &&
    props.page.local_supported &&
    (props.keysOnly || flow !== 'callback') &&
    auth.view?.state === 'authenticated' &&
    auth.view.entry === 'local' &&
    auth.view.permissions.includes('host.manage'),
);
const importing = ref(false);
watch(mayImport, (allowed) => {
  if (!allowed) importing.value = false;
});
function startImport() {
  editor.value = undefined;
  importing.value = true;
}
type Editor = { mode: 'auth' | 'rename' | 'models'; item?: PersonalConnection };
const editor = shallowRef<Editor>();
const expanded = ref<string>();
const labels: Record<string, string> = {
  api_key: 'API Key',
  oauth: '账号登录',
  host: '需重新登录',
  anonymous: '无需密钥',
};
function serviceUrl(c: PersonalConnection) {
  return (
    c.intranet_url ||
    c.base_url ||
    (c.endpoint_id && props.endpoints.find((e) => e.id === c.endpoint_id)?.base_url)
  );
}
function destination(c: PersonalConnection) {
  if (flow === 'confirm' && c.method === 'oauth' && c.needs_reauth)
    return '请在运行 Curio 的电脑上重新登录 DeepSeek 账号，旧授权已无法直接使用。';
  if (c.intranet_url) return '内网地址：' + c.intranet_url;
  const url = serviceUrl(c);
  if (url) return url;
  if (c.endpoint_id) return '原服务地址已不可用，请替换连接。';
  if (c.pending_approval) return '请替换连接并填写服务地址。';
  if (c.kind === 'free') return FREE_WARNING;
  if (c.kind === 'provider') return props.page.providers[c.provider] ?? '原服务商不可用';
  return '';
}

function needsRepair(c: PersonalConnection) {
  return c.needs_reauth || c.pending_approval || !!c.error;
}
function canRenew(c: PersonalConnection) {
  return c.needs_reauth && (c.method !== 'oauth' || props.page.login_supported);
}

function edit(value: Editor) {
  editor.value = value;
  void nextTick(() => {
    const el = root.value?.querySelector<HTMLElement>('form');
    el?.scrollIntoView?.({ block: 'nearest' });
    el?.querySelector<HTMLElement>('input,select,button')?.focus({ preventScroll: true });
  });
}
function started(reply: PersonalPage, popup?: LoginWindow) {
  if (subscription.value) return subscription.value.accept(reply, true, popup);
  popup?.();
  if (reply.login && /^[a-zA-Z0-9_-]+$/.test(reply.login.login_id))
    void props.client.cancel(reply.login.login_id).catch(() => {});
}
watch(
  () => props.permitted,
  (allowed) => {
    if (!allowed) {
      expanded.value = undefined;
      editor.value = undefined;
      if (!props.actions.busy) props.actions.cancel();
    }
  },
  { flush: 'sync' },
);

// Authoritative revisions invalidate unsaved edits from another device.
// Never submit a cached key to a replacement endpoint.
watch(
  () => [props.page.revision, props.endpoints] as const,
  ([revision, endpoints], [last, previous]) => {
    if (
      editor.value &&
      (revision !== last || JSON.stringify(endpoints) !== JSON.stringify(previous))
    ) {
      editor.value = undefined;
      if (!props.actions.busy) props.actions.cancel();
    }
  },
);
function disconnect(c: PersonalConnection) {
  void props.actions.ask({
    title: '断开连接',
    target: c.alias,
    description:
      '会清除 Curio 里保存的这条连接和密钥，并停止它正在生成的回答。你的外部账号和 Curio 登录不受影响，之前的对话记录也会保留。',
    submit: () => props.client.disconnect(c),
  });
}
function toggle(c: PersonalConnection) {
  void props.actions.ask({
    title: c.enabled ? '停用连接' : '启用连接',
    target: c.alias,
    danger: c.enabled,
    description: c.enabled
      ? '会停止这条连接正在生成的回答，登录信息和历史对话都会保留。'
      : '仅限你自己使用。' + destination(c),
    submit: () => props.client.update(c, { enabled: !c.enabled }),
  });
}
function checkFailure(error: unknown) {
  const { code, uncertain } = authFailure(error);
  if (code) {
    switch (code) {
      case 'LOGIN_REQUIRED':
        return '登录信息或 API Key 无效，请重新授权或检查 Key 是否正确。';
      case 'MODEL_UNAVAILABLE':
        return '没有获取到可用模型，请检查账号权限或稍后再试。';
      case 'HARNESS_UNAVAILABLE':
        return '检查失败，请确认运行 Curio 的电脑上该 Harness 可以正常运行。';
      case 'CONNECTION_CHECK_TIMEOUT':
      case 'CONNECTION_CATALOG_TIMEOUT':
      case 'CONNECTION_REFRESH_TIMEOUT':
      case 'CONNECTION_PROGRAM_TIMEOUT':
      case 'CODEX_DNS_FAILED':
      case 'PROXY_UNAVAILABLE':
      case 'CODEX_UNREACHABLE':
      case 'SANDBOX_CHECK_FAILED':
        return DEFAULT_ERROR_MESSAGES[code];
    }
    if (!uncertain) return;
  }
  return '暂不确定检查结果，请刷新页面查看连接状态。';
}
function check() {
  void props.actions.ask({
    title: '检查连接',
    target: '检查你的连接状态并刷新可用模型列表',
    description: '会向服务商确认连接是否正常并更新模型列表（不会发送你的对话内容）。',
    danger: false,
    successMessage: '连接检查完成。',
    failureMessage: checkFailure,
    submit: () => props.client.check(),
  });
}
</script>

<template>
  <div ref="root" class="min-w-0 space-y-3 empty:hidden">
    <div
      v-if="
        !editor &&
        !importing &&
        !active &&
        (visible.length || nativeCount || mayAdd || mayImport)
      "
      class="flex flex-wrap items-center gap-2"
    >
      <h4
        v-if="visible.length || nativeCount"
        class="mr-auto text-sm text-[var(--text-secondary)]"
      >
        共 {{ visible.length + nativeCount }} 条连接
      </h4>
      <Button
        v-if="mayCheck"
        size="sm"
        :variant="needsCheck ? 'default' : 'ghost'"
        :disabled="unavailable"
        @click="check"
      >
        <Cable :size="14" />检查连接
      </Button>
      <Button
        v-if="mayAdd || mayImport"
        :variant="visible.length || nativeCount ? 'outline' : 'default'"
        size="sm"
        :disabled="unavailable"
        @click="edit({ mode: 'auth' })"
      >
        <Plus :size="14" />添加连接
      </Button>
    </div>
    <p
      v-if="
        !keysOnly && permitted &&
        !mayImport &&
        nativeCount === 0 &&
        !page.login_supported &&
        !page.key_supported
      "
      class="meta"
    >
      当前环境暂无可用的连接方式。
    </p>
    <p
      v-if="
        !keysOnly && permitted && flow === 'confirm' && auth.view?.entry === 'public' && !page.login_supported
      "
      class="meta"
    >
      DeepSeek 账号登录需要在运行 Curio 的电脑上完成，登录成功后即可在其他设备上使用。
    </p>
    <SubscriptionLogin
      v-if="permitted && !keysOnly"
      ref="subscription"
      :client="client"
      @changed="actions.reload()"
    />
    <LocalConnectionPicker
      v-if="importing && mayImport"
      :keys-only="keysOnly"
      :page="page"
      :actions="actions"
      :disabled="unavailable"
      @close="importing = false"
    />
    <ConnectionEditor
      v-if="editor && permitted"
      v-bind="editor"
      :keys-only="keysOnly"
      :actions="actions"
      :page="page"
      :endpoints="endpoints"
      :client="client"
      :started="started"
      @close="editor = undefined"
    >
      <div v-if="mayImport && !editor?.item" class="flex flex-wrap items-center gap-1">
        <Button size="sm" variant="outline" :disabled="unavailable" @click="startImport">
          复制本机已有账号
        </Button>
        <InfoTooltip
          label="复制本机已有账号说明"
          text="一次性保存独立连接。若要跟随原程序的登录和模型配置，请用「自动同步本机」。"
        />
      </div>
    </ConnectionEditor>
    <article
      v-for="c in visible"
      :key="c.id"
      class="space-y-2 rounded-xl border border-[var(--border-default)] px-4 py-3"
    >
      <div class="flex flex-wrap items-center gap-3">
        <div class="flex min-w-0 flex-1 basis-52 items-start gap-2">
          <CustomProviderIcon :provider="c.kind" :base-url="serviceUrl(c)">
            <ProviderIcon v-if="providerForm" :provider="c.kind" :name="c.alias" />
          </CustomProviderIcon>
          <div class="min-w-0 [overflow-wrap:anywhere]">
            <p class="flex flex-wrap items-baseline gap-x-2 font-medium">
              {{ c.alias }}
              <span
                v-if="!c.alias.includes(labels[c.method]) && c.method !== 'host'"
                class="text-xs font-normal text-[var(--text-secondary)]"
                >{{ labels[c.method] ?? '个人授权' }}</span
              >
            </p>
            <p v-if="c.masked_identity" class="meta">{{ c.masked_identity }}</p>
            <p class="meta">
              <span v-if="!c.enabled">已停用 · </span>
              <span :class="needsRepair(c) && 'text-[var(--status-warning)]'">
                {{
                  c.needs_reauth
                    ? '需重新授权'
                    : c.pending_approval
                      ? '该地址暂未生效，请重新保存或替换连接'
                      : c.error === 'HARNESS_UNAVAILABLE'
                        ? '当前版本暂不支持此连接方式，请替换或断开'
                        : c.error
                          ? '连接异常，请点「检查连接」'
                          : c.verified
                            ? '已验证'
                            : '未验证'
                }}
              </span>
            </p>
          </div>
        </div>
        <fieldset
          v-if="permitted"
          class="controls min-w-0"
          :disabled="unavailable || !!editor || importing"
        >
          <Button
            v-if="!single && (c.enabled || canExecute(c))"
            size="sm"
            :variant="c.enabled ? 'ghost' : 'outline'"
            @click="toggle(c)"
            >{{ c.enabled ? '停用连接' : '启用连接' }}</Button
          >
          <Button
            v-if="(single || needsRepair(c)) && choices(harness, page, c, client.features, keysOnly).length"
            size="sm"
            :variant="needsRepair(c) ? 'outline' : 'ghost'"
            @click="edit({ mode: 'auth', item: c })"
            >{{ canRenew(c) ? '重新授权' : '替换连接' }}</Button
          >
          <Button
            size="sm"
            variant="ghost"
            :aria-expanded="expanded === c.id"
            :aria-label="'管理连接 ' + c.alias"
            @click="expanded = expanded === c.id ? undefined : c.id"
          >
            管理连接 <ChevronDown :size="14" :class="expanded === c.id && 'rotate-180'" />
          </Button>
        </fieldset>
        <Button
          v-else
          size="sm"
          variant="destructiveOutline"
          :disabled="unavailable"
          @click="disconnect(c)"
          >断开连接</Button
        >
      </div>
      <p v-if="destination(c)" class="meta">{{ destination(c) }}</p>
      <p v-if="c.balance" class="meta">
        余额 {{ c.balance.amount }} {{ c.balance.currency }} ·
        {{ formatDateTime(c.balance.checked_at) }}
      </p>
      <p v-else-if="flow === 'confirm' && c.kind !== 'custom'" class="meta">暂未查到余额信息。</p>
      <fieldset
        v-if="permitted && expanded === c.id"
        class="controls min-w-0 border-t border-[var(--border-default)] pt-2"
        :disabled="unavailable || !!editor || importing"
      >
        <Button
          v-if="!single && !providerForm"
          size="sm"
          variant="ghost"
          @click="edit({ mode: 'rename', item: c })"
          >改名</Button
        >
        <Button
          v-if="
            client.features?.custom_endpoint &&
            !providerForm &&
            c.kind === 'custom' &&
            !c.needs_reauth &&
            !c.pending_approval
          "
          size="sm"
          variant="ghost"
          @click="edit({ mode: 'models', item: c })"
          >编辑模型</Button
        >
        <Button
          v-if="!single && !needsRepair(c) && choices(harness, page, c, client.features, keysOnly).length"
          size="sm"
          variant="ghost"
          @click="edit({ mode: 'auth', item: c })"
          >替换连接</Button
        >
        <Button class="ml-auto" size="sm" variant="destructiveOutline" @click="disconnect(c)"
          >断开连接</Button
        >
      </fieldset>
    </article>
  </div>
</template>

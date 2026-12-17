<script setup lang="ts">
import { computed, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import { GO_WARNING } from '@/lib/opencode';
import type { OpenCodeCommand, OpenCodeConnection, OpenCodeState } from '@/types/opencode';

const props = defineProps<{
  provider: string;
  replacing?: OpenCodeConnection;
  state: OpenCodeState;
  busy: boolean;
  error?: string;
  submit: (command: OpenCodeCommand) => Promise<boolean>;
}>();
const emit = defineEmits<{ close: [] }>();
const account = computed(() => props.provider === 'console');
const custom = computed(() => props.provider === 'custom');
const alias = ref(props.replacing?.alias ?? '');
const baseURL = ref(props.replacing?.base_url ?? '');
const modelId = ref(props.replacing?.model_id ?? '');
const useKey = ref(props.replacing?.method === 'key');
const password = ref<HTMLInputElement | null>(null);
const form = ref<HTMLFormElement>();
const confirmed = ref(false);
function destination(value: string) {
  try {
    const url = new URL(value);
    if (url.username || url.password || url.hash || url.search) return null;
    if (
      url.protocol === 'https:' ||
      (url.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname))
    )
      return { host: url.host, address: url.origin + url.pathname.replace(/\/+$/, '') };
  } catch {
    /* 用户输入过程中尚未形成有效的 URL。 */
  }
  return null;
}
const target = computed(() => destination(baseURL.value.trim()));
const host = computed(() => target.value?.host);
const duplicate = computed(
  () =>
    !account.value &&
    props.state.connections.some(
      (c) =>
        c.id !== props.replacing?.id &&
        (custom.value
          ? c.kind === 'custom' &&
            c.base_url &&
            destination(c.base_url)?.address === target.value?.address
          : c.provider === props.provider),
    ),
);

function clear() {
  if (password.value) password.value.value = '';
  confirmed.value = false;
}
watch([baseURL, useKey], clear, { flush: 'sync' });
watch(host, (_, previous) => {
  if (previous && alias.value === previous) alias.value = '';
});

onMounted(() => {
  const first = form.value?.querySelector<HTMLInputElement>(
    'input[type="url"],input[type="radio"]:checked',
  );
  (first ?? password.value)?.focus({ preventScroll: true });
});
onDeactivated(clear);
onBeforeUnmount(clear);

async function connect() {
  if (props.busy || duplicate.value || (custom.value && (!host.value || !confirmed.value))) return;
  const options = { alias: alias.value.trim(), replace_id: props.replacing?.id };
  if (account.value && !useKey.value) {
    if (await props.submit({ action: 'login', data: { kind: 'console', ...options } }))
      emit('close');
    return;
  }
  // 只在专用请求发送前读取密码框，避免进入普通设置、事件参数和持久状态。
  const key = password.value?.value.trim() || undefined;
  clear();
  const success = await props.submit({
    action: 'connect',
    data: {
      ...options,
      key,
      kind: account.value ? 'console' : custom.value ? 'custom' : 'provider',
      ...(custom.value
        ? { base_url: baseURL.value.trim(), model_id: modelId.value.trim() }
        : account.value
          ? {}
          : { provider: props.provider }),
    },
  });
  if (success) emit('close');
}
</script>

<template>
  <form ref="form" class="space-y-3 text-xs" autocomplete="off" @submit.prevent="connect">
    <template v-if="account">
      <p class="leading-relaxed text-[var(--text-secondary)]">
        在授权页选择工作区，或填写该工作区的 Key。Go 订阅与 Zen 按量模型共用此连接。{{ GO_WARNING }}
      </p>
      <div class="flex gap-4">
        <label><input v-model="useKey" type="radio" :value="false" /> 网页授权</label>
        <label><input v-model="useKey" type="radio" :value="true" /> 工作区 API Key</label>
      </div>
    </template>
    <template v-if="custom">
      <label class="block space-y-1">
        <span>Base URL</span>
        <Input
          v-model="baseURL"
          type="url"
          required
          maxlength="512"
          placeholder="https://api.example.com/v1"
        />
      </label>
      <label class="block space-y-1">
        <span>模型 ID</span>
        <Input v-model="modelId" required maxlength="256" placeholder="服务商提供的模型标识" />
      </label>
      <p class="leading-relaxed text-[var(--text-secondary)]">
        使用 HTTPS 或本机 HTTP 地址。地址中请勿包含密钥、查询或片段。
      </p>
    </template>
    <p v-if="duplicate" role="alert" class="text-[var(--status-warning)]">
      此提供商已有连接。如需更换账号，请使用原连接的「替换」。
    </p>
    <template v-else>
      <label class="block space-y-1">
        <span>{{ account ? '工作区别名' : '连接别名' }}（可选）</span>
        <Input v-model="alias" maxlength="64" placeholder="方便识别费用来源，请勿填写密钥" />
      </label>
      <label v-if="!account || useKey" class="block space-y-1">
        <span>API Key{{ custom ? '（可选）' : '' }}</span>
        <input
          ref="password"
          type="password"
          :required="!custom"
          maxlength="8192"
          autocomplete="new-password"
          :disabled="busy"
          placeholder="提交后清空"
          class="block h-9 w-full rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 text-sm"
        />
      </label>
      <label v-if="custom && host" class="flex items-start gap-2 break-all">
        <input v-model="confirmed" type="checkbox" required class="mt-0.5" />
        <span
          >确认将此连接的凭据及后续选用它的请求发送给 <b>{{ host }}</b></span
        >
      </label>
      <p class="leading-relaxed text-[var(--text-secondary)]">
        凭据由本机独立的 OpenCode
        环境保存。读取模型目录不会试发问题，仍需在首次使用时确认权限与费用。
      </p>
    </template>
    <p v-if="error" role="alert" class="leading-relaxed text-[var(--status-danger)]">{{ error }}</p>
    <div class="flex flex-wrap gap-2">
      <Button
        size="sm"
        type="submit"
        :disabled="busy || duplicate || (custom && (!confirmed || !host))"
      >
        {{ busy ? '正在连接…' : account && !useKey ? '获取授权码' : '连接并读取模型' }}
      </Button>
      <Button size="sm" variant="ghost" :disabled="busy" @click="emit('close')">取消</Button>
    </div>
  </form>
</template>

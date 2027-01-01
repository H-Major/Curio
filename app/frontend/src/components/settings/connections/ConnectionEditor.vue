<script setup lang="ts">
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { computed, onScopeDispose, ref, useId, watch } from 'vue';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import { browserLogin, type NewConnection } from '@/lib/personal';
import type { PersonalClient } from '@/stores/auth';
import type { PersonalConnection, PersonalPage } from '@/types/api';
import type { Endpoint } from '@/types/auth';
import type { AccountActions } from '../accountActions';
import { useAuthStore } from '@/stores/auth';
import { choices } from './choices';
import DeviceNotice from './DeviceNotice.vue';
import { reserveLoginWindow, type LoginWindow } from './loginWindow';

const props = defineProps<{
  keysOnly?: boolean;
  page: PersonalPage;
  client: PersonalClient;
  actions: AccountActions;
  endpoints: Endpoint[];
  mode: 'auth' | 'rename' | 'models';
  item?: PersonalConnection;
  started: (reply: PersonalPage, popup?: LoginWindow) => void;
}>();
const emit = defineEmits<{ close: [] }>();
const auth = useAuthStore();
const harness = props.client.harness;
const item = props.item;
const page = props.page;
const methods = choices(harness, page, item, props.client.features, props.keysOnly);
const { flow } = props.client.form;
const single = props.client.features?.connections === 'single';
const providerForm = flow === 'provider';
const customModels = flow === 'confirm' || flow === 'generic';
const previousKind =
  item?.method === 'oauth' || item?.method === 'host'
    ? 'login'
    : flow === 'device' && item?.method === 'api_key'
      ? 'api_key'
      : item?.kind;
const selected = ref(methods.find((m) => m.kind === previousKind)?.kind ?? methods[0]?.kind);
const choice = computed(() => methods.find((m) => m.kind === selected.value));
const noticeId = useId();
const deviceOnly = ref(false);
const localBrowser = computed(
  () => selected.value === 'login' && auth.view?.entry === 'local' && !!browserLogin(harness),
);
const preferBrowser = computed(() => localBrowser.value && !deviceOnly.value);
let popup: LoginWindow | undefined;
const alias = ref(single ? '' : (item?.alias ?? ''));
const endpoint = ref(
  item?.base_url ?? props.endpoints.find((e) => e.id === item?.endpoint_id)?.base_url ?? '',
);
const provider = ref(item?.kind === 'provider' ? item.provider : '');
const key = ref<HTMLInputElement>();
const providers = Object.entries(page.providers).filter(
  ([id]) =>
    !page.connections.some((c) => c.id !== item?.id && c.kind === 'provider' && c.provider === id),
);
const usingKey = computed(() => selected.value !== 'login' && selected.value !== 'free');
const destination = computed(() => endpoint.value.trim().replace(/\/+$/, ''));
const protocol = ref(item?.protocol ?? 'openai_chat');
const empty = () => ({ id: '', label: '', limit: '' });
const rows = ref(
  item?.models?.length
    ? item.models.map((m) => ({
        id: m.id,
        label: m.label ?? '',
        limit: String(m.context_window ?? ''),
      }))
    : [empty()],
);
const original = new Map((item?.models ?? []).map((m) => [m.id, m]));
const next = ref(item?.catalog?.next_cursor);
const loading = ref(false);
async function loadMore() {
  if (!item || !next.value || loading.value) return;
  loading.value = true;
  try {
    const page = await props.client.models(item, next.value);
    if (disposed || props.item?.id !== item.id || props.item.revision !== item.revision) return;
    if (page.catalog.revision !== item.catalog?.revision) throw new Error();
    for (const model of page.models) {
      original.set(model.id, model);
      rows.value.push({
        id: model.id,
        label: model.label ?? '',
        limit: String(model.context_window ?? ''),
      });
    }
    next.value = page.catalog.next_cursor;
    error.value = '';
  } catch {
    if (!disposed) error.value = '读取模型失败，已保留修改。请重试或重新打开这条连接。';
    return false;
  } finally {
    loading.value = false;
  }
  return true;
}
const migratedModels = computed(() => {
  if (!providerForm || item?.kind !== 'custom' || selected.value !== 'custom') return '';
  if (item.models.length && rows.value[0].id !== item.models[0].id)
    return '第 1 个模型 ID 已改，保存后只会保留你刚填的模型，原来的思考强度设置会重置。';
  return '如果服务地址和第 1 个模型 ID 与原来一致，会自动保留你之前的模型列表和思考强度设置。';
});
const target = computed(() => {
  if (selected.value === 'provider') return providers.find(([id]) => id === provider.value)?.[1];
  if (selected.value !== 'custom') return choice.value?.title;
  if (!destination.value) return;
  return (
    destination.value.replace(/\/+$/, '') +
    (protocol.value === 'anthropic_messages' ? '/v1/messages' : '/chat/completions')
  );
});
// Suggest a recognizable name without deriving it from a key, identity or endpoint URL.
const suggestedAlias = computed(() => {
  if (single || selected.value === 'free' || props.mode !== 'auth') return '';
  const title = selected.value === 'provider' && target.value ? target.value : choice.value?.title;
  const base = (title || '个人连接').replace(/^登录 /, '').slice(0, 54);
  const used = new Set(page.connections.filter((c) => c.id !== item?.id).map((c) => c.alias));
  let name = base;
  for (let i = 2; used.has(name); i++) name = base + ' ' + i;
  return name;
});
const error = ref('');
let generation = 0;
function clear() {
  generation++;
  if (key.value) key.value.value = '';
}
watch(
  [selected, endpoint, provider, protocol, deviceOnly],
  () => {
    clear();
    error.value = '';
  },
  { flush: 'sync' },
);
let disposed = false;
onScopeDispose(() => {
  disposed = true;
  popup?.();
  clear();
});

async function save() {
  if (props.actions.busy || auth.masked || loading.value) return;
  // A new ID must not silently overwrite a row on an unloaded page.
  const adding = props.mode === 'models' && rows.value.some((row) => !original.has(row.id));
  if (adding || (props.mode === 'auth' && selected.value === 'custom' && customModels)) {
    while (next.value) if (!(await loadMore()) || disposed) return;
    if (auth.masked || props.actions.busy) return;
  }
  const aliasValue = alias.value.trim() || suggestedAlias.value;
  if (!single && selected.value !== 'free' && props.mode !== 'models' && !aliasValue) {
    error.value = '请填写连接名称。';
    return;
  }
  const models = rows.value.map((m) => ({
    id: m.id,
    label: m.label.trim() || null,
    context_window: m.limit ? Number(m.limit) : null,
  }));
  if (props.mode === 'models' || (props.mode === 'auth' && selected.value === 'custom')) {
    const seen = new Set<string>();
    for (const [index, { id }] of models.entries()) {
      if (!id.trim() || /[\p{Cc}\p{Cs}]/u.test(id) || seen.has(id)) {
        error.value =
          '第 ' + (index + 1) + ' 个模型 ID ' + (seen.has(id) ? '重复。' : '为空或含控制字符。');
        return;
      }
      seen.add(id);
    }
  }
  if (item && props.mode !== 'auth') {
    const ids = new Set(models.map((m) => m.id));
    const upsert = models.filter((m) => {
      const prev = original.get(m.id);
      return (
        !prev ||
        m.label !== (prev.label ?? null) ||
        m.context_window !== (prev.context_window ?? null)
      );
    });
    const remove = [...original.keys()].filter((id) => !ids.has(id));
    if (props.mode === 'models' && !upsert.length && !remove.length) return emit('close');
    const change =
      props.mode !== 'models'
        ? { alias: aliasValue }
        : item.catalog
          ? { model_changes: { upsert, remove } }
          : { models };
    void props.actions.ask({
      title: props.mode === 'models' ? '更新模型列表' : '修改连接名称',
      target: item.alias,
      danger: false,
      description:
        props.mode === 'models'
          ? '移除已有的模型后，之前选过它的对话需要重选模型。'
          : '这个名称只有你自己看得到，方便区分不同账号。',
      submit: async () => {
        await props.client.update(item, change);
        if (!disposed) emit('close');
      },
    });
    return;
  }
  const kind = choice.value?.kind,
    address = target.value;
  if (!kind || !address) {
    error.value = '请先选择要连接的服务。';
    return;
  }
  const expected = generation;
  const submit = async () => {
    if (
      disposed ||
      auth.masked ||
      expected !== generation ||
      address !== target.value ||
      kind !== selected.value
    )
      throw new Error();
    const secret = props.keysOnly ? key.value?.value.trim() : undefined;
    if (props.keysOnly && !secret) { error.value = '请填写 API Key。'; return; }
    clear();
    let data: NewConnection;
    if (kind === 'login') data = { kind, prefer_browser: preferBrowser.value };
    else if (kind === 'free') data = { kind };
    else if (kind === 'custom') {
      data = {
        kind,
        key: secret || undefined,
        base_url: destination.value,
        protocol: protocol.value,
        models: providerForm ? models.slice(0, 1) : models,
      };
    } else {
      if (!secret) throw new Error();
      data =
        kind === 'provider'
          ? { kind, provider: provider.value, key: secret }
          : { kind, key: secret };
    }
    const request = props.client.create(page.revision, aliasValue || address, data, item);
    // Reserve during the trusted confirmation click, before the first await.
    if (preferBrowser.value) popup = reserveLoginWindow();
    try {
      const reply = await request;
      if (kind === 'login') props.started(reply, popup);
      popup = undefined;
    } finally {
      popup?.();
      popup = undefined;
    }
    if (!disposed) emit('close');
  };
  if (kind === 'custom' && !item) {
    await props.actions.run(submit);
    return;
  }
  const title = kind === 'login' ? '开始授权' : item ? '替换连接' : '添加连接';
  const targetName = aliasValue && aliasValue !== address ? aliasValue + ' · ' + address : address;
  void props.actions
    .ask({
      title,
      target: targetName,
      danger: !!item,
      // The subscription panel refreshes after completion. Reading while
      // the new tab hides this one would dispose its only transaction.
      reloadAfterSubmit: kind !== 'login',
      description:
        (item
          ? '替换后会停用旧连接并停止它正在生成的回答，历史对话会保留。'
          : '添加后只供你自己的账号在各设备上使用。') +
        choice.value!.detail +
        migratedModels.value,
      cancel: clear,
      submit,
    })
    .then(() => {
      if (!props.actions.pending) clear();
      else if (expected !== generation && !disposed) props.actions.cancel();
    });
}
</script>
<template>
  <form
    class="space-y-3 rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3"
    autocomplete="off"
    @submit.prevent="save"
  >
    <div v-if="mode === 'auth' && !methods.length" class="controls">
      <slot />
      <Button size="sm" variant="ghost" @click="emit('close')">取消</Button>
    </div>
    <fieldset v-else class="min-w-0 space-y-3" :disabled="actions.busy || !!actions.pending">
      <legend class="mb-2 font-semibold break-words">{{ item?.alias ?? '添加个人连接' }}</legend>
      <slot />
      <template v-if="mode === 'auth'">
        <label v-if="methods.length > 1"
          >连接方式
          <select
            v-model="selected"
            class="curio-select"
            :aria-describedby="choice?.notice ? noticeId : undefined"
          >
            <option v-for="m in methods" :key="m.kind" :value="m.kind">{{ m.title }}</option>
          </select>
        </label>
        <p v-else>{{ choice?.title }}</p>
        <p v-if="selected === 'custom' && !keysOnly" class="meta">此处仅添加免密服务。需要密钥时请前往「API Key 管理」。</p>
        <p class="meta">
          {{ choice?.detail }}
          <a
            v-if="selected === 'free'"
            href="https://opencode.ai/docs/console/models/"
            target="_blank"
            rel="noopener noreferrer"
            class="underline"
            >查看适用条件</a
          >
        </p>
        <Alert v-if="preferBrowser" :id="noticeId" variant="info" role="note">
          确认后会自动打开 ChatGPT 官方网页登录，无需打开设备码登录。如果本机登录端口被占用，会自动改用设备码方式。
        </Alert>
        <DeviceNotice v-else-if="choice?.notice" :id="noticeId" :harness="harness" />
        <Button v-if="localBrowser" size="sm" variant="outline" @click="deviceOnly = !deviceOnly">
          {{ deviceOnly ? '改用网页登录' : '改用设备码登录' }}
        </Button>
      </template>
      <label v-if="mode === 'rename' || (mode === 'auth' && !single && selected !== 'free')"
        >连接名称{{ mode === 'auth' ? '（选填）' : '' }}
        <Input
          v-model="alias"
          :required="mode === 'rename'"
          maxlength="64"
          :placeholder="suggestedAlias || '起个名字，方便区分不同账号'"
        />
      </label>
      <label v-if="mode === 'auth' && selected === 'provider'"
        >选择官方服务商
        <select v-model="provider" class="curio-select" required>
          <option disabled value="">选择服务商</option>
          <option v-for="[id, name] in providers" :key="id" :value="id">{{ name }}</option>
        </select>
      </label>
      <template v-if="mode === 'auth' && selected === 'custom'">
        <label v-if="customModels"
          >接口格式
          <select v-model="protocol" class="curio-select">
            <option value="openai_chat">OpenAI 兼容格式（Chat Completions）</option>
            <option value="anthropic_messages">Anthropic 格式（Messages）</option>
          </select>
        </label>
        <label>服务地址
          <Input
            v-model="endpoint"
            type="url"
            placeholder="https://api.example.org/v1"
            maxlength="2048"
            required
          />
        </label>
        <template v-if="migratedModels">
          <p class="meta">{{ migratedModels }}</p>
          <details v-if="item && item.models.length > 1">
            <summary>查看{{ next ? "已加载的" : "原有的" }} {{ rows.length }} 个模型</summary>
            <ul class="break-all">
              <li v-for="(model, i) in rows" :key="i" class="flex items-center gap-2">
                <ModelIcon :model="{ native_id: model.id, label: model.label }" />{{ model.id }}
              </li>
            </ul>
            <Button v-if="next" size="sm" variant="ghost" :disabled="loading" @click="loadMore">
              加载更多模型
            </Button>
          </details>
        </template>
      </template>
      <template v-if="mode === 'models' || (mode === 'auth' && selected === 'custom')">
        <div
          v-for="(m, index) in providerForm ? rows.slice(0, 1) : rows"
          :key="index"
          class="flex flex-wrap items-end gap-2"
        >
          <ModelIcon :model="{ native_id: m.id, label: m.label }" class="mb-2" />
          <label class="min-w-28 flex-1"
            >模型 ID<Input v-model="m.id" required
          /></label>
          <template v-if="customModels">
            <label class="min-w-24 flex-1"
              >显示名<Input v-model="m.label" maxlength="64" placeholder="选填"
            /></label>
            <label class="min-w-24 flex-1"
              >最大上下文（tokens）<Input
                v-model="m.limit"
                type="number"
                :min="1"
                :max="100000000"
                placeholder="选填，如 128000"
            /></label>
            <Button v-if="rows.length > 1" size="sm" variant="ghost" @click="rows.splice(index, 1)"
              >移除</Button
            >
          </template>
        </div>
        <Button v-if="next && customModels" size="sm" variant="ghost" :disabled="loading" @click="loadMore">
          加载更多模型
        </Button>
        <Button
          v-if="customModels"
          variant="outline"
          size="sm"
          @click="rows.push(empty())"
          >添加模型</Button
        >
      </template>
      <template v-if="mode === 'auth' && keysOnly && usingKey && target">
        <p class="break-all">API Key 只会发往 {{ target }}</p>
        <label
          >API Key
          <input
            ref="key"
            type="password"
            class="curio-input"
            required
            autocomplete="off"
            autocapitalize="none"
            spellcheck="false"
            maxlength="8192"
          />
        </label>
        <p class="meta">保存后会加密存放，不再显示原文。请填写 AI 服务商的 API Key。</p>
      </template>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="controls">
        <Button type="submit" size="sm" :disabled="mode === 'auth' && !target">{{
          mode === 'auth' && selected === 'login' ? '继续授权' : '保存连接'
        }}</Button>
        <Button size="sm" variant="ghost" @click="emit('close')">取消</Button>
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
label {
  display: block;
  min-width: 0;
  overflow-wrap: anywhere;
}
select,
input {
  display: block;
  margin-top: 4px;
  width: 100%;
  min-width: 0;
  min-height: 44px;
  font-size: 16px;
  padding: 8px 10px;
}
select {
  padding-right: 2rem;
}
</style>

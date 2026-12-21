<script setup lang="ts">
import { computed, ref } from 'vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import type { DshConnection, DshCommand, DshKind, Protocol } from '@/types/dsh';

const props = defineProps<{
  kind: DshKind;
  connection?: DshConnection;
  mode: 'models' | 'rename' | 'auth';
  busy: boolean;
  submit: (cmd: DshCommand) => Promise<boolean>;
}>();
const emit = defineEmits<{ close: [] }>();
const current = props.connection;
const alias = ref(current?.alias ?? '');
const secret = ref('');
const protocol = ref<Protocol>(current?.protocol ?? 'openai_chat');
const base = ref(current?.base_url ?? '');
const target = computed(
  () =>
    base.value.trim().replace(/\/+$/, '') +
    (protocol.value === 'openai_chat' ? '/chat/completions' : '/v1/messages'),
);
const empty = () => ({ id: '', label: '', limit: '' });
const models = ref(
  current?.models.map((m) => ({
    id: m.id,
    label: m.label ?? '',
    limit: String(m.context_window ?? ''),
  })) ?? [empty()],
);
const modelData = computed(() =>
  models.value.map((m) => ({
    id: m.id.trim(),
    label: m.label.trim() || null,
    context_window: m.limit ? Number(m.limit) : null,
  })),
);
async function save() {
  if (props.busy || !alias.value.trim()) return;
  const data = { alias: alias.value.trim(), replace_id: current?.id };
  const key = secret.value.trim();
  let cmd: DshCommand;
  if (current && props.mode !== 'auth')
    cmd = {
      action: 'edit',
      id: current.id,
      data: props.mode === 'rename' ? { alias: data.alias } : { models: modelData.value },
    };
  else if (props.kind === 'account') cmd = { action: 'login/start', data };
  else if (props.kind === 'api_key')
    cmd = { action: 'connections', data: { ...data, kind: 'api_key', key } };
  else
    cmd = {
      action: 'connections',
      data: {
        ...data,
        kind: 'custom',
        key: key || undefined,
        protocol: protocol.value,
        base_url: base.value.trim(),
        models: modelData.value,
      },
    };
  secret.value = '';
  if (await props.submit(cmd)) emit('close');
}
</script>

<template>
  <form class="space-y-2 rounded-md bg-[var(--bg-subtle)] p-3" @submit.prevent="save">
    <Input
      v-if="mode !== 'models'"
      v-model="alias"
      aria-label="连接名称"
      placeholder="连接名称"
      autocomplete="off"
      required
      maxlength="60"
    />
    <template v-if="kind === 'custom' && mode !== 'rename'">
      <template v-if="!current">
        <select
          v-model="protocol"
          class="w-full rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2"
          aria-label="接口格式"
        >
          <option value="openai_chat">OpenAI 兼容格式（Chat Completions）</option>
          <option value="anthropic_messages">Anthropic 格式（Messages）</option>
        </select>
        <Input
          v-model="base"
          type="url"
          required
          autocomplete="off"
          aria-label="服务地址"
          :placeholder="
            protocol === 'openai_chat'
              ? '服务地址，如 http://127.0.0.1:8000/v1'
              : '服务地址，如 https://example.com（末尾不要带 /v1）'
          "
        />
      </template>
      <p v-if="base" class="break-all">请求将发往 {{ target }}</p>
      <p v-if="base.startsWith('http://')">HTTP 不加密，仅限本机或可信内网地址。</p>
      <template v-if="mode === 'models' || !current">
        <div v-for="(m, i) in models" :key="i" class="flex flex-wrap items-center gap-2">
          <Input
            v-model="m.id"
            class="min-w-28 flex-1"
            aria-label="模型 ID"
            placeholder="模型 ID"
            required
            maxlength="256"
          />
          <Input
            v-model="m.label"
            class="min-w-24 flex-1"
            aria-label="显示名"
            placeholder="显示名（选填）"
            maxlength="60"
          />
          <Input
            v-model="m.limit"
            class="min-w-28 flex-1"
            aria-label="最大上下文（tokens）"
            type="number"
            :min="1"
            :max="100000000"
            placeholder="最大上下文 tokens（选填）"
          />
          <Button
            v-if="models.length > 1"
            type="button"
            size="xs"
            variant="ghost"
            @click="models.splice(i, 1)"
            >移除</Button
          >
        </div>
        <Button type="button" variant="outline" size="xs" @click="models.push(empty())"
          >添加模型</Button
        >
      </template>
    </template>
    <template v-if="mode === 'auth'">
      <p v-if="kind === 'account'">在官方页面授权后，回来核对账号。</p>
      <template v-else>
        <p>
          {{
            kind === 'api_key'
              ? '密钥仅用于 DeepSeek 官方服务。'
              : '密钥仅用于此地址。免密钥服务请留空。'
          }}
        </p>
        <Input
          v-model="secret"
          type="password"
          aria-label="API Key"
          autocomplete="new-password"
          placeholder="API Key"
          :required="kind === 'api_key'"
          maxlength="2048"
        />
      </template>
      <p v-if="current">
        {{
          kind === 'account'
            ? '请登录原账号。使用其他账号时请另建连接。'
            : '更换密钥后，原模型选择可能需要重新设置。'
        }}
      </p>
    </template>
    <div class="flex gap-2">
      <Button type="submit" size="sm" :disabled="busy || !alias.trim()">{{
        mode === 'auth' && kind === 'account' ? '开始登录' : '保存'
      }}</Button>
      <Button type="button" size="sm" variant="ghost" :disabled="busy" @click="emit('close')"
        >取消</Button
      >
    </div>
  </form>
</template>

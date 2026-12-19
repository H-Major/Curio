<script setup lang="ts">
import { computed, ref } from 'vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import { previewDsh, useSettingsStore } from '@/stores/settings';
import type { ApiErrorCode } from '@/types/api';
import type { DshState, DshCommand, DshKind, DshConnection, DshImport } from '@/types/dsh';
import ConnectionEditor from './ConnectionEditor.vue';

const props = defineProps<{
  state: DshState;
  ready: boolean;
  busy: boolean;
  submit: (cmd: DshCommand) => Promise<boolean>;
}>();
const emit = defineEmits<{ models: [] }>();
const names = { account: 'DeepSeek 账号', api_key: '官方 API Key', custom: '自定义服务' };
const choices = { account: '登录 DeepSeek 账号', api_key: '填写 API Key', custom: '自定义连接' };
const editor = ref<{
  kind: DshKind;
  mode: 'auth' | 'models' | 'rename';
  connection?: DshConnection;
}>();
const removing = ref('');
const loading = ref(false);
const preview = ref<(DshImport & { alias: string })[]>();
const message = ref('');
const login = computed(() => props.state.login);
const busy = computed(() => props.busy || loading.value || !!login.value.login_id);
const settings = useSettingsStore();
function uses(c: DshConnection) {
  const s = settings.globalSettings;
  const modelIds = new Set(
    settings
      .harness('dsh')
      ?.models.filter((m) => m.connection_id === c.id)
      .map((m) => m.id),
  );
  return [
    ['默认问答', s.harness_preferences?.dsh?.model],
    ['标题辅助', s.title_config?.model],
    ['分支摘要', s.branch_summary?.model],
  ]
    .filter(([, id]) => id && modelIds.has(id))
    .map(([title]) => title)
    .join('、');
}
function close() {
  preview.value = undefined;
  editor.value = undefined;
  removing.value = '';
  message.value = '';
}
function edit(
  kind: DshKind,
  mode: 'auth' | 'models' | 'rename' = 'auth',
  connection?: DshConnection,
) {
  close();
  editor.value = { kind, mode, connection };
}
async function show() {
  if (busy.value) return;
  close();
  loading.value = true;
  try {
    const result = await previewDsh();
    preview.value = result.items.map((i) => ({
      ...i,
      alias:
        props.state.connections.find((c) => c.id === i.existing_id)?.alias ??
        i.profile.slice(0, 60),
    }));
  } catch (e) {
    message.value = e instanceof Error ? e.message : '读取失败，请重试。';
  } finally {
    loading.value = false;
  }
}
async function add(i: DshImport & { alias: string }) {
  if (!i.candidate_id || !i.alias.trim()) return;
  const ok = await props.submit({
    action: 'imports/confirm',
    data: {
      candidate_id: i.candidate_id,
      alias: i.alias.trim(),
      replace_id: i.existing_id || undefined,
    },
  });
  if (ok) preview.value = preview.value?.filter((x) => x !== i);
  else {
    preview.value = undefined;
    message.value = '请重新从本机导入，核对配置后再试。';
  }
}
function status(c: DshConnection) {
  if (!c.enabled) return '已停用';
  if (c.error) return DEFAULT_ERROR_MESSAGES[c.error as ApiErrorCode] || '连接异常，请重新检测';
  if (c.verified) return '已验证问答';
  return c.auth_status === 'authenticated' ? '身份已核实，待验证问答' : '配置已保存，待验证问答';
}
</script>
<template>
  <section class="space-y-3 rounded-lg border border-[var(--border-default)] p-3.5">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h4 class="text-sm font-semibold text-[var(--text-primary)]">我的连接</h4>
      <Button size="sm" :disabled="!ready || busy" @click="show">{{
        loading ? '正在读取…' : '从本机导入'
      }}</Button>
    </div>
    <p v-if="!ready">选择程序后即可添加账号、密钥或自定义服务。</p>
    <p v-if="state.lan_enabled" class="text-[var(--status-warning)]">
      局域网免密码访问已开启。能访问工作台的设备都可管理程序、连接和模型。系统沙箱可用时，远端可使用所有已启用的连接，包括新增连接，可能产生费用。{{
        state.lan_paused ? '当前系统沙箱不可用，远端调用已暂停。' : ''
      }}
    </p>
    <p v-if="message" role="alert">{{ message }}</p>
    <div v-if="preview" class="space-y-2 rounded-md bg-[var(--bg-subtle)] p-3">
      <p v-if="!preview.length">没有更多可添加的配置。也可以在下方单独登录或填写。</p>
      <p v-else>只读引用选中的本机授权。更换账号、密钥或地址后需要重新核对。</p>
      <div
        v-for="(i, n) of preview"
        :key="i.candidate_id || n"
        class="space-y-1 break-all border-t border-[var(--border-default)] pt-2"
      >
        <strong>{{ i.profile }}</strong> · {{ names[i.kind] }}
        {{ i.masked_identity || (i.kind === 'custom' && !i.unavailable_reason ? '无需密钥' : '') }}
        <p v-if="i.base_url">
          {{ i.protocol === 'openai_chat' ? 'OpenAI Chat Completions' : 'Anthropic Messages' }} ·
          {{ i.base_url }}
        </p>
        <p v-if="i.models.length">模型 · {{ i.models.map((m) => m.id).join('、') }}</p>
        <p v-if="i.unavailable_reason">{{ i.unavailable_reason }}</p>
        <div v-else class="flex items-center gap-2">
          <Input v-model="i.alias" maxlength="60" aria-label="导入连接名称" />
          <Button size="xs" :disabled="busy || !i.alias.trim()" @click="add(i)">{{
            i.existing_id ? '重新核对并更新' : '添加'
          }}</Button>
        </div>
      </div>
      <Button size="xs" variant="ghost" @click="close">收起</Button>
    </div>
    <div
      v-for="c of state.connections"
      :key="c.id"
      class="space-y-2 break-all border-t border-[var(--border-default)] pt-3"
    >
      <div class="flex items-center justify-between gap-2">
        <strong class="text-[var(--text-primary)]">{{ c.alias }}</strong>
        <label class="flex shrink-0 items-center gap-1"
          ><input
            type="checkbox"
            :checked="c.enabled"
            :disabled="busy || (!ready && !c.enabled)"
            @change="submit({ action: 'edit', id: c.id, data: { enabled: !c.enabled } })"
          />启用</label
        >
      </div>
      <p>
        {{ names[c.kind] }} · {{ c.origin === 'host' ? '本机导入' : '单独配置' }}
        {{ c.masked_identity || (c.kind === 'custom' ? '无需密钥' : '') }} · {{ c.count }} 个模型
      </p>
      <p v-if="c.base_url">{{ c.base_url }}</p>
      <p>
        {{ status(c) }}
        <span v-if="c.kind === 'account'">
          · 余额 {{ c.balance ? c.balance.amount + ' ' + c.balance.currency : '暂不可用' }}</span
        >
      </p>
      <p v-if="uses(c)">用于{{ uses(c) }}。停用、换号或断开后请在模型设置中改选。</p>
      <div class="flex flex-wrap gap-1">
        <Button variant="ghost" size="xs" :disabled="busy" @click="edit(c.kind, 'rename', c)"
          >改名</Button
        >
        <Button
          v-if="c.origin === 'host'"
          variant="ghost"
          size="xs"
          :disabled="!ready || busy"
          @click="show"
          >重新导入</Button
        >
        <Button
          v-else
          variant="ghost"
          size="xs"
          :disabled="!ready || busy"
          @click="edit(c.kind, 'auth', c)"
          >重新认证</Button
        >
        <Button
          v-if="c.origin === 'app' && c.kind === 'custom'"
          variant="ghost"
          size="xs"
          :disabled="!ready || busy"
          @click="edit(c.kind, 'models', c)"
          >编辑模型</Button
        >
        <Button
          variant="ghost"
          size="xs"
          :disabled="busy"
          @click="
            close();
            removing = c.id;
          "
          >断开</Button
        >
      </div>
      <div v-if="removing === c.id" class="space-y-2">
        <p>将清除本应用保存的授权或引用，保留历史记录和本机 dsh 配置。</p>
        <Button size="xs" :disabled="busy" @click="submit({ action: 'disconnect', id: c.id })"
          >确认断开</Button
        >
        <Button size="xs" variant="ghost" @click="close">取消</Button>
      </div>
      <ConnectionEditor
        v-if="editor?.connection?.id === c.id"
        :key="editor.mode"
        v-bind="editor"
        :submit="submit"
        :busy="busy"
        @close="close"
      />
    </div>
    <div v-if="login.login_id" class="space-y-2 rounded-md bg-[var(--bg-subtle)] p-3">
      <p v-if="login.state === 'ready'">请核对账号 {{ login.masked_identity }} 后确认添加。</p>
      <a
        v-else-if="login.url"
        :href="login.url"
        rel="noopener noreferrer"
        target="_blank"
        class="text-[var(--accent-primary)] underline"
        >打开 DeepSeek 官方页面授权，完成后回到这里</a
      >
      <p v-else>正在准备登录…</p>
      <Button
        v-if="login.state === 'ready'"
        size="sm"
        :disabled="props.busy"
        @click="submit({ action: 'login/complete', data: { login_id: login.login_id } })"
        >确认添加</Button
      >
      <Button
        size="sm"
        variant="ghost"
        :disabled="props.busy"
        @click="submit({ action: 'cancel', data: { login_id: login.login_id } })"
        >取消登录</Button
      >
    </div>
    <p v-else-if="['failed', 'expired'].includes(login.state)" role="alert">
      登录失败或已过期，请重试。
    </p>
    <div class="flex flex-wrap gap-2">
      <Button
        v-for="(label, kind) of choices"
        :key="kind"
        size="sm"
        variant="outline"
        :disabled="!ready || busy"
        @click="edit(kind)"
        >{{ label }}</Button
      >
    </div>
    <ConnectionEditor
      v-if="editor && !editor.connection"
      :key="editor.kind"
      v-bind="editor"
      :submit="submit"
      :busy="busy"
      @close="close"
    />
    <Button v-if="state.connections.length" variant="outline" size="sm" @click="emit('models')"
      >查看和验证模型</Button
    >
  </section>
</template>

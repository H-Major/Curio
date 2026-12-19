<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ArrowDown, Plus } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import Switch from '@/components/ui/Switch.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import { previewGoogle } from '@/stores/settings';
import type { ApiErrorCode } from '@/types/api';
import type {
  AntigravityCommand,
  AntigravityConnection,
  AntigravityState,
  GooglePreview,
} from '@/types/antigravity';
import ConfirmDialog from '../ConfirmDialog.vue';

const props = defineProps<{
  state: AntigravityState;
  ready: boolean;
  busy: boolean;
  submit: (command: AntigravityCommand) => Promise<boolean>;
}>();
const emit = defineEmits<{ models: [] }>();
const mode = ref<'add' | 'google' | 'key' | 'rename'>();
const active = ref<AntigravityConnection>();
const removing = ref<AntigravityConnection>();
const form = ref<HTMLElement>();
const alias = ref('');
const secret = ref<HTMLInputElement>();
const preview = ref<GooglePreview>();
const previewError = ref('');
const checking = ref(false);
const pending = computed(() => props.state.login.state === 'pending');
const locked = computed(() => props.busy || checking.value || pending.value);
const models = computed(() =>
  props.state.connections.reduce((n, c) => n + (c.enabled && !c.error ? c.count : 0), 0),
);
let revision = 0;
function reset() {
  revision++;
  if (secret.value) secret.value.value = '';
  active.value = preview.value = mode.value = undefined;
  checking.value = false;
  previewError.value = alias.value = '';
}
function edit(next: 'add' | 'rename', connection?: AntigravityConnection) {
  reset();
  mode.value = next;
  active.value = connection;
  alias.value = connection?.alias ?? '';
  void nextTick(() => form.value?.scrollIntoView?.({ block: 'nearest' }));
}
function key() {
  revision++;
  preview.value = undefined;
  previewError.value = '';
  mode.value = 'key';
  void nextTick(() => secret.value?.focus());
}
async function google() {
  const id = ++revision;
  if (secret.value) secret.value.value = '';
  preview.value = undefined;
  previewError.value = '';
  mode.value = 'google';
  checking.value = true;
  try {
    const { candidate } = await previewGoogle();
    if (id === revision) preview.value = candidate ?? undefined;
  } catch (e) {
    if (id === revision)
      previewError.value = e instanceof Error ? e.message : '读取登录失败，请重试。';
  } finally {
    if (id === revision) checking.value = false;
  }
}
async function sendCommand(cmd: AntigravityCommand) {
  if (await props.submit(cmd)) {
    reset();
    removing.value = undefined;
  }
}
function save(fresh = false) {
  if (!alias.value.trim() || locked.value) return;
  const data = { alias: alias.value.trim(), replace_id: active.value?.id };
  if (mode.value === 'rename' && active.value) {
    void sendCommand({ action: 'edit', id: active.value.id, data: { alias: data.alias } });
  } else if (mode.value === 'key' && secret.value?.value.trim()) {
    const key = secret.value.value.trim();
    secret.value.value = '';
    void sendCommand({ action: 'connections', data: { ...data, key } });
  } else if (mode.value === 'google') {
    if (fresh) void sendCommand({ action: 'login/start', data });
    else if (preview.value)
      void sendCommand({ action: 'login/reuse', data: { ...data, token: preview.value.token } });
  }
}
function complete() {
  const id = props.state.login.login_id;
  if (!id || !secret.value?.value.trim() || props.busy) return;
  const code = secret.value.value.trim();
  secret.value.value = '';
  void sendCommand({ action: 'login/complete', data: { login_id: id, code } });
}
function close() {
  if (mode.value === 'google' || pending.value) void sendCommand({ action: 'cancel' });
  reset();
}
function issue(code: string) {
  return DEFAULT_ERROR_MESSAGES[code as ApiErrorCode] ?? '服务不可用，请重新检测。';
}
watch(() => props.state.program?.candidate_id, reset);
watch(() => props.state.login.login_id, reset);
onBeforeUnmount(reset);
</script>

<template>
  <section class="space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h4 class="text-sm font-semibold text-[var(--text-primary)]">账号与连接</h4>
      <Button size="sm" :disabled="!ready || locked" @click="edit('add')"
        ><Plus :size="14" />添加连接</Button
      >
    </div>
    <div data-testid="agy-lan-notice" class="rounded-md bg-[var(--bg-subtle)] p-3">
      <span class="font-medium text-[var(--text-primary)]"
        >局域网访问{{ state.lan_enabled ? '已开启' : '已关闭' }}。</span
      >
      开启后，能访问工作台的设备都可免密码管理程序、连接和模型。系统沙箱可用时，远端可使用所有已启用的连接，包括新增连接，可能消耗
      Google 账号额度或产生 Gemini API 费用。
      <span
        v-if="state.lan_enabled && state.lan_paused && ready"
        class="text-[var(--status-warning)]"
        >当前系统沙箱不可用或已关闭，远端调用已暂停。</span
      >
    </div>
    <p v-if="!ready && !state.connections.length">先选择或安装程序，再添加账号。</p>
    <p v-else-if="!state.connections.length && !mode && !pending">
      添加一个 Google 账号或 Gemini API Key 即可选择模型。添加时不会发送测试提问。
    </p>
    <article
      v-for="c in state.connections"
      :key="c.id"
      class="space-y-2 rounded-lg border border-[var(--border-default)] p-3"
    >
      <div class="flex items-center justify-between gap-3">
        <div class="min-w-0">
          <h5 class="break-all text-sm font-semibold text-[var(--text-primary)]">
            {{ c.alias
            }}<span
              v-if="state.connections.some((other) => other.id !== c.id && other.alias === c.alias)"
              class="text-xs font-normal"
            >
              · {{ c.id.slice(0, 6) }}</span
            >
          </h5>
          <p>
            {{
              c.method === 'gemini_key'
                ? 'Gemini API Key · 单独计费'
                : c.method === 'host'
                  ? 'Google · 复用本机登录'
                  : 'Google · 独立登录'
            }}
          </p>
        </div>
        <Switch
          :model-value="c.enabled"
          :aria-label="'启用连接 ' + c.alias"
          :disabled="locked || (!ready && !c.enabled)"
          @update:model-value="sendCommand({ action: 'edit', id: c.id, data: { enabled: $event } })"
        />
      </div>
      <p v-if="!c.enabled">已停用</p>
      <p v-else-if="!ready">等待选择程序</p>
      <p v-else-if="c.error" class="text-[var(--status-warning)]">{{ issue(c.error) }}</p>
      <p v-else>{{ c.count }} 个模型 · {{ c.verified ? '已成功调用' : '尚未验证实际调用' }}</p>
      <div class="flex flex-wrap items-center gap-1">
        <Button size="xs" variant="outline" :disabled="locked" @click="edit('rename', c)"
          >改名</Button
        >
        <Button size="xs" variant="outline" :disabled="locked || !ready" @click="edit('add', c)"
          >重新认证</Button
        >
        <Button size="xs" variant="ghost" :disabled="locked" @click="removing = c">断开</Button>
      </div>
    </article>
    <div
      v-if="pending || mode"
      ref="form"
      class="space-y-3 rounded-lg border border-[var(--border-default)] p-3.5"
    >
      <template v-if="pending">
        <h5 class="font-semibold text-[var(--text-primary)]">完成 Google 登录</h5>
        <p>
          在浏览器中确认要使用的个人账号。完成登录后，在下方粘贴官方页面提供的授权码或回调地址。此流程
          5 分钟后失效。
        </p>
        <a
          v-if="state.login.url"
          class="inline-flex font-medium text-[var(--accent-primary)] hover:underline"
          :href="state.login.url"
          target="_blank"
          rel="noopener noreferrer"
          >打开 Google 登录页 ↗</a
        >
        <form autocomplete="off" class="space-y-2" @submit.prevent="complete">
          <input
            ref="secret"
            type="password"
            autocomplete="off"
            required
            aria-label="Google 登录授权码"
            placeholder="授权码或回调地址"
            class="private-input"
          />
          <Button size="sm" type="submit" :disabled="busy">完成登录</Button>
          <Button size="sm" variant="ghost" class="ml-1" :disabled="busy" @click="close"
            >取消登录</Button
          >
        </form>
      </template>
      <form v-else class="space-y-3" autocomplete="off" @submit.prevent="save(false)">
        <h5 class="font-semibold text-[var(--text-primary)]">
          {{ mode === 'rename' ? '修改名称' : active ? '重新认证 · ' + active.alias : '添加连接' }}
        </h5>
        <p v-if="active && mode !== 'rename'" class="text-[var(--status-warning)]">
          换成不同账号或 Key 后，原模型选择将失效。若想保留原连接，请取消并点「添加连接」。
        </p>
        <label class="block space-y-1"
          >连接名称
          <Input
            v-model="alias"
            required
            maxlength="60"
            aria-label="Antigravity 连接名称"
            placeholder="例如 个人、工作"
            :disabled="locked"
          />
        </label>
        <div v-if="mode !== 'rename'" class="flex flex-wrap gap-2">
          <Button
            size="sm"
            :variant="mode === 'google' ? 'subtle' : 'outline'"
            :disabled="locked"
            @click="google"
            >Google 账号</Button
          >
          <Button
            size="sm"
            :variant="mode === 'key' ? 'subtle' : 'outline'"
            :disabled="locked"
            @click="key"
            >Gemini API Key</Button
          >
        </div>
        <template v-if="mode === 'key'">
          <p class="text-[var(--status-warning)]">
            按 Gemini API 单独计费。Key 仅保存在运行 CurioTree 的电脑上，保存后不再显示。
          </p>
          <input
            ref="secret"
            class="private-input"
            type="password"
            autocomplete="new-password"
            required
            maxlength="512"
            aria-label="Gemini API Key"
            placeholder="粘贴 Gemini API Key"
            :disabled="locked"
          />
        </template>
        <template v-if="mode === 'google'">
          <p v-if="checking" role="status">正在检查本机 Google 登录…</p>
          <p v-else-if="previewError" role="alert" class="text-[var(--status-danger)]">
            {{ previewError }}
          </p>
          <p v-else-if="preview">
            检测到
            <strong class="text-[var(--text-primary)]">{{
              preview.account
            }}</strong>。使用本机登录时，如果终端换号，需要重新确认。
          </p>
          <p v-else>未发现可用的个人 Google 登录。</p>
          <p v-if="!state.private_login">
            请在本机运行 agy login 后再次点击「Google 账号」检查登录。
          </p>
        </template>
        <div class="flex flex-wrap gap-2">
          <Button
            v-if="mode === 'key' || mode === 'rename' || preview"
            size="sm"
            type="submit"
            :disabled="!alias.trim() || locked"
          >
            {{ preview ? '使用这个账号' : mode === 'rename' ? '保存名称' : '保存连接' }}
          </Button>
          <Button
            v-if="mode === 'google' && !checking && state.private_login"
            size="sm"
            :variant="preview ? 'outline' : 'default'"
            :disabled="locked || !alias.trim()"
            @click="save(true)"
            >{{ preview ? '换个账号' : '使用 Google 登录' }}</Button
          >
          <Button size="sm" variant="ghost" :disabled="busy" @click="close">取消</Button>
        </div>
      </form>
    </div>
    <p v-else-if="state.login.state === 'expired'" class="text-[var(--status-warning)]">
      登录已过期，请重新添加连接。
    </p>
    <div v-if="ready && models" class="flex flex-wrap items-center justify-between gap-2">
      <span>可用模型 {{ models }} 个</span>
      <Button size="sm" variant="subtle" @click="emit('models')"
        >前往模型 <ArrowDown :size="13"
      /></Button>
    </div>
    <ConfirmDialog
      :open="!!removing"
      title="断开 Antigravity 连接"
      confirm-label="断开"
      :loading="busy"
      :description="
        '从 CurioTree 移除「' + removing?.alias + '」及其授权。保留历史对话，不注销终端或桌面端。'
      "
      @update:open="if (!$event) removing = undefined;"
      @confirm="removing && sendCommand({ action: 'disconnect', id: removing.id })"
    />
  </section>
</template>

<style scoped>
.private-input {
  width: 100%;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--text-primary);
  padding: 0.5rem 0.75rem;
}
.private-input:focus {
  outline: 1px solid var(--accent-primary);
}
</style>

<script setup lang="ts">
import { onMounted, ref, watch } from 'vue';
import { defaultRelayOrigin } from '@/lib/projectLinks';
import { platformName } from '@/lib/platformName';
import { ArrowRight } from 'lucide-vue-next';
import Switch from '@/components/ui/Switch.vue';
import InfoTooltip from '@/components/ui/InfoTooltip.vue';
import SettingRow from '@/components/settings/SettingRow.vue';
import RelayAccountForm from './RelayAccountForm.vue';
import { useControls } from './controller';
import { idPath, pathLabels, reason, type NodeState, type Policy } from './protocol';
const emit = defineEmits<{ navigate: [] }>();
const controls = useControls()!;
const node = controls.node;
const machine = node?.state;
const serverOptions = ref<HTMLDetailsElement>();
const origin = ref('');
const pin = ref('');
const label = ref('');
const message = ref('');
const probedMode = ref('');
const registering = ref(false);
const previewStatus = ref('');
let previewId = 0;
watch(
  [origin, pin],
  () => {
    previewId++;
    previewStatus.value = '';
    probedMode.value = '';
    message.value = '';
  },
  { flush: 'sync' },
);
const busy = ref('');
const sessions = ref<
  { login_id: string; client: string; current: boolean; last_active_at: string }[]
>([]);
function listSessions() {
  run('读取会话', async () => {
    sessions.value = (await node!.request<{ items: typeof sessions.value }>('/sessions')).items;
  });
}
function removeSession(id: string) {
  if (!window.confirm('确认退出该登录，并断开对应连接？')) return;
  run('断开会话', async () => {
    await node!.request('/sessions/' + idPath(id), 'DELETE');
    sessions.value = sessions.value.filter((s) => s.login_id !== id);
  });
}
const keys: Record<keyof Policy, string> = {
  lan: '允许局域网直连',
  p2p: '允许公网 P2P 穿透',
  relay: '允许加密中转',
  auto_upgrade: '自动在后台尝试恢复直连',
};
if (node)
  watch(
    () => node.state.value?.account?.login_id,
    (login, _, cleanup) => {
      if (!login) return;
      let visible = true;
      cleanup(() => { visible = false; });
      node.checkSignal?.(() => visible);
    },
    { immediate: true },
  );
if (machine)
  watch(
    machine,
    (s, previous) => {
      if (!s) return;
      if (!s.account || !s.enabled) sessions.value = [];
      if (!previous || (previous.origin || defaultRelayOrigin) === origin.value) {
        origin.value = s.origin || defaultRelayOrigin;
      }
      if (!previous || previous.name === label.value) label.value = s.name;
    },
    { immediate: true },
  );
function run(name: string, fn: () => Promise<unknown>) {
  if (busy.value) return;
  busy.value = name;
  message.value = '';
  void fn()
    .catch(async (e) => {
      message.value = reason(e);
      if (node && name !== '测试连接') await node.refresh().catch(() => {});
    })
    .finally(() => (busy.value = ''));
}
onMounted(() => {
  if (node) {
    if (!machine?.value) run('读取设置', node.refresh);
    else void node.refresh().catch(() => {});
  }
});
async function save(data: Partial<NodeState> & { pin?: string }) {
  if (!machine?.value || !node) throw new Error();
  const result = await node.request<NodeState>('/state', 'PATCH', data, {
    'If-Match': '"' + machine.value.revision + '"',
  });
  if (data.origin) origin.value = result.origin;
  node.replace(result);
  return result;
}
function endpoint() {
  return {
    origin: origin.value.trim(),
    ...(pin.value.trim() && { pin: pin.value.trim() }),
  };
}
async function prepare() {
  previewId++;
  previewStatus.value = '';
  const current = machine!.value!;
  const changed = origin.value.trim() !== current.origin || pin.value.trim();
  if (!changed && current.enabled) return current;
  const result = await save({ ...(changed && endpoint()), enabled: true });
  pin.value = '';
  return result;
}
function setEnabled(enabled: boolean) {
  run('更新设置', async () => {
    await save({ enabled });
  });
}
// Preview the draft endpoint without saving settings or sending account fields.
watch(registering, previewRegistration);
async function previewRegistration() {
  const id = ++previewId;
  previewStatus.value = '';
  const target = endpoint();
  if (!registering.value || !target.origin) return;
  const current = machine!.value!;
  previewStatus.value = '正在查询注册要求…';
  try {
    const meta =
      current.enabled && current.origin === target.origin && !target.pin
        ? await node!.request<{ auth_mode: string }>('/meta')
        : (await node!.request<{ meta: { auth_mode: string } }>('/probe', 'POST', target)).meta;
    if (id !== previewId) return;
    probedMode.value = meta.auth_mode;
    previewStatus.value = '';
  } catch (error) {
    if (id === previewId) previewStatus.value = '未能查询注册要求。' + reason(error);
  }
}
function probe() {
  run('测试连接', async () => {
    previewId++;
    previewStatus.value = '';
    const result = await node!.request<{
      meta: { auth_mode: string };
      rtt_ms: number;
      stun_status: string;
    }>('/probe', 'POST', endpoint());
    const mode = result.meta.auth_mode;
    probedMode.value = mode;
    const auth = (
      { invite_code: '邀请码注册', none: '邀请码选填', static_token: '站点令牌' } as Record<
        string,
        string
      >
    )[mode];
    message.value =
      '连接正常 · ' +
      Math.round(result.rtt_ms) +
      ' ms · ' +
      (auth ?? mode) +
      ' · STUN ' +
      (result.stun_status === 'available'
        ? '可用'
        : result.stun_status === 'unreachable'
          ? '不可达'
          : '未启用');
  });
}
function logout() {
  if (machine?.value?.enabled && !window.confirm('退出中转账号并断开本机的全部远程连接？')) return;
  run('退出', async () => {
    await node!.request('/session', 'DELETE');
    await node!.refresh();
  });
}
function disconnect(id: string) {
  run('断开', async () => {
    await node!.request('/inbound/' + idPath(id), 'DELETE');
    await node!.refresh();
  });
}
function toggle(key: keyof Policy, value: boolean) {
  run('保存设置', async () => {
    await save({ policy: { ...machine!.value!.policy, [key]: value } });
  });
}
</script>
<template>
  <section class="remote-settings space-y-4 text-sm">
    <h2 v-if="!node" class="text-base font-semibold">远端电脑 · {{ controls.name() }}</h2>
    <button v-if="!node" class="outline-btn" @click="controls.manage">
      目标电脑信息与连接管理
    </button>
    <button
      v-else-if="!machine && !busy"
      class="outline-btn"
      @click="run('读取设置', node.refresh)"
    >
      重新读取
    </button>
    <template v-if="node && machine">
      <div v-if="!machine.account" class="max-w-md">
        <RelayAccountForm
          :node="node"
          :server="origin"
          :prepare="prepare"
          :mode="probedMode"
          @register="registering = $event"
          :disabled="!!busy"
        >
          <details ref="serverOptions" class="hint">
            <summary>服务器选项</summary>
            <div class="auth-field mt-2">
              <div class="flex items-center gap-1">
                <label for="relay-origin">中转服务器网址</label>
                <InfoTooltip
                  label="中转服务器网址说明"
                  text="在要连接的电脑和当前设备上，使用同一台中转服务器和同一个中转账号。"
                />
              </div>
              <input
                id="relay-origin"
                v-model="origin"
                @change="previewRegistration()"
                @invalid="serverOptions && (serverOptions.open = true)"
                class="auth-input"
                type="url"
                required
                autocomplete="url"
                spellcheck="false"
                :placeholder="defaultRelayOrigin"
                aria-label="中转服务器网址"
              />
            </div>
            <input
              v-model="pin"
              @change="previewRegistration()"
              class="field my-2"
              :placeholder="
                machine.has_pin && machine.origin === origin
                  ? '已配置证书指纹'
                  : '裸 IP 证书 SHA-256 指纹（可选）'
              "
              aria-label="证书指纹"
            />
            <div class="flex flex-wrap gap-2">
              <button type="button" class="outline-btn" :disabled="!origin.trim()" @click="probe">
                测试连接
              </button>
              <button
                type="button"
                class="outline-btn"
                @click="
                  origin = defaultRelayOrigin;
                  pin = '';
                  previewRegistration();
                "
              >
                恢复默认网址
              </button>
            </div>
          </details>
          <p v-if="previewStatus" role="status" class="auth-note">{{ previewStatus }}</p>
        </RelayAccountForm>
      </div>
      <div v-else>
        <div
          class="flex items-center justify-between gap-3 border-b border-[var(--border-default)] pb-4"
        >
          <div class="min-w-0">
            <p class="truncate font-medium">{{ machine.account.username }}</p>
            <details class="hint">
              <summary>中转服务器网址</summary>
              <p class="break-all">{{ machine.origin }}</p>
            </details>
          </div>
          <button class="outline-btn" :disabled="!!busy" @click="logout">退出登录</button>
        </div>
        <SettingRow label="启用远程连接" description="关闭后断开所有连接并保留登录状态。">
          <Switch
            :model-value="machine.enabled"
            :disabled="!!busy"
            aria-label="启用远程连接"
            @update:model-value="setEnabled"
          />
        </SettingRow>
        <SettingRow
          v-if="machine.enabled"
          label="允许其他设备连接本机"
          description="同一中转账号下的设备可以访问这台电脑的工作区。"
        >
          <Switch
            :model-value="machine.allow_inbound"
            :disabled="!!busy"
            aria-label="允许其他设备连接本机"
            @update:model-value="(value) => run('保存设置', () => save({ allow_inbound: value }))"
          />
        </SettingRow>
      </div>
      <template v-if="machine.account && machine.enabled">
        <fieldset :disabled="!!busy">
          <legend>本机名称</legend>
          <form
            class="flex gap-2"
            @submit.prevent="run('改名', () => save({ name: label.trim() }))"
          >
            <input
              v-model="label"
              class="field"
              aria-label="本机名称"
              maxlength="64"
              required
            />
            <button class="outline-btn">改名</button>
          </form>
          <p v-if="machine.allow_inbound" class="hint">
            {{
              machine.status === 'ready' || machine.status === 'online' ? '已就绪' : '正在准备连接'
            }}
          </p>
          <div v-for="item in machine.inbound" :key="item.link_id" class="flex items-center gap-2">
            <span>{{ item.name }} · {{ pathLabels[item.mode] }} · {{ item.last_active_at }}</span
            ><button class="outline-btn" @click="disconnect(item.link_id)">断开</button>
          </div>
        </fieldset>
        <fieldset>
          <legend>同账号的在线电脑</legend>
          <p v-if="!node.machines.value.length" class="hint">
            {{ node.warning?.value || '在另一台电脑上登录同一中转账号。若已登录，请检查「允许其他设备连接本机」是否开启。' }}
          </p>
          <button
            v-for="m in node.machines.value"
            :key="m.machine_id"
            class="flex w-full items-center gap-2"
            @click="
              node.open(m);
              emit('navigate');
            "
          >
            {{ m.name }} · {{ platformName(m.platform) }}<ArrowRight :size="15" />
          </button>
        </fieldset>
        <fieldset :disabled="!!busy">
          <legend>用量与登录设备</legend>
          <template v-if="node.usage.value">
            <p>
              中转连接 {{ node.usage.value.active }} / {{ node.usage.value.slots }} · 本月中转流量
              {{ (node.usage.value.used_bytes / 1e9).toFixed(2) }} /
              {{ node.usage.value.monthly_bytes / 1e9 }} GB
            </p>
            <p v-if="node.usage.value.daily_bytes">
              今日中转流量（UTC）{{ ((node.usage.value.today_bytes ?? 0) / 1e9).toFixed(2) }} /
              {{ node.usage.value.daily_bytes / 1e9 }} GB
            </p>
            <p v-if="node.usage.value.overage" class="hint">
              {{
                node.usage.value.used_bytes >= node.usage.value.monthly_bytes ? '本月' : '今日'
              }}中转流量已用完，文件会继续传输，聊天和操作优先。
            </p>
            <p
              v-else-if="node.usage.value.used_bytes >= 0.8 * node.usage.value.monthly_bytes"
              class="hint"
            >
              本月中转流量已使用 80% 以上。
            </p>
            <p
              v-if="
                !node.usage.value.overage &&
                node.usage.value.daily_bytes &&
                (node.usage.value.today_bytes ?? 0) >= 0.8 * node.usage.value.daily_bytes
              "
              class="hint"
            >
              今日中转流量已使用 80% 以上。
            </p>
          </template>
          <button class="outline-btn" @click="listSessions">查看在线会话</button>
          <div
            v-for="s in sessions"
            :key="s.login_id"
            class="flex items-center justify-between gap-2"
          >
            <span
              >{{ s.client === 'web' ? '浏览器' : '已安装客户端' }} ·
              {{ new Date(s.last_active_at).toLocaleString() }}</span
            >
            <span v-if="s.current">当前登录</span>
            <button v-else class="outline-btn" @click="removeSession(s.login_id)">退出会话</button>
          </div>
        </fieldset>
        <details v-if="machine.policy">
          <summary>连接策略 · {{ machine.policy.relay ? '自动' : '仅直连' }}</summary>
          <p class="mt-2 text-xs text-[var(--text-muted)]">
            <template v-if="!machine.policy.lan && !machine.policy.p2p">
              {{ machine.policy.relay ? '仅使用加密中转。' : '当前没有可用的连接方式。' }}
            </template>
            <template v-else-if="machine.policy.relay">
              直连较慢时先用中转，直连接通后自动切回。
            </template>
            <template v-else>无法直连时保持离线。网页门户也无法连接本机。</template>
            <template v-if="machine.policy.p2p">公网直连仍需站点协调。</template>
          </p>
          <label v-for="(title, k) in keys" :key="k" class="mt-2 flex gap-2">
            <input
              type="checkbox"
              :disabled="!!busy"
              :checked="machine.policy[k]"
              @change="toggle(k, !machine.policy[k])"
            />
            {{ title }}
          </label>
        </details>
      </template>
    </template>
    <p v-if="busy || message" role="status">{{ busy ? busy + '中…' : message }}</p>
  </section>
</template>
<style scoped>
fieldset {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 10px;
}
legend {
  font-weight: 500;
  margin-bottom: 10px;
}
summary {
  cursor: pointer;
}
.hint {
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.6;
}
.field,
.outline-btn {
  min-width: 0;
  border: 1px solid var(--border-default);
  border-radius: 9px;
  padding: 8px 11px;
}
.field {
  width: 100%;
  background: var(--bg-canvas);
}
.outline-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  white-space: nowrap;
}
.outline-btn:hover {
  background: var(--bg-subtle);
}
button:disabled,
fieldset:disabled {
  opacity: 0.55;
}
</style>

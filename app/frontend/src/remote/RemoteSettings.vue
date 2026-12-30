<script setup lang="ts">
import { onMounted, ref, watch } from 'vue';
import { ArrowRight, Copy } from 'lucide-vue-next';
import { useControls } from './controller';
import { idPath, reason, type NodeState, type Policy } from './protocol';
const emit = defineEmits<{ navigate: [] }>();
const controls = useControls()!;
const node = controls.node;
const machine = node?.state;
const defaultOrigin = 'https://relay.curio.net.cn';
const origin = ref('');
const pin = ref('');
const label = ref('');
const mode = ref('invite_code');
const credential = ref('');
const kind = ref('pass');
const token = ref('');
const message = ref('');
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
const copied = ref('');
const issued = ref('');
const keys: Record<keyof Policy, string> = {
  lan: '优先局域网直连',
  p2p: '允许公网 P2P 穿透',
  relay: '无法直连时使用加密中转',
  auto_upgrade: '自动在后台尝试恢复直连',
};
if (machine)
  watch(
    machine,
    (s, previous) => {
      if (!s) return;
      if (!s.account) sessions.value = [];
      if (!previous || (previous.origin || defaultOrigin) === origin.value) {
        origin.value = s.origin || defaultOrigin;
      }
      if (!previous || previous.name === label.value) label.value = s.name;
      mode.value = s.account?.mode ?? mode.value;
    },
    { immediate: true },
  );
function run(name: string, fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = name;
  message.value = '';
  issued.value = '';
  copied.value = '';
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
  if (!machine?.value || !node) return;
  const result = await node.request<NodeState>('/state', 'PATCH', data, {
    'If-Match': '"' + machine.value.revision + '"',
  });
  if (data.origin) origin.value = result.origin;
  node.replace(result);
  pin.value = '';
}
function address(enable: boolean) {
  if (
    machine?.value?.account &&
    (!enable || origin.value.trim() !== machine.value.origin || pin.value.trim()) &&
    !window.confirm('继续将退出当前中转账号并断开所有远程连接。确定继续？')
  )
    return;
  run('保存设置', async () => {
    await save({
      ...(origin.value.trim() !== machine?.value?.origin || pin.value.trim()
        ? { origin: origin.value.trim(), ...(pin.value && { pin: pin.value.trim() }) }
        : {}),
      enabled: enable,
    });
    message.value = '设置已保存';
  });
}
function probe() {
  run('测试连接', async () => {
    const result = await node!.request<{
      meta: { auth_mode: string };
      rtt_ms: number;
      stun_status: string;
    }>('/probe', 'POST', {
      origin: origin.value.trim(),
      ...(pin.value && { pin: pin.value.trim() }),
    });
    mode.value = result.meta.auth_mode;
    const auth = (
      { invite_code: '邀请码开户', none: '免准入', static_token: '站点令牌' } as Record<
        string,
        string
      >
    )[mode.value];
    message.value =
      '连接正常 · ' +
      Math.round(result.rtt_ms) +
      ' ms · ' +
      (auth ?? mode.value) +
      ' · STUN ' +
      (result.stun_status === 'available'
        ? '可用'
        : result.stun_status === 'unreachable'
          ? '不可达'
          : '未启用');
  });
}
function login() {
  const enroll = kind.value === 'enroll';
  run(enroll ? '开户' : '登录', async () => {
    const body = enroll
      ? { ...(mode.value === 'invite_code' ? { invite_code: credential.value.trim() } : {}) }
      : { kind: kind.value, credential: credential.value.trim() };
    const next = await node!.request<NodeState>(enroll ? '/enroll' : '/login', 'POST', {
      ...body,
      ...(token.value && { site_token: token.value.trim() }),
    });
    credential.value = token.value = '';
    node!.replace(next);
  });
}
function copy(value: string) {
  run('生成登录凭据', async () => {
    const result = await node!.request<{ value: string }>('/credentials/copy', 'POST', {
      kind: value,
    });
    try {
      await navigator.clipboard.writeText(result.value);
      copied.value = '已复制到剪贴板';
    } catch {
      issued.value = result.value;
    }
  });
}
function logout() {
  if (!window.confirm('退出当前账号并断开本机的全部远程连接？')) return;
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
  run('保存设置', () => save({ policy: { ...machine!.value!.policy, [key]: value } }));
}
</script>
<template>
  <section class="remote-settings space-y-4 text-sm">
    <h2 class="text-base font-semibold">
      {{ node ? '远程连接' : '远端电脑 · ' + controls.name() }}
    </h2>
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
      <fieldset v-if="machine.account" :disabled="!!busy">
        <legend>允许其他设备连接这台电脑</legend>
        <label class="flex items-center gap-2"
          ><input
            type="checkbox"
            :checked="machine.allow_inbound"
            @change="run('保存设置', () => save({ allow_inbound: !machine!.allow_inbound }))"
          />允许远程连接</label
        >
        <form class="flex gap-2" @submit.prevent="run('改名', () => save({ name: label.trim() }))">
          <input
            v-model="label"
            class="field"
            aria-label="本机名称"
            placeholder="本机名称"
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
          <span>{{ item.name }} · {{ item.mode }} · {{ item.last_active_at }}</span
          ><button class="outline-btn" @click="disconnect(item.link_id)">断开</button>
        </div>
      </fieldset>
      <fieldset v-if="machine.account">
        <legend>同账号的在线电脑</legend>
        <p v-if="!node.machines.value.length" class="hint">
          在另一台电脑上登录同一账号并允许远程连接。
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
          {{ m.name }} · {{ m.platform }}<ArrowRight :size="15" />
        </button>
      </fieldset>
      <fieldset :disabled="!!busy">
        <legend>中转服务器</legend>
        <input
          v-model="origin"
          class="field"
          type="url"
          :placeholder="defaultOrigin"
          aria-label="中转服务器网址"
        />
        <details>
          <summary>裸 IP 证书指纹（可选）</summary>
          <input
            v-model="pin"
            class="field"
            :placeholder="machine.has_pin ? '已配置证书指纹' : 'SHA-256 指纹'"
            aria-label="证书指纹"
          />
        </details>
        <div class="flex flex-wrap gap-2">
          <button class="outline-btn" :disabled="!origin.trim()" @click="probe">测试连接</button>
          <button class="outline-btn" :disabled="!origin.trim()" @click="address(machine.enabled)">
            保存并应用
          </button>
          <button
            v-if="!machine.enabled"
            class="filled"
            :disabled="!origin.trim()"
            @click="address(true)"
          >
            启用
          </button>
          <button v-else class="outline-btn" @click="address(false)">停用</button>
        </div>
        <p v-if="!machine.enabled" class="hint">
          启用前不会自动连接站点。请使用受信任的中转服务器。
        </p>
      </fieldset>
      <fieldset v-if="machine.enabled && !machine.account" :disabled="!!busy">
        <legend>中转账号</legend>
        <form class="flex flex-col gap-2" @submit.prevent="login">
          <select v-model="kind" class="field" aria-label="登录方式" @change="credential = ''">
            <option value="pass">登录已有账号</option>
            <option value="recovery">使用恢复码</option>
            <option value="enroll">
              {{ mode === 'invite_code' ? '用邀请码开户' : '开通账号' }}
            </option>
          </select>
          <input
            v-if="kind !== 'enroll' || mode === 'invite_code'"
            v-model="credential"
            class="field"
            type="password"
            required
            :placeholder="
              kind === 'pass' ? '个人通行证' : kind === 'recovery' ? '恢复码' : '邀请码'
            "
            autocomplete="off"
          />
          <input
            v-if="mode === 'static_token'"
            v-model="token"
            class="field"
            type="password"
            placeholder="站点访问令牌"
            autocomplete="off"
            required
          />
          <button class="filled">{{ kind === 'enroll' ? '开户' : '登录' }}</button>
        </form>
      </fieldset>
      <fieldset v-if="machine.account" :disabled="!!busy">
        <legend>复制远程登录凭据</legend>
        <template v-if="node.usage.value">
          <p>
            中转连接 {{ node.usage.value.active }} / {{ node.usage.value.slots }} · 本月中转流量
            {{ (node.usage.value.used_bytes / 1e9).toFixed(2) }} /
            {{ node.usage.value.monthly_bytes / 1e9 }} GB
          </p>
          <p v-if="node.usage.value.overage" class="hint">
            本月中转流量已用完，文件会继续传输，聊天和操作优先。
          </p>
          <p
            v-else-if="node.usage.value.used_bytes >= 0.8 * node.usage.value.monthly_bytes"
            class="hint"
          >
            本月中转流量已使用 80% 以上。
          </p>
        </template>
        <div class="flex flex-wrap gap-2">
          <button class="outline-btn" @click="copy('pass')"><Copy :size="14" />个人通行证</button>
          <button class="outline-btn" @click="copy('recovery')"><Copy :size="14" />恢复码</button>
          <button class="outline-btn" @click="copy('browser_code')">
            <Copy :size="14" />浏览器登录码
          </button>
        </div>
        <p v-if="copied" role="status">{{ copied }}</p>
        <input
          v-if="issued"
          class="field"
          :value="issued"
          readonly
          aria-label="登录凭据"
          @focus="($event.target as HTMLInputElement).select()"
          @blur="issued = ''"
        />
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
        <button class="outline-btn" @click="logout">退出账号</button>
      </fieldset>
      <details v-if="machine.policy">
        <summary>连接策略</summary>
        <label v-for="(title, k) in keys" :key="k" class="mt-2 flex gap-2">
          <input
            type="checkbox"
            :disabled="!!busy || k === 'p2p' || k === 'auto_upgrade'"
            :checked="machine.policy[k]"
            @change="toggle(k, !machine.policy[k])"
          />
          {{ title }}{{ k === 'p2p' || k === 'auto_upgrade' ? '（当前版本暂不支持）' : '' }}
        </label>
      </details>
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
.outline-btn,
.filled {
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
.filled {
  color: var(--bg-canvas);
  background: var(--text-primary);
}
button:disabled,
fieldset:disabled {
  opacity: 0.55;
}
</style>

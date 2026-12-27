<script setup lang="ts">
import { computed, ref } from 'vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import Switch from '@/components/ui/Switch.vue';
import SettingRow from './SettingRow.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { useAuthStore } from '@/stores/auth';
import type { Network, TunnelPortStatus } from '@/types/auth';
import {
  defaultTunnelPort,
  isPublicDomain,
  localHttpOnly,
  maxPublicDomains,
} from '@/lib/publicDomains';
import { copyToClipboard } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import { workspacePath } from '@/router';

const admin = useAuthStore().client.admin;
const localOnly = localHttpOnly();
const network = ref<Network>();
const domains = ref<string[]>([]);
const tunnel = ref<TunnelPortStatus>();
const editing = ref('');
const draft = ref('');
const invalid = ref('');
const portDraft = ref(String(defaultTunnelPort));
const portInvalid = ref('');
const accessDescription = computed(() => {
  if (network.value?.public_access_enabled) return '已开放 · 仅允许下面列出的域名访问';
  if (!tunnel.value?.tunnel_active && tunnel.value?.restart_required) {
    return '已关闭 · 隧道端口已保存，请重启服务后再开启';
  }
  if (!tunnel.value?.tunnel_active) return '已关闭 · 请先在下方配置隧道端口并重启服务';
  if (!domains.value.length) return '已关闭 · 请先在下方添加域名';
  return '已关闭 · 隧道与域名已就绪，可开启公网访问';
});
const tunnelDescription = computed(() => {
  const current = tunnel.value;
  if (!current) return '';
  if (current.env_override) {
    const label = current.port === null ? '已关闭' : String(current.port);
    return `当前由环境变量 CURIO_TUNNEL_PORT 控制（${label}）。如需在此修改，请取消该变量并重启服务。`;
  }
  if (current.restart_required) {
    const saved = current.saved_port === null ? '关闭' : String(current.saved_port);
    const active = current.active_port === null ? '未开启' : String(current.active_port);
    return `待重启生效 · 已保存为 ${saved}，当前监听 ${active}。`;
  }
  if (current.tunnel_active) {
    const active = current.active_port ?? current.port;
    const target = active === null ? '专用隧道上游' : `127.0.0.1:${active}`;
    return `已监听 ${target} · 请确认穿透工具转发到此地址。`;
  }
  return `尚未开启 · 默认建议 ${defaultTunnelPort}，保存后需重启服务生效。`;
});
const workspaceUrl = (name: string) => 'https://' + name + workspacePath;
async function copyAddress(name: string) {
  const copied = await copyToClipboard(workspaceUrl(name)).catch(() => false);
  if (copied) pushToast('已复制工作区地址');
  else pushToast('复制失败，请选取工作区地址手动复制。', { variant: 'warning' });
}
const actions = useAccountActions(async () => {
  if (localOnly) return;
  const [state, names, portState] = await Promise.all([
    admin.network(),
    admin.domains(),
    admin.tunnelPort(),
  ]);
  network.value = state;
  domains.value = names.domains;
  tunnel.value = portState;
  portDraft.value = String(portState.saved_port ?? portState.port ?? defaultTunnelPort);
  editing.value = draft.value = invalid.value = portInvalid.value = '';
});
function access(enabled: boolean) {
  const current = network.value;
  if (!current) return;
  void actions.ask({
    title: enabled ? '开放公网访问' : '关闭公网访问',
    target: '全部已添加的公网域名',
    description: enabled
      ? '开启后，手机等设备就能通过下面这些域名访问 Curio。请确认内网穿透和 HTTPS 已配置好，并保留外层访问保护。'
      : '关闭后，通过公网登录的设备都会立即下线，本机电脑上仍可正常使用。',
    submit: () => admin.setNetwork(current.revision, enabled),
  });
}
function edit(name = '') {
  draft.value = editing.value = name;
  invalid.value = '';
  document.getElementById('domain-draft')?.focus();
}
function save() {
  const previous = domains.value;
  const raw = draft.value.trim().replace(/^https:\/\/([^/]+)\/?$/i, '$1');
  const name = raw.toLowerCase();
  if (!/^\p{ASCII}+$/u.test(raw) || !isPublicDomain(name)) {
    invalid.value = '请填写完整域名（如 chat.example.org），不要包含 * 号、端口号或路径。';
  } else if (previous.includes(name)) {
    invalid.value = '这个域名已经添加过了。';
  } else if (!editing.value && previous.length >= maxPublicDomains) {
    invalid.value = `最多只能添加 ${maxPublicDomains} 个域名。`;
  } else {
    const next = editing.value
      ? previous.map((item) => (item === editing.value ? name : item))
      : [...previous, name];
    void actions.ask({
      title: editing.value ? '修改域名' : '添加域名',
      target: editing.value ? editing.value + ' → ' + name : name,
      description: editing.value
        ? '通过旧域名登录的设备会立即下线并断开连接。请确认新域名归你所有。'
        : '请确认这个域名归你所有。开启公网访问后，就能用它登录 Curio。',
      submit: () => admin.domains({ previous, domains: next }),
    });
    return;
  }
  document.getElementById('domain-draft')?.focus();
}
function remove(name: string) {
  const previous = domains.value;
  void actions.ask({
    title: '删除域名',
    target: name,
    description:
      '通过这个域名登录的设备会立即下线并断开连接。' +
      (previous.length === 1 ? '删除最后一个域名后，公网访问也会自动关闭。' : ''),
    submit: () => admin.domains({ previous, domains: previous.filter((item) => item !== name) }),
  });
}
function savePort() {
  const current = tunnel.value;
  if (!current || current.env_override) return;
  const raw = portDraft.value.trim();
  const parsed = /^\d{1,5}$/.test(raw) ? Number(raw) : NaN;
  if (!Number.isInteger(parsed) || parsed < 1 || parsed > 65535) {
    portInvalid.value = '请填写 1 至 65535 之间的整数端口。';
  } else if (parsed === current.local_port) {
    portInvalid.value = `隧道端口不能与当前本机访问端口（${current.local_port}）相同。`;
  } else {
    void actions.ask({
      title: '保存隧道端口',
      target: `127.0.0.1:${parsed}`,
      description: '保存后需重启服务生效，并确保内网穿透转发到此地址。',
      submit: () => admin.tunnelPort({ previous: current.saved_port, port: parsed }),
    });
    return;
  }
  document.getElementById('tunnel-port-draft')?.focus();
}
function disablePort() {
  const current = tunnel.value;
  if (!current || current.env_override || current.saved_port === null) return;
  void actions.ask({
    title: '关闭隧道端口',
    target: `127.0.0.1:${current.saved_port}`,
    description: '将立即关闭公网访问并下线公网设备，重启服务后释放该监听端口。',
    submit: () => admin.tunnelPort({ previous: current.saved_port, port: null }),
  });
}
</script>
<template>
  <SettingRow
    v-if="localOnly"
    label="开放公网访问"
    description="HTTP 模式仅限本机。需要远程访问时，请设置 CURIO_HTTPS=on 并重启，再配置专用入口和域名。"
  >
    <Switch aria-label="开放公网访问" :model-value="false" disabled />
  </SettingRow>
  <AccountActions v-else :actions="actions">
    <template #intro
      >在这里登记你的 HTTPS 域名后，就能在手机或其他电脑上远程打开 Curio（需提前配好支持 WebSocket 且保留原始域名的穿透隧道）。</template
    >
    <SettingRow v-if="network" label="开放公网访问" :description="accessDescription">
      <Switch
        aria-label="开放公网访问"
        :model-value="network.public_access_enabled"
        :disabled="
          actions.busy ||
          (!network.public_access_enabled && (!domains.length || !tunnel?.tunnel_active))
        "
        @update:model-value="access"
      />
    </SettingRow>
    <h3 class="font-semibold">公网域名</h3>
    <form class="space-y-2" @submit.prevent="save">
      <label for="domain-draft">{{ editing ? '修改域名' : '添加域名' }}</label>
      <div class="flex flex-wrap gap-2">
        <Input
          id="domain-draft"
          v-model="draft"
          class="min-w-0 flex-1 basis-44"
          autocomplete="off"
          autocapitalize="none"
          :spellcheck="false"
          placeholder="chat.example.org"
          :disabled="actions.busy"
          :aria-invalid="!!invalid"
          aria-describedby="domain-error"
          @input="invalid = ''"
        />
        <Button v-if="editing" variant="outline" :disabled="actions.busy" @click="edit()"
          >取消</Button
        >
        <Button
          type="submit"
          :disabled="actions.busy || !draft.trim() || draft.trim() === editing"
          >{{ editing ? '保存修改' : '添加域名' }}</Button
        >
      </div>
      <p id="domain-error" role="alert" class="text-xs text-[var(--status-danger)]">
        {{ invalid }}
      </p>
    </form>
    <p v-if="!domains.length" class="meta">尚未添加公网域名</p>
    <ul>
      <li v-for="name in domains" :key="name" class="record">
        <div class="break-all select-all">{{ workspaceUrl(name) }}</div>
        <div class="controls">
          <Button
            size="sm"
            variant="outline"
            :disabled="actions.busy || !!editing"
            @click="copyAddress(name)"
            >复制工作区地址</Button
          >
          <Button
            size="sm"
            variant="outline"
            :disabled="actions.busy || !!editing"
            @click="edit(name)"
            >修改</Button
          >
          <Button
            size="sm"
            variant="destructiveOutline"
            :disabled="actions.busy || !!editing"
            @click="remove(name)"
            >删除</Button
          >
        </div>
      </li>
    </ul>
    <template v-if="tunnel">
      <h3 class="font-semibold">隧道上游端口</h3>
      <p class="meta">{{ tunnelDescription }}</p>
      <form class="space-y-2" @submit.prevent="savePort">
        <label for="tunnel-port-draft">本地回环端口（仅绑定 127.0.0.1）</label>
        <div class="flex flex-wrap gap-2">
          <Input
            id="tunnel-port-draft"
            v-model="portDraft"
            class="min-w-0 flex-1 basis-36"
            inputmode="numeric"
            autocomplete="off"
            :spellcheck="false"
            :placeholder="String(defaultTunnelPort)"
            :disabled="actions.busy || tunnel.env_override"
            :aria-invalid="!!portInvalid"
            aria-describedby="tunnel-port-error"
            @input="portInvalid = ''"
          />
          <Button
            type="submit"
            :disabled="
              actions.busy ||
              tunnel.env_override ||
              !portDraft.trim() ||
              (tunnel.saved_port !== null && portDraft.trim() === String(tunnel.saved_port))
            "
            >{{ tunnel.saved_port === null ? '保存并启用' : '保存端口' }}</Button
          >
          <Button
            v-if="tunnel.saved_port !== null && !tunnel.env_override"
            variant="destructiveOutline"
            :disabled="actions.busy"
            @click="disablePort"
            >关闭隧道</Button
          >
        </div>
        <p id="tunnel-port-error" role="alert" class="text-xs text-[var(--status-danger)]">
          {{ portInvalid }}
        </p>
      </form>
    </template>
  </AccountActions>
</template>

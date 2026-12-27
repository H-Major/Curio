<script setup lang="ts">
import { ref } from 'vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import Switch from '@/components/ui/Switch.vue';
import SettingRow from './SettingRow.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { useAuthStore } from '@/stores/auth';
import type { Network } from '@/types/auth';
import { isPublicDomain, localHttpOnly, maxPublicDomains } from '@/lib/publicDomains';
import { copyToClipboard } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import { workspacePath } from '@/router';

const admin = useAuthStore().client.admin;
const localOnly = localHttpOnly();
const network = ref<Network>();
const domains = ref<string[]>([]);
const editing = ref('');
const draft = ref('');
const invalid = ref('');
const workspaceUrl = (name: string) => 'https://' + name + workspacePath;
async function copyAddress(name: string) {
  const copied = await copyToClipboard(workspaceUrl(name)).catch(() => false);
  if (copied) pushToast('已复制工作区地址');
  else pushToast('复制失败，请选取工作区地址手动复制。', { variant: 'warning' });
}
const actions = useAccountActions(async () => {
  if (localOnly) return;
  const [state, names] = await Promise.all([admin.network(), admin.domains()]);
  network.value = state;
  domains.value = names.domains;
  editing.value = draft.value = invalid.value = '';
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
    <SettingRow
      v-if="network"
      label="开放公网访问"
      :description="
        network.public_access_enabled
          ? '已开放 · 仅允许下面列出的域名访问'
          : '已关闭 · 请先在下方添加域名并配好隧道入口'
      "
    >
      <Switch
        aria-label="开放公网访问"
        :model-value="network.public_access_enabled"
        :disabled="actions.busy || (!domains.length && !network.public_access_enabled)"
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
  </AccountActions>
</template>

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
import { isPublicDomain, maxPublicDomains } from '@/lib/publicDomains';

const admin = useAuthStore().client.admin;
const network = ref<Network>();
const domains = ref<string[]>([]);
const editing = ref('');
const draft = ref('');
const invalid = ref('');
const actions = useAccountActions(async () => {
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
    target: '全部已登记域名',
    description: enabled
      ? '所有已登记域名将可用于登录。请确保专用隧道和 HTTPS 已配置，并保留现有外部认证。'
      : '全部公网会话和连接将立即失效，独立本机入口仍可登录。',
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
    invalid.value = '请填写完整域名，不含通配符、端口或路径。';
  } else if (previous.includes(name)) {
    invalid.value = '此域名已添加。';
  } else if (!editing.value && previous.length >= maxPublicDomains) {
    invalid.value = `最多可添加 ${maxPublicDomains} 个域名。`;
  } else {
    const next = editing.value
      ? previous.map((item) => (item === editing.value ? name : item))
      : [...previous, name];
    void actions.ask({
      title: editing.value ? '修改域名' : '添加域名',
      target: editing.value ? editing.value + ' → ' + name : name,
      description: editing.value
        ? '将撤销原域名的会话并断开实时连接。请确认新域名由你控制。'
        : '请确认此域名由你控制。启用公网后，可通过此域名登录。',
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
      '将撤销该域名的会话并断开实时连接。' +
      (previous.length === 1 ? '删除最后一个域名会同时关闭公网访问。' : ''),
    submit: () => admin.domains({ previous, domains: previous.filter((item) => item !== name) }),
  });
}
</script>
<template>
  <AccountActions :actions="actions">
    <template #intro
      >手机等远程设备通过已登记的 HTTPS 域名登录。专用隧道须保留原始 Host，并支持
      WebSocket。</template
    >
    <SettingRow
      v-if="network"
      label="开放公网访问"
      :description="
        network.public_access_enabled
          ? '已开放 · 仅允许已登记域名'
          : '已关闭 · 开放前请先登记域名并配置专用隧道入口'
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
        <div>{{ name }}</div>
        <div class="controls">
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

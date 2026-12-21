<script setup lang="ts">
import { computed, ref } from 'vue';
import { useSettingsStore } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import Switch from '@/components/ui/Switch.vue';
import SettingRow from './SettingRow.vue';
import AccountActions from './AccountActions.vue';
import SandboxPanel from './SandboxPanel.vue';
import { vFocusPolicy, useAccountActions } from './accountActions';
import { useAuthStore } from '@/stores/auth';
import type { Policy, Endpoint, Endpoints, EndpointRequest } from '@/types/auth';
const props = defineProps<{ localAdmin: boolean; focusPolicy?: boolean }>();
defineEmits<{ users: [] }>();
const admin = useAuthStore().client.admin;
const policy = ref<Policy>();
const endpoints = ref<Endpoints>();
const diagnostics = ref(false);
const settings = useSettingsStore();
const targets = computed(() => [...settings.registered.values()].filter(h => h.features.custom_endpoint));
const harness = ref<EndpointRequest['harness_id']>('');
const url = ref('');
const invalid = ref('');
const actions = useAccountActions(async () => {
  [policy.value, endpoints.value] = await Promise.all([
    admin.policy(),
    props.localAdmin ? admin.endpoints() : undefined,
  ]);
});
function changeSandbox(enabled: boolean) {
  const current = policy.value;
  if (!current || (!enabled && current.user_access_enabled)) return;
  void actions.ask({
    title: enabled ? '启用沙箱' : '关闭沙箱',
    target: '系统安全策略 · 切换后会停止受影响的任务',
    description: enabled
      ? '使用自动沙箱策略。开放普通访问还需在用户管理中单独开启。'
      : current.ever_multi_user
        ? '本机已承载过多用户数据，关闭后将暂停受管程序。历史记录仍可查看。'
        : '关闭后将暂停全部受管程序。个人连接和历史记录会保留，重新启用沙箱后可继续使用。',
    danger: !enabled,
    submit: () => admin.updatePolicy(current.revision, { sandbox_mode: enabled ? 'auto' : 'off' }),
  });
}
function approve() {
  const current = endpoints.value;
  if (!current || !props.localAdmin) return;
  const base_url = url.value.trim();
  if (
    !/^https:\/\/[A-Za-z0-9.-]+(?::[1-9][0-9]{0,4})?(?:\/[a-zA-Z0-9._~-]+)*\/?$/.test(base_url) ||
    base_url.split('/').some((p) => p === '.' || p === '..')
  ) {
    invalid.value = '请填写准确的公网 HTTPS 地址，不含账号、密钥、查询参数或片段。';
    document.getElementById('endpoint-url')?.focus();
    return;
  }
  const harness_id = harness.value;
  if (!targets.value.some(h => h.harness_id === harness_id)) {
    invalid.value = '请选择适用的工具。';
    return;
  }
  void actions.ask({
    title: '批准端点',
    target: label(harness_id) + ' · ' + base_url,
    description:
      '所有用户都能选择这个地址。服务方可收到用户提交的密钥和消息，请先核实服务提供方和完整路径。',
    async submit() {
      await admin.approveEndpoint(current.revision, { harness_id, base_url });
      url.value = '';
    },
  });
}
function label(id: Endpoint['harness_id']) {
  return settings.registered.get(id)?.display_name || id;
}
function revoke(item: Endpoint) {
  const current = endpoints.value;
  if (!current || !props.localAdmin) return;
  void actions.ask({
    title: '撤销批准',
    target: label(item.harness_id) + ' · ' + item.base_url,
    description: '将中止所有人使用此端点的任务。已发送的请求仍可能产生费用。',
    submit: () => admin.revokeEndpoint(current.revision, item.id),
  });
}
</script>
<template>
  <AccountActions :actions="actions">
    <template #intro
      >沙箱策略作用于所有用户。组件安装、系统提权和主机诊断请在服务电脑上办理。</template
    >
    <div v-if="policy" id="sandbox-policy" v-focus-policy="focusPolicy" tabindex="-1">
      <SettingRow
        label="沙箱"
        :description="policy.sandbox_mode === 'auto' ? '已启用 · 自动' : '已关闭'"
      >
        <Switch
          :model-value="policy.sandbox_mode === 'auto'"
          :disabled="actions.busy || policy.user_access_enabled"
          aria-label="沙箱"
          @update:model-value="changeSandbox"
        />
      </SettingRow>
      <div
        v-if="policy.user_access_enabled"
        class="flex flex-wrap items-center gap-2 rounded-md bg-[var(--bg-subtle)] p-3"
      >
        请先关闭普通用户注册、登录
        <Button variant="outline" size="sm" :disabled="actions.busy" @click="$emit('users')"
          >前往用户管理</Button
        >
      </div>
      <p v-else-if="policy.ever_multi_user" class="meta">
        本机已承载过多用户数据。关闭沙箱会暂停受管程序，不能恢复直接执行。
      </p>
    </div>
    <details
      v-if="localAdmin && policy"
      class="space-y-3"
      @toggle="diagnostics = ($event.currentTarget as HTMLDetailsElement).open"
    >
      <summary class="cursor-pointer font-medium">本机沙箱组件与下载线路</summary>
      <SandboxPanel
        v-if="diagnostics"
        :key="policy.revision"
        :revision="policy.revision"
        @changed="actions.reload()"
      />
    </details>
    <template v-if="localAdmin && endpoints">
      <div>
        <h3 class="font-semibold">自定义模型端点</h3>
        <p class="meta">
          逐一批准可选的公网 HTTPS 地址。修改地址需单独批准新地址，密钥由用户在个人连接中填写。
        </p>
      </div>
      <form v-if="targets.length" class="space-y-2" @submit.prevent="approve">
        <label for="endpoint-url">服务地址</label>
        <div class="flex flex-wrap gap-2">
          <select
            v-model="harness"
            aria-label="端点所属 Harness"
            :disabled="actions.busy"
            class="max-w-full rounded-md border bg-[var(--bg-surface)] px-2"
          >
            <option disabled value="">选择工具</option>
            <option v-for="h in targets" :key="h.harness_id" :value="h.harness_id">{{ h.display_name }}</option>
          </select>
          <Input
            id="endpoint-url"
            v-model="url"
            class="min-w-0 flex-1 basis-44"
            autocomplete="off"
            autocapitalize="none"
            :spellcheck="false"
            :disabled="actions.busy"
            :aria-invalid="!!invalid"
            aria-describedby="endpoint-error"
            placeholder="https://api.example.org/v1"
            @input="invalid = ''"
          />
          <Button type="submit" :disabled="actions.busy || !url.trim()">批准端点</Button>
        </div>
        <p id="endpoint-error" role="alert" class="text-xs text-[var(--status-danger)]">
          {{ invalid }}
        </p>
      </form>
      <p v-if="!endpoints.items.length" class="meta">暂无获批端点</p>
      <ul>
        <li v-for="item in endpoints.items" :key="item.id" class="record">
          <div>
            {{ item.base_url }}
            <p class="meta">{{ label(item.harness_id) }}</p>
          </div>
          <Button
            size="sm"
            variant="destructiveOutline"
            :disabled="actions.busy"
            @click="revoke(item)"
            >撤销批准</Button
          >
        </li>
      </ul>
    </template>
  </AccountActions>
</template>

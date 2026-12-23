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
const settings = useSettingsStore();
const targets = computed(() =>
  [...settings.registered.values()].filter((h) => h.features.custom_endpoint),
);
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
  if (!current || (!enabled && (current.user_access_enabled || current.demo_enabled))) return;
  void actions.ask({
    title: enabled ? '开启沙箱' : '关闭沙箱',
    target: '所有用户的 AI 程序运行保护 · 切换会停止正在生成的回答',
    description: enabled
      ? '开启后，AI 程序将在沙箱内安全运行。如需开放给其他人使用，请再去「用户管理」开启。'
      : current.ever_multi_user
        ? '这台电脑已有其他用户的数据，关闭沙箱后会暂停所有 AI 问答，历史对话仍可查看。'
        : '关闭沙箱后会暂停所有 AI 问答，你的连接和历史记录会保留，重新开启沙箱即可恢复。',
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
    invalid.value = '请填写完整的公网 HTTPS 地址（如 https://api.example.org/v1），不要包含账号、密钥或 ?/# 后的参数。';
    document.getElementById('endpoint-url')?.focus();
    return;
  }
  const harness_id = harness.value;
  if (!targets.value.some((h) => h.harness_id === harness_id)) {
    invalid.value = '请选择适用的 Harness。';
    return;
  }
  void actions.ask({
    title: '允许该服务地址',
    target: label(harness_id) + ' · ' + base_url,
    description:
      '允许后，所有用户都能在个人连接里选择这个地址。对方服务器会收到用户填写的 API Key 和对话内容，请确认服务可信。',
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
    title: '取消允许',
    target: label(item.harness_id) + ' · ' + item.base_url,
    description: '取消后，所有人使用这个地址正在生成的回答都会停止。',
    submit: () => admin.revokeEndpoint(current.revision, item.id),
  });
}
</script>
<template>
  <AccountActions :actions="actions">
    <template #intro
      >沙箱限制 AI 程序的访问范围，保护所有用户的文件和隐私。可在这里检测和安装服务电脑的沙箱组件。若系统要求授权，请在服务电脑上确认。</template
    >
    <div v-if="policy" id="sandbox-policy" v-focus-policy="focusPolicy" tabindex="-1">
      <SettingRow
        label="沙箱"
        :description="policy.sandbox_mode === 'auto' ? '已开启 · 自动保护 AI 程序运行环境' : '已关闭 · AI 问答已暂停'"
      >
        <Switch
          :model-value="policy.sandbox_mode === 'auto'"
          :disabled="actions.busy || policy.user_access_enabled || policy.demo_enabled"
          aria-label="沙箱"
          @update:model-value="changeSandbox"
        />
      </SettingRow>
      <div
        v-if="policy.user_access_enabled || policy.demo_enabled"
        class="flex flex-wrap items-center gap-2 rounded-md bg-[var(--bg-subtle)] p-3"
      >
        {{
          policy.demo_enabled
            ? '请先关闭体验模式和已开放的普通用户访问。'
            : '当前已开放普通用户访问，想关闭沙箱请先去关闭普通用户访问'
        }}
        <Button variant="outline" size="sm" :disabled="actions.busy" @click="$emit('users')"
          >前往用户管理</Button
        >
      </div>
      <p v-else-if="policy.ever_multi_user" class="meta">
        这台电脑已有其他用户数据。关闭沙箱会暂停所有 AI 问答，不再支持无沙箱运行。
      </p>
    </div>
    <SandboxPanel
      v-if="policy"
      :key="policy.revision"
      :revision="policy.revision"
      @changed="actions.reload()"
    />
    <template v-if="localAdmin && endpoints">
      <div>
        <h3 class="font-semibold">允许的自定义服务地址</h3>
        <p class="meta">
          在这里添加信任的第三方模型接口地址后，大家才能在自己的连接里选用它（API Key 由每个人自己填写）。
        </p>
      </div>
      <form v-if="targets.length" class="space-y-2" @submit.prevent="approve">
        <label for="endpoint-url">服务地址</label>
        <div class="flex flex-wrap gap-2">
          <select
            v-model="harness"
            aria-label="所属 Harness"
            :disabled="actions.busy"
            class="max-w-full rounded-md border bg-[var(--bg-surface)] px-2"
          >
            <option disabled value="">选择 Harness</option>
            <option v-for="h in targets" :key="h.harness_id" :value="h.harness_id">
              {{ h.display_name }}
            </option>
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
          <Button type="submit" :disabled="actions.busy || !url.trim()">允许该地址</Button>
        </div>
        <p id="endpoint-error" role="alert" class="text-xs text-[var(--status-danger)]">
          {{ invalid }}
        </p>
      </form>
      <p v-if="!endpoints.items.length" class="meta">还没有添加自定义服务地址</p>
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
            >取消允许</Button
          >
        </li>
      </ul>
    </template>
  </AccountActions>
</template>

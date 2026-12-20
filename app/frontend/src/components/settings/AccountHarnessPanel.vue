<script setup lang="ts">
import { computed, shallowRef } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { harnessLabel } from '@/lib/harnessLabel';
import type { PersonalPage } from '@/types/api';
import type { Policy } from '@/types/auth';
import Switch from '@/components/ui/Switch.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import SettingRow from './SettingRow.vue';

const props = defineProps<{ harnessId: string }>();
const auth = useAuthStore();
const settings = useSettingsStore();
const id = props.harnessId; // The parent keys this panel by id.
const label = harnessLabel(id);
const canManage = computed(
  () =>
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.permissions.includes('harness.manage'),
);
const policy = shallowRef<Policy>();
const page = shallowRef<PersonalPage>();
const actions = useAccountActions(async () => {
  const [personal, current] = await Promise.all([
    auth.client.personalPage(id),
    canManage.value ? auth.client.admin.policy() : undefined,
    settings.refreshCapabilities(),
  ]);
  if (personal.harness_id !== id) throw new Error();
  page.value = personal;
  policy.value = current;
});
const capability = computed(() =>
  settings.accountCapabilities?.harnesses.find((h) => h.harness_id === id),
);
const global = computed(() => policy.value?.harnesses.find((item) => item.harness_id === id));
const enabled = computed(() => capability.value?.global_enabled === true);
const status = computed(() => {
  if (!enabled.value) return '管理员已全局停用。历史记录和个人配置仍保留。';
  if (!page.value?.enabled) return '已为本人停用。';
  if (capability.value?.available) return '可用';
  if (capability.value?.reason === 'LOGIN_REQUIRED') return '请添加或重新授权本人的连接。';
  if (capability.value?.reason === 'VAULT_UNAVAILABLE')
    return '无法读取个人凭据，请联系管理员检查密钥。';
  return '程序或连接暂不可用，请联系管理员。';
});
function scopeChange(value: boolean) {
  const current = policy.value;
  if (!current || !canManage.value || !global.value) return;
  void actions.ask({
    title: value ? '全局启用' : '全局停用',
    target: label,
    danger: !value,
    description: value
      ? '允许用户配置本人的连接。已有用户的个人开关保持不变。'
      : '将中止所有用户在此服务的任务，历史记录和个人凭据保留。已发出的请求仍可能计费。',
    submit: () => auth.client.admin.setHarness(id, current.revision, value),
  });
}
function personalChange(value: boolean) {
  const current = page.value;
  if (!current || (value && !enabled.value)) return;
  void actions.ask({
    title: value ? '为本人启用' : '为本人停用',
    target: label,
    danger: !value,
    recent: false,
    description: value
      ? '只使用你自己的连接与配置。'
      : '将中止本人在此服务的任务，保留历史记录和凭据。已经发出的请求仍可能计费。',
    submit: () => auth.client.setPersonalEnabled(id, current.revision, value),
  });
}
</script>

<template>
  <AccountActions :actions="actions">
    <template #intro>{{ label }} 的连接只供本人使用。可在本人登录的设备上管理。</template>
    <section v-if="canManage && global" class="border-b border-[var(--border-default)]">
      <h3 class="font-semibold">全局管理</h3>
      <SettingRow
        :label="'全局启用 ' + label"
        description="仅通过隔离验收的程序可以启用。停用将中止所有人使用这项服务的任务。"
      >
        <Switch
          :aria-label="'全局启用 ' + label"
          :model-value="global.enabled"
          :disabled="actions.busy"
          @update:model-value="scopeChange"
        />
      </SettingRow>
    </section>
    <section v-if="page">
      <h3 class="font-semibold">个人设置</h3>
      <SettingRow :label="'启用 ' + label + '（仅对我生效）'" :description="status">
        <Switch
          :aria-label="'为本人启用 ' + label"
          :model-value="page.enabled"
          :disabled="actions.busy || (!enabled && !page.enabled)"
          @update:model-value="personalChange"
        />
      </SettingRow>
      <h3 class="mt-2 font-semibold">我的连接</h3>
      <p v-if="!page.connections.length" class="meta">暂时没有个人连接。</p>
      <div v-for="item in page.connections" :key="item.id" class="record">
        <div>
          <p class="break-words">{{ item.alias }}</p>
          <p class="meta">
            {{
              item.needs_reauth
                ? '需重新授权'
                : item.pending_approval
                  ? '等待管理员批准端点'
                  : !item.enabled
                    ? '已停用'
                    : item.remote_allowed
                      ? '本人跨设备使用'
                      : '仅限本人在本机使用'
            }}
          </p>
        </div>
      </div>
    </section>
  </AccountActions>
</template>

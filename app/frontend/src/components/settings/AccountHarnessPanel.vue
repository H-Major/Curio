<script setup lang="ts">
import { computed, inject, shallowRef, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { harnessLabel } from '@/lib/harnessLabel';
import type { PersonalPage } from '@/types/api';
import type { Endpoint, Policy } from '@/types/auth';
import { isAdapter } from '@/lib/personal';
import { harnessSectionKey } from '@/composables/useConnectionSettings';
import HarnessSection from './HarnessSection.vue';
import CodexModelSettings from '@/components/modals/CodexModelSettings.vue';
import HarnessDefaults from '@/components/modals/HarnessDefaults.vue';
import PersonalConnections from './connections/PersonalConnections.vue';
import PersonalModels from './connections/PersonalModels.vue';
import { canExecute } from './connections/choices';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import SettingRow from './SettingRow.vue';
import ProgramPanel from './ProgramPanel.vue';

const props = defineProps<{ harnessId: string }>();
const auth = useAuthStore();
const settings = useSettingsStore();
const id = props.harnessId; // The parent keys this panel by id.
const label = harnessLabel(id);
const client = isAdapter(id) ? auth.client.connections(id) : null;
const section = inject(harnessSectionKey, null);
const canNavigate = section !== null;
function connect() {
  if (section) section.value = id === 'opencode' ? 'providers' : 'connection';
}
const endpoints = shallowRef<Endpoint[]>([]);
const canManage = computed(
  () =>
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.permissions.includes('harness.manage'),
);
const policy = shallowRef<Policy>();
const canEnable = shallowRef(false);
const page = shallowRef<PersonalPage>();
async function loadPage(refreshCapabilities = true) {
  const [personal, current, targets] = await Promise.all([
    auth.client.personalPage(id),
    canManage.value ? auth.client.admin.policy() : undefined,
    id === 'opencode' || id === 'dsh' ? auth.client.endpointChoices() : undefined,
    refreshCapabilities ? settings.refreshCapabilities() : undefined,
  ]);
  if (personal.harness_id !== id || personal.login) throw new Error();
  endpoints.value = targets?.items.filter((e) => e.harness_id === id) ?? [];
  page.value = personal;
  policy.value = current;
}
const actions = useAccountActions(loadPage);
const capability = computed(() =>
  settings.accountCapabilities?.harnesses.find((h) => h.harness_id === id),
);
const global = computed(() => policy.value?.harnesses.find((item) => item.harness_id === id));
const enabled = computed(() => capability.value?.global_enabled === true);
const permitted = computed(
  () =>
    enabled.value &&
    capability.value?.personal_enabled &&
    page.value?.enabled &&
    page.value.global_enabled &&
    page.value.reason === null,
);
const mayCheck = computed(
  () =>
    !!client &&
    !!permitted.value &&
    !!page.value?.connections.some((c) => c.enabled && canExecute(c, auth.view?.entry)),
);
// A migrated connection or a new program fingerprint can leave the catalog empty.
const needsCheck = computed(
  () =>
    mayCheck.value && !capability.value?.available && capability.value?.reason === 'LOGIN_REQUIRED',
);
// A WS invalidation can change the sample reader, credentials or endpoints
// without changing model IDs. Don't fetch capabilities again on this path.
watch(capability, () => {
  if (actions.ready) void actions.reload(() => loadPage(false));
});
const status = computed(() => {
  if (!enabled.value) return '管理员已全局停用。历史记录和个人配置仍保留。';
  if (!page.value?.enabled) return '已为本人停用。';
  if (capability.value?.available) return '可用';
  if (needsCheck.value) return '请先检查个人连接，刷新模型目录。';
  if (capability.value?.reason === 'LOGIN_REQUIRED' && client && permitted.value) {
    const { connections } = page.value;
    if (!connections.length) return '请添加本人的连接。';
    if (connections.every((c) => c.needs_reauth)) return '请重新授权本人的连接。';
    if (id !== 'codex' && connections.some((c) => !c.enabled && canExecute(c, auth.view?.entry)))
      return '请启用本人的连接。';
    return '请查看个人连接的状态与使用范围。';
  }
  if (capability.value?.reason === 'VAULT_UNAVAILABLE')
    return '无法读取个人凭据，请联系管理员检查密钥。';
  return '程序或连接暂不可用，请联系管理员。';
});
function scopeChange(value: boolean) {
  const current = policy.value;
  if (!current || !canManage.value || !global.value || (value && client && !canEnable.value))
    return;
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
          :disabled="actions.busy || (!!client && !global.enabled && !canEnable)"
          @update:model-value="scopeChange"
        />
      </SettingRow>
      <ProgramPanel
        v-if="client"
        :key="id"
        :harness-id="id"
        @changed="actions.reload()"
        @ready="canEnable = $event"
      />
    </section>
    <template v-if="page">
      <HarnessSection name="connection">
        <SettingRow :label="'启用 ' + label + '（仅对我生效）'" :description="status">
          <Switch
            :aria-label="'为本人启用 ' + label"
            :model-value="page.enabled"
            :disabled="actions.busy || (!enabled && !page.enabled)"
            @update:model-value="personalChange"
          />
        </SettingRow>
        <PersonalConnections
          v-if="client && id !== 'opencode'"
          :actions="actions"
          :page="page"
          :client="client"
          :endpoints="endpoints"
          :permitted="!!permitted"
          :may-check="mayCheck"
        />
        <template v-else-if="!client">
          <h4 class="font-semibold">我的连接</h4>
          <p v-for="item in page.connections" :key="item.id" class="meta break-words">
            {{ item.alias }} · {{ item.enabled ? '已启用' : '已停用' }}
          </p>
        </template>
      </HarnessSection>
      <HarnessSection v-if="client && id === 'opencode'" name="providers">
        <PersonalConnections
          :actions="actions"
          :page="page"
          :client="client"
          :endpoints="endpoints"
          :permitted="!!permitted"
          :may-check="mayCheck"
        />
      </HarnessSection>
      <CodexModelSettings
        v-if="id === 'codex' && settings.activeHarnessId === id && capability?.available"
        @connection="connect"
      />
      <HarnessSection v-else name="models">
        <p v-if="!capability?.available || (client && !permitted)" class="meta">
          当前没有可用模型。已有设置与历史记录保留，不会自动换用其他连接。
          <Button v-if="needsCheck && canNavigate" size="sm" variant="ghost" @click="connect">
            前往我的连接
          </Button>
        </p>
        <PersonalModels
          v-else-if="client && id !== 'codex'"
          :client="client"
          :actions="actions"
          :page="page"
          @connect="connect"
        />
        <HarnessDefaults v-else-if="settings.activeHarnessId !== id" :harness-id="id" />
        <p v-else class="meta">默认组合可在「模型与搜索」设置。</p>
      </HarnessSection>
    </template>
  </AccountActions>
</template>

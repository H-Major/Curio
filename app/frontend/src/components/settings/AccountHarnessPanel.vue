<script setup lang="ts">
import { computed, inject, shallowRef, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { harnessLabel } from '@/lib/harnessLabel';
import type { PersonalPage } from '@/types/api';
import type { Endpoint, Policy } from '@/types/auth';
import { harnessSectionKey } from '@/composables/useConnectionSettings';
import HarnessSection from './HarnessSection.vue';
import PersonalConnections from './connections/PersonalConnections.vue';
import PersonalModels from './connections/PersonalModels.vue';
import { canExecute } from './connections/choices';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { ArrowUp, RefreshCw } from 'lucide-vue-next';
import ProgramPanel from './ProgramPanel.vue';

const props = defineProps<{ harnessId: string }>();
const auth = useAuthStore();
const settings = useSettingsStore();
const id = props.harnessId; // The parent keys this panel by id.
const label = harnessLabel(id);
const capability = computed(() => settings.registered.get(id));
const features = capability.value!.features;
const providerGroup = features.group_by === 'provider';
const client = auth.client.connections(id, features);
const section = inject(harnessSectionKey, null);
const canNavigate = section !== null;
function connect() {
  if (section) section.value = providerGroup && permitted.value ? 'providers' : 'connection';
}
const endpoints = shallowRef<Endpoint[]>([]);
const canManage = computed(
  () =>
    id !== 'fake' &&
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.permissions.includes('harness.manage'),
);
const policy = shallowRef<Policy>();
const canEnable = shallowRef(false);
const program = shallowRef<InstanceType<typeof ProgramPanel>>();
const page = shallowRef<PersonalPage>();
async function loadPage(refreshCapabilities = true) {
  const [personal, current, targets] = await Promise.all([
    auth.client.personalPage(id),
    canManage.value ? auth.client.admin.policy() : undefined,
    features.custom_endpoint ? auth.client.endpointChoices() : undefined,
    refreshCapabilities ? settings.refreshCapabilities() : undefined,
  ]);
  if (personal.harness_id !== id || personal.login) throw new Error();
  endpoints.value = targets?.items.filter((e) => e.harness_id === id) ?? [];
  page.value = personal;
  policy.value = current;
}
const actions = useAccountActions(loadPage);
function refresh() {
  void program.value?.reload();
  void actions.reload();
}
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
  if (!enabled.value) {
    if (canManage.value)
      return canEnable.value ? '请先打开上方的「全局启用」。' : '全局启用后，即可配置个人连接。';
    return '管理员已全局停用。历史记录和个人配置仍保留。';
  }
  if (!page.value?.enabled) return '打开「为我启用」，即可使用自己的连接。';
  if (capability.value?.available && permitted.value) return '';
  if (needsCheck.value) return '请先检查个人连接，刷新模型目录。';
  if (capability.value?.reason === 'LOGIN_REQUIRED' && permitted.value) {
    const { connections } = page.value;
    if (!connections.length) return '';
    if (connections.every((c) => c.needs_reauth)) return '请重新授权本人的连接。';
    if (
      features.connections === 'multiple' &&
      connections.some((c) => !c.enabled && canExecute(c, auth.view?.entry))
    )
      return '请启用本人的连接。';
    return '请查看个人连接的状态与使用范围。';
  }
  if (capability.value?.reason === 'VAULT_UNAVAILABLE')
    return '无法读取个人凭据，请联系管理员检查密钥。';
  return canManage.value ? '请在上方检查全局程序的状态。' : '程序或连接暂不可用，请联系管理员。';
});
function scopeChange(value: boolean) {
  const current = policy.value;
  if (!current || !canManage.value || !global.value || (value && !canEnable.value)) return;
  void actions.ask({
    title: value ? '全局启用' : '全局停用',
    target: label,
    danger: !value,
    description: value
      ? '同时打开你的「为我启用」，其他用户的个人开关保持不变。'
      : '将中止所有用户在此服务的任务，保留每个人的开关、历史记录和凭据。已发出的请求仍可能计费。',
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
  <AccountActions :actions="actions" compact>
    <ProgramPanel
      v-if="canManage && global"
      ref="program"
      :key="id"
      :harness-id="id"
      class="rounded-xl border border-[var(--border-default)] px-4 py-3"
      @changed="actions.reload()"
      @ready="canEnable = $event"
    >
      <template #switch>
        <div v-if="global" class="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
          全局启用
          <Switch
            :aria-label="'全局启用 ' + label"
            :model-value="global.enabled"
            :disabled="actions.busy || (!global.enabled && !canEnable)"
            @update:model-value="scopeChange"
          />
        </div>
      </template>
    </ProgramPanel>
    <template v-if="page">
      <HarnessSection name="connection">
        <template #actions>
          <div class="flex items-center gap-2 pr-1 text-xs text-[var(--text-secondary)]">
            <Button
              size="icon"
              variant="ghost"
              aria-label="刷新设置"
              title="刷新设置"
              :disabled="actions.busy"
              @click="refresh"
            >
              <RefreshCw :size="15" :class="actions.busy && 'motion-safe:animate-spin'" />
            </Button>
            为我启用
            <Switch
              :aria-label="'为本人启用 ' + label"
              :model-value="page.enabled"
              :disabled="id === 'fake' || actions.busy || (!enabled && !page.enabled)"
              @update:model-value="personalChange"
            />
          </div>
        </template>
        <p v-if="status" role="status" class="meta">{{ status }}</p>
        <PersonalConnections
          v-if="!providerGroup && id !== 'fake'"
          :actions="actions"
          :page="page"
          :client="client"
          :endpoints="endpoints"
          :permitted="!!permitted"
          :may-check="mayCheck"
          :needs-check="needsCheck"
        />
      </HarnessSection>
      <HarnessSection
        v-if="providerGroup && (permitted || page.connections.length)"
        name="providers"
      >
        <PersonalConnections
          :actions="actions"
          :page="page"
          :client="client"
          :endpoints="endpoints"
          :permitted="!!permitted"
          :may-check="mayCheck"
          :needs-check="needsCheck"
        />
      </HarnessSection>
      <HarnessSection name="models">
        <div
          v-if="!capability?.available || !permitted"
          class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--bg-subtle)] px-4 py-3 text-sm text-[var(--text-secondary)]"
        >
          <span>{{
            page.connections.length
              ? '当前没有可用模型，已有设置仍保留。'
              : '连接成功后，模型会显示在这里。'
          }}</span>
          <Button
            v-if="canNavigate && id !== 'fake' && enabled"
            size="sm"
            variant="ghost"
            @click="connect"
          >
            <ArrowUp :size="14" />{{ providerGroup && permitted ? '前往提供商' : '前往我的连接' }}
          </Button>
        </div>
        <PersonalModels
          v-else
          :client="client"
          :actions="actions"
          :page="page"
          @connect="connect"
        />
      </HarnessSection>
    </template>
  </AccountActions>
</template>

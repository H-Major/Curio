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
import NativeModePanel from './NativeModePanel.vue';
import ProgramPanel from './ProgramPanel.vue';

const props = defineProps<{ harnessId: string }>();
const emit = defineEmits<{ security: [] }>();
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
    !!page.value?.connections.some((c) => c.enabled && canExecute(c)),
);
// A migrated connection or a new program fingerprint can leave the catalog empty.
const needsCheck = computed(
  () =>
    mayCheck.value && !capability.value?.available && capability.value?.reason === 'LOGIN_REQUIRED',
);
// A WS invalidation can change the sample reader, credentials or endpoints
// without changing model IDs. Don't fetch capabilities again on this path.
watch(capability, (next, before) => {
  if (next?.global_enabled !== before?.global_enabled || program.value?.checking) void program.value?.reload();
  if (actions.ready) void actions.reload(() => loadPage(false));
});
const status = computed(() => {
  if (!enabled.value) {
    if (canManage.value)
      return canEnable.value ? '请先打开上方的「全局启用」。' : '在上方装好程序并打开「全局启用」后，就能添加连接了。';
    return '管理员已全局停用此 Harness。你之前的对话和连接配置都还保留着。';
  }
  if (!page.value?.enabled) return '打开「为我启用」，就可以用自己的账号或 API Key 对话了。';
  if (capability.value?.available && permitted.value) return '';
  if (needsCheck.value) return '请点一下「检查连接」来刷新可用模型。';
  if (capability.value?.reason === 'LOGIN_REQUIRED' && permitted.value) {
    const { connections } = page.value;
    if (!connections.length) return '';
    if (connections.every((c) => c.needs_reauth)) return '你的连接已失效，请重新授权。';
    if (
      features.connections === 'multiple' &&
      connections.some((c) => !c.enabled && canExecute(c))
    )
      return '请启用一条连接后再使用。';
    return '请检查下方的连接状态。';
  }
  if (capability.value?.reason === 'VAULT_UNAVAILABLE')
    return '暂时无法读取你保存的账号与密钥，请联系管理员检查服务端密钥配置。';
  return canManage.value ? '请在上方检查程序状态。' : '程序或连接暂不可用，请联系管理员。';
});
function scopeChange(value: boolean) {
  const current = policy.value;
  if (!current || !canManage.value || !global.value || (value && !canEnable.value)) return;
  void actions.ask({
    title: value ? '全局启用' : '全局停用',
    target: label,
    danger: !value,
    description: value
      ? '对所有用户开放此 Harness，同时为你开启「为我启用」，其他人的开关保持不变。'
      : '会停止所有人使用此 Harness 正在生成的回答，各自的开关、历史对话和连接都会保留。',
    submit: () => auth.client.admin.setHarness(id, current.revision, value),
  });
}
function personalChange(value: boolean) {
  const current = page.value;
  if (!current || (value && !enabled.value)) return;
  void actions.ask({
    title: value ? '为我启用' : '为我停用',
    target: label,
    danger: !value,
    recent: false,
    description: value
      ? '开启后，只使用你自己的账号连接和模型设置。'
      : '会停止你使用此 Harness 正在生成的回答，历史对话和连接都会保留。',
    submit: () => auth.client.setPersonalEnabled(id, current.revision, value),
  });
}
</script>

<template>
  <AccountActions :actions="actions" compact>
    <NativeModePanel v-if="canManage" :harness-id="id" :permitted="!!permitted" />
    <ProgramPanel
      v-if="canManage && global"
      ref="program"
      :key="id"
      :harness-id="id"
      class="rounded-xl border border-[var(--border-default)] px-4 py-3"
      @changed="actions.reload()"
      @security="emit('security')"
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
              <RefreshCw :size="15" />
            </Button>
            为我启用
            <Switch
              :aria-label="'为我启用 ' + label"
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
              ? '当前没有可用模型，你之前的模型设置已保留。'
              : '添加并启用连接后，可用模型就会显示在这里。'
          }}</span>
          <Button
            v-if="canNavigate && id !== 'fake' && enabled"
            size="sm"
            variant="ghost"
            @click="connect"
          >
            <ArrowUp :size="14" />{{ providerGroup && permitted ? '前往服务商' : '前往我的连接' }}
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

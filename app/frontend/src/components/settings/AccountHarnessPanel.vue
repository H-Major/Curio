<script setup lang="ts">
import { computed, inject, shallowRef, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { harnessLabel } from '@/lib/harnessLabel';
import type { Endpoint } from '@/types/auth';
import { harnessSectionKey } from '@/composables/useConnectionSettings';
import HarnessSection from './HarnessSection.vue';
import PersonalConnections from './connections/PersonalConnections.vue';
import PersonalModels from './connections/PersonalModels.vue';
import { canExecute } from './connections/choices';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { usePersonalConnectionSnapshot } from './connectionSnapshots';
import { ArrowUp, RefreshCw } from 'lucide-vue-next';
import ProgramPanel from './ProgramPanel.vue';

const props = defineProps<{ harnessId: string; titleActions?: HTMLElement }>();
const auth = useAuthStore();
const settings = useSettingsStore();
const id = props.harnessId; // The parent keys this panel by id.
const label = harnessLabel(id);
const capability = computed(() => settings.registered.get(id));
const features = capability.value!.features;
const client = auth.client.connections(id, features);
const section = inject(harnessSectionKey, null);
const canNavigate = section !== null;
function connect() {
  if (section) section.value = 'connection';
}
const noEndpoints: Endpoint[] = [];
const canManage = computed(
  () =>
    id !== 'fake' &&
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.permissions.includes('harness.manage'),
);
const program = shallowRef<InstanceType<typeof ProgramPanel>>();
const connections = usePersonalConnectionSnapshot(id);
const page = computed(() => connections.snapshot.value?.page);
const endpoints = computed(() => connections.snapshot.value?.endpoints ?? noEndpoints);
function loadPage(current: () => boolean, refreshCapabilities = true) {
  return connections.read(current, async () => {
    const personal = await auth.client.personalPage(id);
    if (!current()) return;
    if (personal.harness_id !== id || personal.login) throw new Error();
    // Only pre-existing shared endpoints need a separate address lookup.
    const legacy = personal.connections.some((c) => c.endpoint_id && !c.base_url && !c.intranet_url);
    const addresses = features.custom_endpoint && legacy
      ? (await auth.client.endpointChoices()).items.filter((e) => e.harness_id === id)
      : noEndpoints;
    if (!current()) return;
    connections.replace({ page: personal, endpoints: addresses });
    if (refreshCapabilities) void settings.refreshCapabilities().catch(() => {});
  });
}
const actions = useAccountActions(loadPage, !!page.value, { backgroundReads: true });
function refresh() {
  void program.value?.reload();
  void actions.reload();
}
const permitted = computed(() => !!page.value?.enabled && page.value.reason === null);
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
  if (next?.personal_enabled !== before?.personal_enabled || program.value?.checking)
    void program.value?.sync();
  if (actions.ready) void actions.sync((current) => loadPage(current, false));
});
const status = computed(() => {
  if (program.value?.needsProgram)
    return program.value.checking
      ? '正在检查本机程序。检查通过后会自动启用。'
      : '还没有选定程序。点右上角「启用」选择已有程序，或在下方「安装与版本」里一键安装。';
  if (!page.value?.enabled) return '可用程序会自动启用。已停用的程序可在此重新启用。';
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
    return '暂时无法读取已保存的账号和密钥，请检查运行 Curio 的电脑上的密钥设置。';
  return canManage.value ? '请在上方检查程序状态。' : '程序或连接暂不可用，请检查程序安装和连接状态。';
});
function personalChange(value: boolean) {
  const current = page.value;
  if (!current || current.enabled === value) return;
  if (value && program.value?.showProgramChoice?.()) return;
  const submit = () => auth.client.setPersonalEnabled(id, current.revision, value);
  if (value) return void actions.run(submit);
  void actions.ask({
    title: '停用 Harness',
    target: label,
    danger: true,
    description: '会停止工作台和体验区正在使用此 Harness 生成的回答，保留历史对话和连接。',
    submit,
  });
}
</script>

<template>
  <AccountActions :actions="actions" compact>
    <Teleport v-if="page" :to="titleActions ?? 'body'" :disabled="!titleActions">
      <div class="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
        启用
        <Switch
          :aria-label="'启用 ' + label"
          :model-value="page.enabled"
          :disabled="id === 'fake' || actions.busy"
          class="before:absolute before:-inset-x-1 before:-inset-y-3 before:content-['']"
          @update:model-value="personalChange"
        />
      </div>
    </Teleport>
    <ProgramPanel
      v-if="canManage"
      ref="program"
      :key="id"
      :harness-id="id"
      class="rounded-xl border border-[var(--border-default)] px-4 py-3"
      @changed="actions.sync()"
    />
    <template v-if="page">
      <HarnessSection name="connection">
        <template #actions>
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
        </template>
        <p v-if="status" role="status" class="meta">{{ status }}</p>
        <PersonalConnections
          v-if="id !== 'fake'"
          :can-manage-native="canManage"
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
          <span>当前没有可用模型，请查看连接状态或添加连接。</span>
          <Button
            v-if="canNavigate && id !== 'fake' && page.enabled"
            size="sm"
            variant="ghost"
            @click="connect"
          >
            <ArrowUp :size="14" />前往连接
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

<script setup lang="ts">
import { computed, inject, shallowRef, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { harnessLabel } from '@/lib/harnessLabel';
import type { Endpoint } from '@/types/auth';
import { harnessSectionKey } from '@/composables/useConnectionSettings';
import NativeModePanel from './NativeModePanel.vue';
import HarnessSection from './HarnessSection.vue';
import PersonalConnections from './connections/PersonalConnections.vue';
import ModelCatalog from './connections/ModelCatalog.vue';
import PersonalModels from './connections/PersonalModels.vue';
import { canExecute } from './connections/choices';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { usePersonalConnectionSnapshot } from './connectionSnapshots';
import { ArrowUp, RefreshCw } from 'lucide-vue-next';
import ProgramPanel from './ProgramPanel.vue';

const props = defineProps<{ keysOnly?: boolean; harnessId: string; titleActions?: HTMLElement }>();
const emit = defineEmits<{ changed: []; keys: [] }>();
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
const preview = computed(() =>
  canManage.value ? settings.accountCapabilities?.settings_previews?.[id] : undefined,
);
const previewModels = computed(() =>
  !capability.value?.available && capability.value?.personal_enabled
    ? preview.value?.models.map((model) => ({ ...model, available: true }))
    : undefined,
);
const program = shallowRef<InstanceType<typeof ProgramPanel>>();
const connections = usePersonalConnectionSnapshot(id);
const page = computed(() => connections.snapshot.value?.page);
const endpoints = computed(() => connections.snapshot.value?.endpoints ?? noEndpoints);
async function loadPage(current: () => boolean, refreshModels = true, opening = false) {
  const loaded = await connections.read(current, async () => {
    const signal = auth.client.signal;
    const personal = await auth.client.personalPage(id);
    if (personal.harness_id !== id || personal.login) throw new Error();
    // Only pre-existing shared endpoints need a separate address lookup.
    const legacy = personal.connections.some((c) => c.endpoint_id && !c.base_url && !c.intranet_url);
    if (legacy && auth.client.signal !== signal) throw new DOMException('', 'AbortError');
    const addresses = features.custom_endpoint && legacy
      ? (await auth.client.endpointChoices()).items.filter((e) => e.harness_id === id)
      : noEndpoints;
    return { page: personal, endpoints: addresses };
  }, { opening });
  if (loaded && current() && refreshModels && !opening) {
    emit('changed');
    await settings.refreshCapabilities();
  }
}
const actions = useAccountActions(loadPage, !!page.value, {
  backgroundReads: true,
  onOpen: (current) => loadPage(current, false, true),
  invalidate: connections.invalidate,
});
function refresh() {
  void program.value?.reload();
  void actions.reload();
}
const permitted = computed(() => !!page.value?.enabled && page.value.reason === null);
const rows = computed(() => page.value?.connections.filter(c => (c.method === 'api_key') === !!props.keysOnly) ?? []);
const mayCheck = computed(
  () =>
    !!permitted.value &&
    rows.value.some((c) => c.enabled && canExecute(c)),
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
  if (props.keysOnly && !permitted.value) return '请在 Harness 设置中安装或启用程序。';
  if (!page.value?.enabled) return '可用程序会自动启用。已停用的程序可在此重新启用。';
  if (capability.value?.available && permitted.value) return '';
  if (needsCheck.value) return '请点一下「检查连接」来刷新可用模型。';
  if (capability.value?.reason === 'LOGIN_REQUIRED' && permitted.value) {
    const connections = rows.value;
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
  <AccountActions :actions="actions" compact progressive>
    <Teleport v-if="page && !keysOnly" :to="titleActions ?? 'body'" :disabled="!titleActions">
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
      v-if="canManage && !keysOnly"
      ref="program"
      :key="id"
      :harness-id="id"
      :preview="preview?.program"
      class="rounded-xl border border-[var(--border-default)] px-4 py-3"
      @changed="actions.sync()"
    />
    <HarnessSection name="connection" :waiting="!page">
      <template #actions>
        <Button
          v-if="page"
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
      <button v-if="!keysOnly && canManage" type="button" class="text-xs text-[var(--text-secondary)] hover:underline" @click="emit('keys')">前往 API Key 管理 ↗</button>
      <p v-if="page && status" role="status" class="meta">{{ status }}</p>
      <div v-if="id !== 'fake'" class="min-w-0 space-y-3 empty:hidden">
        <NativeModePanel
          v-slot="{ nativeCount }"
          :keys-only="keysOnly"
          :harness-id="id"
          :managed="canManage"
          :permitted="page ? permitted : null"
          @changed="emit('changed')"
        >
          <PersonalConnections
            v-if="page"
            :native-count="nativeCount"
            :keys-only="keysOnly"
            :actions="actions"
            :page="page"
            :client="client"
            :endpoints="endpoints"
            :permitted="permitted"
            :may-check="mayCheck"
            :needs-check="needsCheck"
          />
          <template v-else-if="!keysOnly && preview && !actions.message">
            <h4 v-if="preview.connections.length || nativeCount" class="text-sm text-[var(--text-secondary)]">
              共 {{ preview.connections.length + nativeCount }} 条连接
            </h4>
            <article
              v-for="(item, index) in preview.connections"
              :key="index"
              class="rounded-xl border border-[var(--border-default)] px-4 py-3"
            >
              <p class="font-medium [overflow-wrap:anywhere]">{{ item.alias }}</p>
              <p v-if="item.needs_reauth || !item.enabled" class="meta">
                {{ item.needs_reauth ? '需重新授权' : '已停用' }}
              </p>
            </article>
          </template>
        </NativeModePanel>
      </div>
    </HarnessSection>
    <HarnessSection v-if="!keysOnly" name="models" :waiting="!page">
      <ModelCatalog
        v-if="previewModels?.length && !actions.message && (!page || page.enabled)"
        :harness-id="id"
        :models="previewModels"
        :paused="false"
        :reader="false"
        busy
        inert
      />
      <div
        v-else-if="page && (!capability?.available || !permitted)"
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
        v-else-if="page || (!actions.message && capability?.available && capability.personal_enabled)"
        :client="client"
        :actions="actions"
        :page="page"
        @connect="connect"
      />
    </HarnessSection>
  </AccountActions>
</template>

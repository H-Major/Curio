<script setup lang="ts">
import { computed, watch } from 'vue';
import { RefreshCw } from 'lucide-vue-next';
import type { NativeListing } from '@/types/auth';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import InfoTooltip from '@/components/ui/InfoTooltip.vue';
import Switch from '@/components/ui/Switch.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { useNativeConnectionSnapshot } from './connectionSnapshots';
import { loginChoice } from './connections/choices';

const props = defineProps<{ keysOnly?: boolean; harnessId: string; managed: boolean; permitted: boolean | null }>();
const emit = defineEmits<{ changed: [] }>();
const nativeHint = props.keysOnly ? undefined : loginChoice(props.harnessId)?.nativeHint;
const api = useAuthStore().client.admin;
const settings = useSettingsStore();
const connections = useNativeConnectionSnapshot(props.harnessId, () => props.managed);
const mode = computed(() => connections.snapshot.value?.mode);
const listing = computed(() => connections.snapshot.value?.listing);
const actions = useAccountActions(
  load,
  props.managed && !!mode.value && (!mode.value.enabled || !!listing.value),
  {
    backgroundReads: true,
    onOpen: (current) => load(current, false, true),
    invalidate: connections.invalidate,
  },
);

async function load(current: () => boolean, force = false, opening = false) {
  if (!props.managed) return;
  const loaded = await connections.read(current, () => api.nativeSnapshot(props.harnessId), {
    opening,
    received: () => { actions.ready = true; },
    refresh: ({ mode }) => force && mode.enabled
      ? api.nativeRefresh(props.harnessId, force).then((listing) => ({ mode, listing }))
      : undefined,
  });
  if (!opening && loaded && current() && (mode.value?.enabled || settings.accountCapabilities?.native_enabled))
    void settings.refreshCapabilities().catch(() => {});
  if (!opening && loaded && current()) emit('changed');
}
watch(
  () => [props.managed, props.permitted] as const,
  ([managed, permitted], [wasManaged, wasPermitted]) => {
    if (!managed) {
      connections.clear();
    } else if (!wasManaged || (wasPermitted === false && permitted && mode.value?.enabled)) {
      void actions.sync();
    }
  },
);

const entries = computed(() => {
  if (mode.value) return mode.value.enabled ? listing.value?.items.filter(row => !!row.api_key === !!props.keysOnly) ?? [] : [];
  const preview = settings.accountCapabilities?.settings_previews?.[props.harnessId];
  if (props.keysOnly || actions.message || !settings.accountCapabilities?.native_enabled || !preview) return [];
  return preview.native.map((item, index) => ({ ...item, id: 'preview-' + index, origin: undefined }));
});

function status(entry: NativeListing['items'][number]) {
  switch (entry.state) {
    case 'off':
      return '已停用';
    case 'ready':
      return entry.models + ' 个模型';
    case 'stale':
      return '原连接失效，请重新选择';
    case 'disabled':
      return '等待程序就绪并启用 Harness';
    case 'approval_required':
      return '需要你允许读取本机登录信息';
    case 'login_required':
      return '请在这台电脑的原程序里重新登录，再点「重新扫描本机账号」';
    case 'network_exhausted':
    case 'network_error':
      return props.harnessId === 'antigravity'
        ? '暂时无法确认连接，网络恢复后可重新扫描本机账号'
        : '暂时连不上服务，请检查网络后再点「重新扫描本机账号」';
    case 'no_models':
      return '当前账号没有返回可用模型，请检查账号权限后再点「重新扫描本机账号」';
    default:
      return '请检查原程序的登录、服务地址和模型，再点「重新扫描本机账号」';
  }
}

function setSource(origin: string, enabled: boolean) {
  const revision = mode.value?.revision;
  if (!revision) return;
  void actions.run(() =>
    api.nativeRefresh(props.harnessId, false, undefined, revision, { origin, enabled }),
  );
}

function refresh() {
  const current = mode.value;
  if (!current) return;
  if (current.enabled) return actions.reload((isCurrent) => load(isCurrent, true));
  // An older opt-out or a restored installation requires explicit consent.
  void actions.ask({
    title: '开启同步本机账号',
    target: '所有已启用的 Harness',
    description: '允许 Curio 自动同步这台电脑上原程序的登录和模型配置（启动时和后台定期刷新）。已单独停用的账号仍保持停用。',
    danger: false,
    submit: async () => {
      connections.replace({ mode: await api.setNativeMode(true, current.revision), listing: null });
      await settings.refreshCapabilities();
      void settings.syncNative(undefined, props.harnessId);
      await api.nativeRefresh(props.harnessId);
    },
  });
}

function approve() {
  const target = listing.value;
  const proof = target?.approval;
  const revision = mode.value?.revision;
  if (!target || !proof || !revision) return;
  void actions.ask({
    title: '允许读取本机登录信息',
    target: target.components.join('、'),
    description: '仅用于让当前 Harness 读取你在这台电脑上已登录的账号信息。如有变更会重新向你确认。',
    submit: () => api.nativeRefresh(props.harnessId, true, proof, revision),
  });
}
</script>

<template>
  <slot
    :native-count="managed ? entries.length : 0"
  />
  <AccountActions v-if="managed" :actions="actions" compact progressive>
    <article
      v-for="entry in entries"
      :key="entry.id"
      class="space-y-2 rounded-xl border border-[var(--border-default)] px-4 py-3"
    >
      <div class="flex flex-wrap items-center gap-3">
        <div class="min-w-0 flex-1 basis-52 [overflow-wrap:anywhere]">
          <p class="flex flex-wrap items-baseline gap-x-2 font-medium">
            {{ entry.alias }}
            <span class="text-xs font-normal text-[var(--text-secondary)]">自动同步本机</span>
          </p>
          <p class="meta">{{ status(entry) }}</p>
        </div>
        <Switch
          v-if="entry.origin"
          :aria-label="'使用 ' + entry.alias"
          :disabled="actions.busy"
          :model-value="entry.state !== 'off'"
          @update:model-value="setSource(entry.origin!, $event)"
        />
      </div>
    </article>
    <section v-if="mode" class="space-y-2 text-sm">
      <div class="flex flex-wrap items-center gap-2">
        <div class="mr-auto flex items-center gap-1">
          <h4 class="font-medium">自动同步本机</h4>
          <InfoTooltip
            label="自动同步本机说明"
            text="随运行 Curio 的电脑上原程序的登录和模型配置更新。"
          />
        </div>
        <Button size="sm" variant="ghost" :disabled="actions.busy" @click="refresh">
          <RefreshCw :size="14" />重新扫描本机账号
        </Button>
      </div>
      <template v-if="mode.enabled && listing">
        <p v-if="listing.program_changed" class="meta" role="status">
          原程序已变动或找不到，已暂停同步。请在上方「安装与版本 → 选择已有程序」中重新扫描确认。
        </p>
        <p v-if="nativeHint && !listing.items.length" class="meta">{{ nativeHint }}</p>
        <p v-if="listing.unsupported" class="meta">
          {{ listing.unsupported }} 项本机账号配置暂时无法读取，请检查原程序的登录状态后点「重新扫描本机账号」。
        </p>
        <p v-else-if="!keysOnly && !listing.items.length && !nativeHint" class="meta">
          这台电脑上还没有找到已登录的账号。如果 Curio 运行在 WSL 或容器中，请在对应环境登录原程序后再扫描。
        </p>
        <Button
          v-if="listing.approval"
          size="sm"
          variant="outline"
          :disabled="actions.busy"
          @click="approve"
          >允许读取本机登录</Button
        >
      </template>
    </section>
  </AccountActions>
</template>

<script setup lang="ts">
import { shallowRef, watch } from 'vue';
import { Monitor } from 'lucide-vue-next';
import type { NativeListing, NativeMode } from '@/types/auth';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { loginChoice } from './connections/choices';

const props = defineProps<{ harnessId: string; managed: boolean; permitted: boolean }>();
const nativeHint = loginChoice(props.harnessId)?.nativeHint;
const api = useAuthStore().client.admin;
const settings = useSettingsStore();
const mode = shallowRef<NativeMode>();
const listing = shallowRef<NativeListing>();
const actions = useAccountActions(load);

async function load(force = false) {
  if (!props.managed) return;
  mode.value = await api.nativeMode();
  listing.value = mode.value.enabled ? await api.nativeRefresh(props.harnessId, force) : undefined;
  if (mode.value.enabled || settings.accountCapabilities?.native_enabled)
    await settings.refreshCapabilities();
}
watch(
  () => [props.managed, props.permitted] as const,
  ([managed, permitted], [wasManaged]) => {
    if (!managed) {
      mode.value = undefined;
      listing.value = undefined;
    } else if (!wasManaged || (permitted && mode.value?.enabled)) {
      void actions.reload();
    }
  },
);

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
      return '等待授权凭据组件';
    case 'login_required':
      return '请在服务电脑上重新登录，然后刷新来源';
    case 'network_error':
      return '暂时无法连接服务，请检查网络后刷新来源';
    case 'no_models':
      return '当前账号没有返回可用模型，请检查账号权限后刷新来源';
    default:
      return '请检查原程序的登录、服务地址和模型后刷新';
  }
}

function setSource(origin: string, enabled: boolean) {
  const revision = mode.value?.revision;
  if (!revision) return;
  void actions.run(() =>
    api.nativeRefresh(props.harnessId, false, undefined, revision, { origin, enabled }),
  );
}

function toggle(enabled: boolean) {
  const revision = mode.value?.revision;
  if (!revision) return;
  void actions.run(async () => {
    mode.value = await api.setNativeMode(enabled, revision);
    await settings.refreshCapabilities();
    if (enabled) void settings.syncNative(undefined, props.harnessId);
  });
}

function approve() {
  const target = listing.value;
  const proof = target?.approval;
  const revision = mode.value?.revision;
  if (!target || !proof || !revision) return;
  void actions.ask({
    title: '允许调用凭据组件',
    target: target.components.join('、'),
    description: '仅供当前 Harness 在本机读取授权。新增或更换组件时会重新确认。',
    submit: () => api.nativeRefresh(props.harnessId, true, proof, revision),
  });
}
</script>

<template>
  <slot :native-count="managed && actions.ready && mode?.enabled ? (listing?.items.length ?? 0) : 0" />
  <AccountActions v-if="managed" :actions="actions" compact>
    <article
      v-for="entry in mode?.enabled ? listing?.items : []"
      :key="entry.id"
      class="space-y-2 rounded-xl border border-[var(--border-default)] px-4 py-3"
    >
      <div class="flex flex-wrap items-center gap-3">
        <div class="min-w-0 flex-1 basis-52 [overflow-wrap:anywhere]">
          <p class="flex flex-wrap items-baseline gap-x-2 font-medium">
            {{ entry.alias }}
            <span class="text-xs font-normal text-[var(--text-secondary)]">本机复用</span>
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
    <section
      v-if="mode"
      class="space-y-2 rounded-xl border border-[var(--border-default)] px-4 py-3 text-sm"
    >
      <div class="flex items-center gap-2">
        <Monitor :size="16" />
        <h4 class="mr-auto font-medium">本机原生复用</h4>
        <Button
          v-if="mode.enabled"
          size="xs"
          variant="ghost"
          :disabled="actions.busy"
          @click="actions.reload(() => load(true))"
          >刷新来源</Button
        >
        <Switch
          aria-label="本机原生复用"
          :model-value="mode.enabled"
          :disabled="actions.busy"
          @update:model-value="toggle"
        />
      </div>
      <p class="meta">
        {{
          mode.enabled
            ? '自动使用服务电脑上已登录的账号和可用模型。'
            : '一次开启，自动查找服务电脑上所有 Harness 的连接和模型。'
        }}
      </p>
      <template v-if="mode.enabled && listing">
        <p v-if="listing.program_changed" class="meta" role="status">
          原程序已更改或找不到，已暂停使用。请在「使用已有程序」重新检测并确认。
        </p>
        <p v-if="nativeHint && !listing.items.length" class="meta">{{ nativeHint }}</p>
        <p v-if="listing.unsupported" class="meta">
          {{ listing.unsupported }} 项本机配置无法读取。请检查原程序的登录和配置后刷新来源。
        </p>
        <p v-else-if="!listing.items.length && !nativeHint" class="meta">
          当前服务账号下未找到配置。若服务在 WSL 或容器中运行，请检查该环境下的登录和配置。
        </p>
        <Button
          v-if="listing.approval"
          size="sm"
          variant="outline"
          :disabled="actions.busy"
          @click="approve"
          >授权凭据组件</Button
        >
      </template>
    </section>
  </AccountActions>
</template>

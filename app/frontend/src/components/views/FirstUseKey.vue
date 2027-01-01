<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue';
import { ArrowLeft, ArrowRight, Check, LoaderCircle } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import AccountActions from '@/components/settings/AccountActions.vue';
import { useAccountActions } from '@/components/settings/accountActions';
import ApiKeyInput from '@/components/settings/ApiKeyInput.vue';
import KeyProviderPicker from '@/components/settings/KeyProviderPicker.vue';
import Button from '@/components/ui/Button.vue';
import { supported } from '@/composables/usePrograms';
import { authFailure, authMessage } from '@/lib/authForms';
import { harnessLabel } from '@/lib/harnessLabel';
import { useAuthStore } from '@/stores/auth';
import type { AccountHarnessV2 } from '@/types/api';
import type { KeyChange, KeyPage } from '@/types/apiKeys';
import FirstUseRecommendation from './FirstUseRecommendation.vue';
import FirstUseInstall from './FirstUseInstall.vue';

const props = defineProps<{
  report: Map<string, AccountHarnessV2>;
  canInstall: boolean;
  recommendOpenCode: boolean;
  hasModels: boolean;
}>();
const emit = defineEmits<{ refresh: []; close: [] }>();
const auth = useAuthStore();
const page = shallowRef<KeyPage>();
const uncertain = ref(new Map<string, { revision: number; group?: string }>());
const saved = ref(new Set<string>());
const failed = ref<Record<string, string>>({});
const actions = useAccountActions(async (current) => {
  const fresh = await auth.client.apiKeys();
  if (!current()) return;
  page.value = fresh;
  for (const [h, before] of uncertain.value) {
    const target = fresh.harnesses[h];
    if (!target) continue;
    if (before.group && target.entries.some((row) => row.enabled && row.group === before.group)) {
      saved.value.add(h);
      delete failed.value[h];
    } else if (target.revision === before.revision) {
      failed.value[h] = '未发现新连接，可以重试。';
    } else {
      // A manually entered key has no client-readable identifier. Never infer
      // equality from a masked suffix or overwrite an intervening change.
      failed.value[h] = '连接已变化，请先查看可用模型或选择已保存的密钥。';
      continue;
    }
    uncertain.value.delete(h);
  }
});
const provider = ref('');
const key = ref('');
const sourceId = ref('');
const choice = computed(() => page.value?.providers.find((p) => p.id === provider.value));
const host = computed(() => choice.value && new URL(choice.value.url).hostname);
const targets = computed(() => choice.value?.targets ?? []);
const state = (h: string) => page.value?.harnesses[h];
const ready = (h: string) => state(h)?.reason === null;
const missing = (h: string) => !ready(h) && props.report.get(h)?.program_detected === false;
const installing = ref(new Set<string>());
const excluded = ref(new Set<string>());
const selected = computed(() => targets.value.filter((h) => ready(h) && !excluded.value.has(h)));
const fixed = computed(() => actions.busy || auth.masked);
const locked = computed(() => fixed.value || installing.value.size > 0);

function choose(id: string) {
  if (locked.value || id === provider.value) return;
  provider.value = id;
  sourceId.value = key.value = '';
  excluded.value.clear();
}
function toggle(h: string) {
  if (excluded.value.has(h)) excluded.value.delete(h);
  else excluded.value.add(h);
}
function track(h: string, active: boolean) {
  if (active) installing.value.add(h);
  else installing.value.delete(h);
}

// Program installation and the owner's connection inventory settle independently.
const programs = computed(() =>
  Array.from(props.report.values(), (h) =>
    [h.harness_id, h.program_detected, h.personal_enabled, h.discovery_pending].join('/'),
  ).join('|'),
);
let synced = programs.value;
let syncing = false;
watch([programs, () => actions.busy], async () => {
  if (syncing) return;
  syncing = true;
  try {
    while (!actions.busy && synced !== programs.value) {
      synced = programs.value;
      await actions.sync();
    }
  } finally {
    syncing = false;
  }
});

const sources = computed(() =>
  targets.value.flatMap((h) =>
    ready(h)
      ? (state(h)?.entries ?? [])
          .filter((row) => row.provider === provider.value && row.enabled && row.shareable)
          .map((row) => ({ h, row, id: JSON.stringify([h, row.id, row.group]) }))
      : [],
  ),
);
const source = computed(() => sources.value.find((item) => item.id === sourceId.value));
const validKey = computed(() =>
  sourceId.value ? !!source.value : /^[!-~]{1,8192}$/.test(key.value),
);
const writing = ref(false);
const refreshing = ref(false);
watch(
  () => props.report,
  () => {
    refreshing.value = false;
  },
);
const loadingModels = computed(
  () =>
    refreshing.value ||
    [...saved.value].some((h) => {
      const row = props.report.get(h);
      return (
        row?.discovery_pending ||
        row?.catalog_state === 'loading' ||
        row?.catalog_state === 'refreshing'
      );
    }),
);
function refreshModels() {
  refreshing.value = true;
  emit('refresh');
}
const canSave = computed(() => actions.ready && !fixed.value && !!choice.value && validKey.value);
const remaining = computed(() =>
  selected.value.filter((h) => !saved.value.has(h) && !uncertain.value.has(h)),
);
const complete = computed(
  () => !writing.value && saved.value.size > 0 && !Object.keys(failed.value).length,
);
watch([provider, key, sourceId], () => {
  uncertain.value.clear();
  saved.value.clear();
  failed.value = {};
});
watch([complete, () => props.hasModels], ([done, models]) => {
  if (done && models) emit('close');
});

async function submit(ids: string[]) {
  if (!canSave.value || !ids.length || writing.value) return;
  const origin = source.value;
  const body: KeyChange = { provider: provider.value };
  if (origin) {
    const { id, revision, group, origin: native } = origin.row;
    body.source = { harness: origin.h, id, revision, group, native: !!native };
  } else body.key = key.value;
  // Snapshot only this click. A later install must not receive the key automatically.
  writing.value = true;
  try {
    await actions.run(async () => {
      await Promise.all(
        ids.map(async (h) => {
          const target = state(h);
          if (!target || !remaining.value.includes(h)) return;
          try {
            if (
              !origin ||
              !target.entries.some((row) => row.group === origin.row.group && row.enabled)
            )
              await auth.client.changeApiKey(h, target.revision, body);
            saved.value.add(h);
            delete failed.value[h];
          } catch (cause) {
            if (authFailure(cause).uncertain) {
              uncertain.value.set(h, { revision: target.revision, group: origin?.row.group });
              failed.value[h] = '暂时无法确认结果，正在核对连接。';
            } else failed.value[h] = authMessage(cause, '配置失败，请检查密钥后重试。');
          }
        }),
      );
    });
    // run() re-reads the inventory before enabling any explicit retry.
    refreshModels();
  } finally {
    writing.value = false;
  }
}
</script>

<template>
  <div class="mb-5 flex items-center gap-2">
    <Button
      variant="ghost"
      size="iconSm"
      aria-label="返回欢迎页"
      :disabled="writing"
      @click="emit('close')"
    >
      <ArrowLeft :size="18" />
    </Button>
    <h2 class="font-medium">使用 API Key</h2>
  </div>
  <AccountActions :actions="actions" compact progressive>
    <p v-if="!page && actions.busy" role="status" class="meta">正在加载供应商…</p>
    <form v-if="page" class="space-y-5" @submit.prevent="submit(remaining)">
      <div class="space-y-1.5">
        <div
          class="flex flex-wrap items-baseline justify-between gap-1 text-xs text-[var(--text-secondary)]"
        >
          <span>供应商</span><span v-if="host">{{ host }}</span>
        </div>
        <KeyProviderPicker
          :providers="page.providers"
          :choice="choice"
          :disabled="locked"
          @choose="choose"
        />
      </div>
      <template v-if="choice">
        <div class="space-y-1.5">
          <label
            :for="sourceId ? 'key-source' : 'first-key'"
            class="block text-xs text-[var(--text-secondary)]"
            >API Key</label
          >
          <select
            v-if="sources.length || sourceId"
            id="key-source"
            v-model="sourceId"
            class="curio-input h-10 w-full px-2"
            aria-label="选择密钥来源"
            :disabled="fixed"
            @change="key = ''"
          >
            <option value="">输入新的 API Key</option>
            <option v-if="sourceId && !source" :value="sourceId" disabled>
              原密钥不可用，请重新选择
            </option>
            <option v-for="item in sources" :key="item.id" :value="item.id">
              {{ harnessLabel(item.h) }} · {{ item.row.alias }} · •••• {{ item.row.suffix }}
            </option>
          </select>
          <ApiKeyInput
            v-if="!sourceId"
            id="first-key"
            :key="provider"
            v-model="key"
            :disabled="fixed"
          />
          <p v-if="key && !validKey" role="alert" class="text-xs text-[var(--status-danger)]">
            请检查 Key 是否含空格、非英文符号或超过长度限制。
          </p>
          <p v-else-if="provider.includes('coding-plan')" class="meta">
            请使用对应地区的 Coding Plan 专用 Key。
          </p>
        </div>
        <fieldset class="min-w-0 space-y-2">
          <legend class="text-sm font-medium">支持此 API Key 的 Harness</legend>
          <p v-if="targets.every(missing)" class="meta">
            请至少安装一款支持该 API Key 的 Harness。
          </p>
          <p v-else-if="targets.some(ready) && !selected.length" class="meta">
            请至少选择一款 Harness。
          </p>
          <div class="grid gap-2 sm:grid-cols-2">
            <div
              v-for="h in targets"
              :key="h"
              class="min-w-0 rounded-xl border"
              :class="
                selected.includes(h)
                  ? 'border-[var(--text-primary)] bg-[var(--bg-subtle)]'
                  : 'border-[var(--border-default)]'
              "
            >
              <button
                v-if="ready(h)"
                type="button"
                :aria-pressed="selected.includes(h)"
                :aria-label="harnessLabel(h)"
                :disabled="fixed || saved.has(h)"
                class="flex w-full items-start gap-2.5 rounded-xl px-3 py-3 text-left enabled:cursor-pointer"
                @click="toggle(h)"
              >
                <HarnessIcon :harness="h" :size="20" />
                <span class="min-w-0 flex-1 font-medium"
                  >{{ harnessLabel(h) }}
                  <span class="mt-1 block text-xs font-normal text-[var(--text-secondary)]">{{
                    saved.has(h) ? '已配置' : '已安装'
                  }}</span>
                </span>
                <Check v-if="selected.includes(h)" :size="16" />
              </button>
              <div v-else class="flex items-start gap-2.5 px-3 py-3">
                <HarnessIcon :harness="h" :size="20" />
                <div class="min-w-0 flex-1">
                  <h3 class="font-medium">
                    {{ harnessLabel(h) }}
                    <FirstUseRecommendation v-if="recommendOpenCode && h === 'opencode'" />
                  </h3>
                  <FirstUseInstall
                    v-if="missing(h) && canInstall && supported(h)"
                    :id="h"
                    :name="harnessLabel(h)"
                    @installing="track(h, $event)"
                    @installed="emit('refresh')"
                  />
                  <p v-else class="meta">
                    {{
                      missing(h)
                        ? '未安装'
                        : report.get(h)?.reason === 'PROGRAM_NOT_READY'
                          ? '已检测到程序，接入失败'
                          : '程序尚未就绪'
                    }}
                  </p>
                </div>
              </div>
              <div v-if="failed[h]" class="space-y-1 px-3 pb-3">
                <p role="alert" class="text-xs text-[var(--status-danger)]">{{ failed[h] }}</p>
                <Button
                  size="sm"
                  variant="outline"
                  :aria-label="'重试 ' + harnessLabel(h)"
                  :disabled="!canSave || !remaining.includes(h)"
                  @click="submit([h])"
                  >重试</Button
                >
              </div>
            </div>
          </div>
        </fieldset>
        <p v-if="saved.size && !hasModels && !writing" role="status" class="meta">
          <template v-if="loadingModels">已保存连接，正在读取模型…</template>
          <template v-else
            >已保存连接，暂未获取到可选模型。<Button
              size="sm"
              variant="ghost"
              @click="refreshModels"
              >刷新模型</Button
            ></template
          >
        </p>
        <Button
          v-if="hasModels && (saved.size || uncertain.size)"
          class="h-11 w-full rounded-xl"
          :disabled="writing"
          @click="emit('close')"
          >继续选择模型<ArrowRight :size="16"
        /></Button>
        <Button
          v-else
          type="submit"
          class="h-11 w-full rounded-xl"
          :disabled="!canSave || !remaining.length"
        >
          <LoaderCircle v-if="writing" class="animate-spin" :size="16" />{{
            writing ? '正在配置…' : '配置并继续'
          }}<ArrowRight v-if="!writing" :size="16" />
        </Button>
      </template>
    </form>
  </AccountActions>
</template>

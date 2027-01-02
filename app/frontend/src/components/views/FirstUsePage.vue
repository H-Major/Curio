<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ArrowRight, Check, KeyRound } from 'lucide-vue-next';
import FirstUseKey from './FirstUseKey.vue';
import FirstUseVoice from './FirstUseVoice.vue';
import ProjectImportPanel from '@/components/settings/ProjectImportPanel.vue';
import { useProjectStore } from '@/stores/project';
import { useDevelopment, type ImportCandidate } from '@/lib/development';
import FirstUseRecommendation from './FirstUseRecommendation.vue';
import FirstUseInstall from './FirstUseInstall.vue';
import { supported } from '@/composables/usePrograms';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import Button from '@/components/ui/Button.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import { CHATS } from '@/engine/catalog';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import type { AccountHarnessV2 } from '@/types/api';

const configuringKey = ref(false);
const auth = useAuthStore();
const settings = useSettingsStore();
const admin = computed(
  () => auth.view?.state === 'authenticated' && auth.view.user.role === 'admin',
);
const canInstall = computed(
  () =>
    admin.value &&
    auth.view?.state === 'authenticated' &&
    auth.view.permissions.includes('harness.manage'),
);
const priority = ['codex', 'opencode', 'antigravity', 'dsh'];
function rank(id: string) {
  const index = priority.indexOf(id);
  return index < 0 ? priority.length : index;
}
const ordered = computed(() =>
  [...settings.registered.values()].sort((a, b) => rank(a.harness_id) - rank(b.harness_id)),
);
const pending = ref<string[]>([]);
const available = computed(
  () => new Set(settings.askableFor(false).filter((id) => !pending.value.includes(id))),
);
const choices = computed(() => ordered.value.filter((h) => available.value.has(h.harness_id)));
const resultRows = computed(() =>
  ordered.value
    .filter((h) => available.value.has(h.harness_id) || (admin.value && h.harness_id !== 'fake'))
    .map((h) => ({ h, status: connectionStatus(h) })),
);
const scanRows = computed(() =>
  ordered.value
    .filter((h) => h.harness_id !== 'fake' || ordered.value.length === 1)
    .map((h) => ({ h, status: scanStatus(h.harness_id) })),
);
const report = ref(new Map<string, AccountHarnessV2>());
const hasDetectedHarness = computed(() =>
  resultRows.value.some(({ h }) => h.available || (admin.value && programDetected(h))),
);
const projects = useProjectStore();
const { importCandidates } = useDevelopment();
const detected = ref<ImportCandidate[]>([]);
const importing = ref(false);
const batch = ref<ImportCandidate[]>([]);
const sources = ref<string[]>([]);

// The workspace directory and first-use discovery start concurrently.
watch(
  () => admin.value && !auth.masked && projects.libraryId,
  (library, _, cleanup) => {
    if (!library || importing.value) return;
    const controller = new AbortController();
    cleanup(() => controller.abort());
    void importCandidates(controller.signal)
      .then((items) => {
        if (!controller.signal.aborted && !importing.value) detected.value = items;
      })
      .catch(() => {
        // Optional discovery must not block model selection on a slow or older host.
      });
  },
  { immediate: true },
);

const installed = computed(() =>
  ordered.value
    .filter((h) => report.value.get(h.harness_id)?.program_detected)
    .map((h) => h.harness_id),
);
const eligible = computed(() =>
  detected.value.filter((item) => installed.value.some((id) => item.names[id])),
);

const loading = ref(true);
const recommendOpenCode = computed(
  () =>
    canInstall.value &&
    !loading.value &&
    supported('opencode') &&
    resultRows.value.every(
      ({ h, status }) =>
        status.tone === 'uninstalled' && report.value.get(h.harness_id)?.program_detected === false,
    ),
);
const retry = ref(0);
const refresh = ref(0);
const resuming = new Set<string>();
const error = ref('');
const saving = ref(false);
const harnessId = ref('');
const model = ref<string | null>(null);
const effort = ref<string | null>(null);
const models = computed(() => settings.modelsFor(harnessId.value, 'ask', false));
const selected = computed(() => models.value.find((m) => m.id === model.value));
const valid = computed(
  () =>
    selected.value &&
    available.value.has(harnessId.value) &&
    (effort.value === null || selected.value.efforts.some((level) => level.value === effort.value)),
);
const disabled = computed(() => saving.value || auth.masked || loading.value);

function programDetected(h: AccountHarnessV2) {
  return report.value.get(h.harness_id)?.program_detected ?? h.global_enabled;
}

function unconfirmed(h: AccountHarnessV2) {
  return h.reason === 'CATALOG_UNAVAILABLE' || h.reason === 'CATALOG_LOADING';
}

const detectionMessages: Record<string, string> = {
  PROGRAM_NOT_READY: '已检测到程序，接入失败',
  NATIVE_EMPTY: '未发现本机连接',
  NATIVE_SCAN_INCOMPLETE: '本机配置未能完整读取',
  NATIVE_UNCONFIRMED: '已发现连接，暂时无法验证',
  NATIVE_NETWORK_UNAVAILABLE: '已发现连接，网络异常，暂时无法验证',
  NATIVE_AUTH_REQUIRED: '连接认证失败，请检查登录或密钥',
  NATIVE_NO_MODELS: '已发现连接，暂无可用模型',
  NATIVE_DISABLED: '本机连接已停用',
  NATIVE_APPROVAL_REQUIRED: '请在连接设置中确认授权',
};

type HarnessStatus = { text: string; tone?: 'pending' | 'uninstalled' };
const uninstalledStatus: HarnessStatus = { text: '未安装', tone: 'uninstalled' };

function scanProgress(id: string): HarnessStatus {
  const row = report.value.get(id);
  return {
    text:
      row?.discovery_attempt && row.discovery_limit
        ? `正在复查连接（${row.discovery_attempt}/${row.discovery_limit}）`
        : '检测中',
    tone: 'pending',
  };
}

function scanStatus(id: string): HarnessStatus {
  const result = report.value.get(id);
  if (!result || pending.value.includes(id)) return scanProgress(id);
  if (result.available) return { text: '已完成' };
  const message = detectionMessages[result.reason ?? ''];
  if (message) return { text: message };
  if (unconfirmed(result)) return { text: '暂时无法确认' };
  return admin.value && !programDetected(result) ? uninstalledStatus : { text: '无连接' };
}

function connectionStatus(h: AccountHarnessV2): HarnessStatus {
  if (pending.value.includes(h.harness_id)) return scanProgress(h.harness_id);
  const message = detectionMessages[report.value.get(h.harness_id)?.reason ?? ''];
  if (!h.available && message) return { text: message };
  if (programDetected(h) && h.reason === 'PERSONAL_DISABLED') return { text: '程序尚未就绪' };
  if (!h.available && unconfirmed(h)) return { text: '暂时无法确认连接' };
  if (!h.available) return programDetected(h) ? { text: '无有效连接' } : uninstalledStatus;
  const labels = report.value.get(h.harness_id)?.connection_labels;
  if (labels?.length) return { text: labels.join('、') };
  const names = h.models.map((m) => m.connection_label).filter(Boolean);
  return { text: [...new Set(names)].join('、') || '默认连接' };
}

function chooseHarness(id: string) {
  if (!available.value.has(id) || id === harnessId.value) return;
  harnessId.value = id;
  error.value = '';
  const previous = settings.newSessionCombo(id, CHATS);
  const remembered = models.value.find((m) => m.id === previous.model);
  const listed = models.value.filter((m) => m.catalog_status !== 'unconfirmed');
  const defaultId = settings.harness(id)?.default_model;
  const preferred =
    remembered ??
    listed.find((m) => m.id === defaultId) ??
    (new Set(listed.map((m) => m.connection_id)).size === 1 ? listed[0] : undefined);
  model.value = preferred?.id ?? null;
  effort.value =
    remembered &&
    (previous.effort === null || remembered.efforts.some((e) => e.value === previous.effort))
      ? previous.effort
      : (preferred?.default_effort ?? null);
}

function chooseModel(id: string) {
  if (model.value === id) return;
  model.value = id;
  effort.value = selected.value?.default_effort ?? null;
  error.value = '';
}

// A status read observes existing work without resubmitting probes.
watch(
  [() => auth.masked, retry, refresh],
  ([masked, attempt, revision], previous, cleanup) => {
    // Restoring this session must not restart a completed first-use scan.
    if (masked) return;
    const updated = revision > 0 && revision !== previous[2];
    if (!loading.value && !pending.value.length && attempt === previous[1] && !updated) return;
    if (!choices.value.length && !updated) loading.value = true;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    cleanup(() => {
      live = false;
      clearTimeout(timer);
    });
    async function collect() {
      try {
        const snapshot = await settings.refreshCapabilities(true);
        if (!live) return;
        report.value = new Map(snapshot.harnesses.map((h) => [h.harness_id, h]));
        pending.value = snapshot.harnesses
          .filter(
            (h) =>
              h.discovery_pending ||
              ((!admin.value || (configuringKey.value && !h.available)) &&
                (h.catalog_state === 'loading' || h.catalog_state === 'refreshing')),
          )
          .map((h) => h.harness_id);
        if (pending.value.length && (!snapshot.progressive_discovery || !choices.value.length)) {
          loading.value = true;
          timer = setTimeout(collect, 1500);
          return;
        }
        // Only an unconfirmed owner's welcome page can resume a detected tool.
        // Never change individual connections or replay an uncertain activation.
        const inactive = snapshot.harnesses.filter(
          (h) =>
            canInstall.value &&
            settings.needsFirstUseConfirmation &&
            h.program_detected &&
            !h.discovery_pending &&
            h.reason === 'PERSONAL_DISABLED' &&
            !resuming.has(h.harness_id),
        );
        if (inactive.length) {
          void Promise.allSettled(
            inactive.map(async ({ harness_id: id }) => {
              resuming.add(id);
              const page = await auth.client.personalPage(id);
              if (live && !auth.masked && !page.enabled && settings.needsFirstUseConfirmation)
                await auth.client.setPersonalEnabled(id, page.revision, true);
            }),
          ).then(() => {
            if (live) refresh.value++;
          });
        }
        const first = choices.value[0]?.harness_id;
        if (!importing.value && first && !available.value.has(harnessId.value)) {
          await settings.resolveModels(first, settings.newSessionCombo(first, CHATS).model);
          if (!live) return;
          chooseHarness(first);
        }
        loading.value = false;
        if (pending.value.length) timer = setTimeout(collect, 1500);
      } catch {
        if (!live) return;
        if (updated || (!loading.value && pending.value.length)) {
          timer = setTimeout(collect, 3000);
          return;
        }
        error.value = '暂时无法读取检测结果。';
      }
    }
    error.value = '';
    void collect();
  },
  { immediate: true },
);

watch(choices, (entries) => {
  if (loading.value || saving.value || importing.value || available.value.has(harnessId.value))
    return;
  harnessId.value = '';
  model.value = effort.value = null;
  if (entries.length) chooseHarness(entries[0].harness_id);
});

function advance() {
  if (disabled.value || !valid.value) return;
  if (!eligible.value.length) return void confirm();
  // Freeze the list so later discovery cannot silently add a checked project.
  sources.value = installed.value.filter((id) => eligible.value.some((item) => item.names[id]));
  sources.value.sort((a, b) => Number(b === harnessId.value) - Number(a === harnessId.value));
  batch.value = eligible.value;
  importing.value = true;
}

async function finish() {
  detected.value = batch.value;
  if (valid.value && !auth.masked) await confirm();
  else error.value = '请重新确认模型和思考强度。';
  if (settings.needsFirstUseConfirmation) importing.value = false;
}

async function confirm() {
  if (disabled.value || !valid.value || !model.value) return;
  saving.value = true;
  error.value = '';
  try {
    await settings.confirmChoice(harnessId.value, model.value, effort.value);
  } catch (cause) {
    // A lost write response can still mean the choice was committed.
    await settings.refreshSettings().catch(() => {});
    if (settings.needsFirstUseConfirmation) {
      error.value = cause instanceof Error ? cause.message : '未能保存选择，请重试。';
    }
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <main
    class="welcome flex h-dvh bg-[var(--bg-canvas)] px-4 text-[var(--text-primary)]"
    :class="importing ? 'overflow-hidden' : 'overflow-y-auto py-8'"
  >
    <ProjectImportPanel
      first-use
      v-if="importing && admin"
      v-model="batch"
      :sources="sources"
      :disabled="disabled"
      @finish="finish"
    />
    <div v-else class="m-auto w-full max-w-[40rem]">
      <header class="mb-6 text-center">
        <img src="/favicon.svg" alt="" class="mx-auto mb-4 size-11" />
        <h1 class="text-2xl font-medium tracking-tight">欢迎使用 Curio</h1>
      </header>
      <section
        class="rounded-3xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-5 shadow-sm sm:p-7"
        aria-label="首次选择"
      >
        <FirstUseKey
          v-if="configuringKey && admin"
          :report="report"
          :can-install="canInstall"
          :recommend-open-code="recommendOpenCode"
          :has-models="!!choices.length"
          @refresh="refresh++"
          @close="configuringKey = false"
        />
        <template v-else-if="!loading || !error">
          <h2 v-if="loading" class="text-base font-medium">
            <span role="status">正在检测 Harness 和连接</span>
          </h2>
          <h2 v-else class="text-sm font-medium">
            {{ hasDetectedHarness ? '检测到的 Harness 和连接' : '还没有检测到可用的 Harness' }}
          </h2>
          <ul
            class="mt-3 grid gap-2 sm:grid-cols-2"
            :aria-label="loading ? '各 Harness 检测进度' : undefined"
          >
            <li
              v-for="{ h, status } in loading ? scanRows : resultRows"
              :key="h.harness_id"
              class="relative flex min-h-16 min-w-0 items-start gap-2.5 rounded-xl border px-3 py-2.5 transition-colors"
              :class="[
                h.harness_id === harnessId
                  ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)]'
                  : 'border-[var(--border-default)]',
                !disabled && available.has(h.harness_id) && 'hover:bg-[var(--bg-subtle)]',
                status.tone === 'uninstalled' && 'harness-card-uninstalled',
              ]"
            >
              <HarnessIcon :harness="h.icon_key" :size="21" class="mt-0.5 shrink-0" />
              <div class="min-w-0 flex-1">
                <h3 class="text-sm font-medium">
                  <button
                    v-if="!loading && available.has(h.harness_id)"
                    type="button"
                    :disabled="disabled"
                    :aria-pressed="h.harness_id === harnessId"
                    :aria-label="'选择 ' + h.display_name"
                    class="text-left after:absolute after:inset-0 after:rounded-xl enabled:cursor-pointer"
                    @click="chooseHarness(h.harness_id)"
                  >
                    {{ h.display_name }}
                  </button>
                  <template v-else>{{ h.display_name }}</template>
                  <FirstUseRecommendation v-if="recommendOpenCode && h.harness_id === 'opencode'" />
                </h3>
                <div
                  v-if="loading && status.tone === 'pending'"
                  class="scan-track mt-2.5"
                  aria-hidden="true"
                >
                  <div class="scan-fill" />
                </div>
                <FirstUseInstall
                  v-if="
                    status.tone === 'uninstalled' &&
                    canInstall &&
                    supported(h.harness_id) &&
                    report.get(h.harness_id)?.program_detected === false
                  "
                  :id="h.harness_id"
                  :name="h.display_name"
                  @installed="refresh++"
                />
                <p
                  v-else
                  class="harness-status mt-0.5 text-xs leading-relaxed [overflow-wrap:anywhere]"
                  :class="{ 'harness-status-pending': status.tone === 'pending' }"
                >
                  {{ status.text }}
                </p>
              </div>
              <Check
                v-if="h.harness_id === harnessId"
                :size="17"
                class="mt-0.5 shrink-0 text-[var(--accent-primary)]"
                aria-hidden="true"
              />
            </li>
          </ul>
        </template>
        <template v-if="!configuringKey && !loading">
          <template v-if="choices.length">
            <div
              class="mt-3 grid grid-cols-[minmax(0,1fr)_minmax(0,0.8fr)] gap-3 border-t border-[var(--border-default)] pt-5"
            >
              <ModelEffortPicker
                :key="harnessId"
                :harness-id="harnessId"
                :model="model"
                :effort="effort"
                :disabled="disabled"
                embedded
                form-fields
                menu-side="top"
                @update:model="chooseModel"
                @update:effort="effort = $event"
              />
            </div>
            <p
              v-if="selected?.connection_label"
              class="mt-3 text-xs text-[var(--text-secondary)] [overflow-wrap:anywhere]"
            >
              使用连接 · {{ selected.connection_label }}
            </p>
            <div class="mt-6 flex flex-col gap-3 sm:flex-row sm:items-start">
              <FirstUseVoice v-if="admin && settings.localSpeech" />
              <Button
                class="h-11 w-full rounded-xl sm:flex-1"
                :disabled="disabled || !valid || settings.isSavingSettings"
                @click="advance"
              >
                {{ saving ? '正在保存…' : eligible.length ? '导入项目' : '开始聊天' }}
                <ArrowRight :size="16" />
              </Button>
            </div>
          </template>
          <div
            v-else-if="admin"
            class="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-default)] pt-5"
          >
            <span class="text-sm text-[var(--text-secondary)]">已有 API Key？</span>
            <Button
              variant="outline"
              class="h-10 rounded-xl"
              :disabled="disabled"
              @click="configuringKey = true"
            >
              <KeyRound :size="16" />使用 API Key<ArrowRight :size="15" />
            </Button>
          </div>
          <div v-else class="mt-3 flex items-center justify-between gap-2 text-sm">
            请联系分享者开放可用模型。
            <Button variant="outline" @click="auth.logout()">退出登录</Button>
          </div>
        </template>
        <div v-if="error" role="alert" class="mt-3 flex items-center gap-2 text-sm">
          <span class="flex-1">{{ error }}</span>
          <Button size="sm" variant="outline" @click="retry++">重新读取</Button>
        </div>
      </section>
    </div>
  </main>
</template>

<style scoped>
.welcome {
  --accent-primary: var(--text-primary);
  --accent-primary-foreground: var(--bg-canvas);
  --accent-primary-hover: color-mix(in srgb, var(--text-primary) 85%, var(--bg-canvas));
  --accent-primary-soft: var(--bg-subtle);
  accent-color: var(--text-primary);
}

.harness-status {
  color: var(--text-secondary);
}

.harness-status-pending {
  color: color-mix(in srgb, var(--status-caution) 80%, var(--text-primary));
}

.harness-card-uninstalled {
  border-color: color-mix(in srgb, var(--border-default), var(--bg-sidebar));
  background-color: var(--bg-sidebar);
  color: var(--text-muted);
}

.harness-card-uninstalled .harness-status {
  color: inherit;
}

.scan-track {
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--border-default);
}

.scan-fill {
  height: 100%;
  border-radius: inherit;
  background: var(--accent-primary);
  transform: scaleX(0.35);
  transform-origin: left;
}

@media (prefers-reduced-motion: no-preference) {
  .scan-fill {
    animation: scan-progress 30s linear both;
  }
}

@keyframes scan-progress {
  0% {
    transform: scaleX(0.08);
  }
  100% {
    transform: scaleX(0.9);
  }
}
</style>

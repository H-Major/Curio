<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue';
import { ChevronDown, Download, FolderOpen, Package, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import AcceptancePanel from './AcceptancePanel.vue';
import HostProgramPicker from './HostProgramPicker.vue';
import ProgramProgress from '@/components/modals/ProgramProgress.vue';
import { useAuthStore } from '@/stores/auth';
import { programClient, supported, running, useProgressPoll } from '@/composables/usePrograms';
import type { HostProgram, ProgramStatus } from '@/composables/usePrograms';
import type { DownloadSource, Part, VersionAction } from '@/types/versions';
import {
  parts,
  programActions,
  programSources,
  size,
  existingProgramLabel,
  versionMessages,
} from '@/lib/versions';
import { authFailure } from '@/lib/authForms';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';

const { harnessId: id, native } = defineProps<{ harnessId: string; native?: boolean }>();
const emit = defineEmits<{ changed: []; ready: [value: boolean] }>();
const auth = useAuthStore();
const allowed = computed(
  () =>
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.permissions.includes('harness.manage') &&
    supported(id),
);
const api = allowed.value ? programClient(id) : undefined;
const versions = ref<ProgramStatus>();
const host = ref<HostProgram>();
const paths = ref({ path: '', adapter_path: '' });
const installMessages = {
  no_approved_package: '当前系统暂无现成的安装包。',
  runtime_required: '请点击「检测服务电脑程序」以准备 Node 运行环境。',
  busy: '程序正在使用中，请等当前对话结束后再试。',
  unavailable: '当前系统暂不支持自动安装这个程序。',
};
function componentName(key: string) {
  return versions.value?.components?.find((c) => c.id === key)?.label ?? parts[key as Part] ?? key;
}
function names(items: Record<string, string>) {
  return Object.entries(items)
    .map(([key, version]) => componentName(key) + ' ' + version)
    .join('、');
}
const fields = computed(() => {
  const keys: { field: 'path' | 'adapter_path'; key: string }[] = [];
  if (api) keys.push({ field: 'path', key: api.dual ? 'cli' : id });
  if (api?.dual) keys.push({ field: 'adapter_path', key: 'adapter' });
  return keys
    .filter(({ key }) => !versions.value?.current[key as Part]?.managed)
    .map((entry) => ({ ...entry, label: componentName(entry.key) }));
});
const sources: Record<DownloadSource, string> = {
  auto: '自动选择',
  official: '官方源',
  domestic_first: '国内镜像优先',
};
const poll = useProgressPoll();
let opening = true;
let epoch = 0;
const uncertain = ref(false);
const finishedHere = ref(false);
const searched = ref(false);
const installing = computed(() => running(versions.value?.installation.stage));
const maintaining = computed(() => installing.value || versions.value?.readiness === 'busy');
const actions = useAccountActions(async () => {
  if (!api || !allowed.value) return;
  const ticket = ++epoch;
  const wasRunning = maintaining.value;
  const [current, machine] = await Promise.all([api.versions(), api.host()]);
  versions.value = current;
  if (
    host.value?.path !== machine?.path ||
    host.value?.adapter_path !== machine?.adapter_path ||
    (uncertain.value && !maintaining.value)
  )
    paths.value = { path: machine?.path || '', adapter_path: machine?.adapter_path || '' };
  host.value = machine;
  if (wasRunning && !maintaining.value) {
    finishedHere.value = true;
    emit('changed');
  }
  if (maintaining.value) opening = false;
  if (opening && !current.busy && allowed.value) {
    opening = false;
    // A failed automatic check must leave the signed local snapshot accessible.
    void api
      .check('open')
      .then((snapshot) => {
        if (
          ticket === epoch &&
          versions.value?.installation.task_id === current.installation.task_id &&
          !actions.busy &&
          !actions.pending
        )
          versions.value = snapshot;
      })
      .catch(() => {});
  }
  poll(() => (actions.ready || actions.busy) && maintaining.value, actions.reload);
});
defineExpose({ reload: () => actions.reload() });
const disabled = computed(() => actions.busy || maintaining.value || !!versions.value?.busy);
const install = computed(() => (versions.value?.install_reason ? null : versions.value?.install));
const managing = ref(false);
const existing = ref(false);
watch(() => native && actions.ready && !actions.busy && !maintaining.value && versions.value?.readiness === 'not_selected', (ready) => {
  if (!ready || searched.value || !api) return;
  searched.value = true;
  existing.value = true;
  void actions.reload(async () => {
    host.value = await api.discover();
  });
});
// A prepared runtime by itself doesn't mean a Harness is installed.
const components = computed(() => {
  const state = versions.value;
  if (!state) return [];
  if (state.components?.length) return state.components;
  return Object.entries(state.current).map(([key, item]) => ({
    id: key,
    label: componentName(key),
    version: item.version,
    source: item.managed ? ('managed' as const) : ('host' as const),
  }));
});
const program = computed(() => components.value.filter((item) => item.id !== 'node'));
const installed = computed(
  () =>
    !!program.value.length &&
    (!api?.dual || ['cli', 'adapter'].every((key) => program.value.some((c) => c.id === key))) &&
    components.value.every((item) => item.source !== 'missing'),
);
const summary = computed(() => {
  if (!installed.value)
    return program.value.some((c) => c.source !== 'missing') ? '缺少部分组件' : '未安装';
  const main = program.value[0];
  const source = program.value.some((c) => c.source !== main.source)
    ? '混合来源'
    : programSources[main.source];
  return [main.version, source].filter(Boolean).join(' · ');
});
const revoked = computed(() =>
  Object.values(versions.value?.current ?? {}).some((v) => v?.revoked),
);
const details = computed(() => !installed.value || managing.value);
const canUseExisting = computed(() => !!host.value && fields.value.length > 0);
watch(installed, (complete) => {
  managing.value = complete && uncertain.value;
  existing.value = false;
});
const notices: Record<ProgramStatus['readiness'], string> = {
  busy: '正在安装或更新，页面会自动刷新进度，不用重复点击。',
  not_selected: '请先安装或选择程序，然后再打开「全局启用」。',
  sandbox_off: '请先去「设置 → 安全」开启沙箱，才能启用程序。',
  unqualified: '此程序组合尚不可启用，请查看下方沙箱验收状态。',
  unavailable: '当前系统缺少可用的沙箱环境，请在运行 Curio 的电脑上检查「安全」设置。',
  ready: '',
};
watch(
  () =>
    allowed.value &&
    actions.ready &&
    !actions.busy &&
    !actions.pending &&
    versions.value?.readiness === 'ready',
  (value) => emit('ready', value),
  { immediate: true },
);
onScopeDispose(() => emit('ready', false));
const issues = computed(() => {
  const state = versions.value;
  if (!state) return [];
  const codes = [state.unavailable, state.check_error];
  if (installed.value) codes.push(state.update_error, state.rollback_error);
  return [...new Set(codes)].filter(
    (code): code is string =>
      !!code &&
      (code !== 'VERSION_NO_PREVIOUS' || !!state.uninstall) &&
      !(code === 'VERSION_UNSUPPORTED' && state.install_reason === 'no_approved_package'),
  );
});
const sourceList = Object.keys(sources) as DownloadSource[];
function ask(
  title: string,
  target: string,
  description: string,
  submit: () => Promise<unknown>,
  danger = false,
) {
  void actions.ask({
    title,
    target,
    description,
    danger,
    async submit() {
      ++epoch;
      opening = false;
      uncertain.value = false;
      try {
        await submit();
      } catch (err) {
        uncertain.value = authFailure(err).uncertain;
        throw err;
      }
      emit('changed');
    },
  });
}
function maintain(action: keyof typeof programActions, state: VersionAction) {
  const before = Object.entries(versions.value!.current)
    .map(([key, item]) => componentName(key) + ' ' + item.version)
    .join('、');
  const target =
    action === 'versions/update' || action === 'versions/rollback'
      ? before + ' → ' + names(state.versions)
      : names(state.versions);
  const body = action !== 'install' ? { action_id: state.action_id } : {};
  const download = state.download_size ? `需下载 ${size(state.download_size)}。` : '无需下载。';
  let effect: string;
  if (action === 'uninstall') {
    effect =
      '会删除由 Curio 安装的程序和可回退的旧版本，所有用户将无法继续使用此 Harness。每个人的连接、历史对话和自行安装的程序都会保留。';
  } else if (action === 'install') {
    const fallback = versions.value?.fallback_count ? '如主版本不可用，会自动改用备选版本。' : '';
    effect =
      '将在运行 Curio 的电脑上安装程序，供所有用户使用。' +
      download +
      (state.reversible ? '安装后支持回退到上一版本。' : fallback);
  } else {
    const rollback = state.reversible ? '之后可以回退到上一版本。' : '切换后无法回退。';
    effect = '此次操作对所有用户生效。' + download + rollback;
  }
  ask(programActions[action], target, effect, () => api!.apply(action, body), action !== 'install');
}
function source(value: DownloadSource) {
  ask('切换下载线路', sources[value], '只改变之后下载此程序时优先使用的线路。', () =>
    api!.source(value),
  );
}
function discover() {
  ask(
    '检测服务电脑程序',
    '运行 Curio 的服务电脑',
    host.value?.runtime_available != null || api?.dual
      ? '扫描服务电脑上已安装的程序，并顺便准备好 Node 运行环境（不会自动切换或登录）。'
      : '扫描服务电脑上已安装的程序（不会自动切换或登录）。',
    async () => {
      await api!.discover();
      searched.value = true;
    },
  );
}
const confirmExisting = computed(() => native
  ? '请确认程序来源可信。通过隔离检查后，即使版本未收录，也可供所有用户使用。只共享程序，各人使用自己的连接。'
  : '请确认这个程序来源可信。Curio 会复制一份给所有用户共用（不会复制你的个人登录状态）。以后更新完原程序后，再点「检测服务电脑程序」即可。');
function choose(item: HostProgram['candidates'][number]) {
  ask(existingProgramLabel, item.path, confirmExisting.value, () => api!.choose(item.candidate_id), true);
}
function detachBoth() {
  ask(
    '同时解除两项关联',
    'Codex 程序和 Codex 连接组件',
    '解除关联后，所有用户都将暂停使用 Codex，电脑上的原文件不会被删除。',
    () => api!.select({ codex_path: '', acp_adapter_path: '' }),
    true,
  );
}
function pin(field: 'path' | 'adapter_path', clear = false) {
  const path = clear ? '' : paths.value[field].trim();
  const body = api!.pinBody(field, path);
  ask(
    clear ? '解除关联' : existingProgramLabel,
    clear ? host.value![field] : path,
    clear ? '解除关联后，所有用户都将暂停使用此组件，电脑上的原文件不会被删除。' : confirmExisting.value,
    () => api!.select(body),
    true,
  );
}
</script>
<template>
  <AccountActions v-if="allowed && api" :actions="actions" compact>
    <template #header>
      <header class="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 class="flex items-center gap-2 whitespace-nowrap font-medium">
          <Package :size="17" class="shrink-0 text-[var(--text-secondary)]" />程序管理
        </h3>
        <p
          v-if="versions && actions.ready"
          class="program-summary text-xs text-[var(--text-secondary)]"
        >
          {{ summary }}
          <span v-if="installed && versions.update" class="text-[var(--accent-primary)]">
            · 有可用更新
          </span>
        </p>
        <div class="ml-auto flex items-center gap-2">
          <Button
            v-if="actions.ready && installed"
            size="sm"
            variant="ghost"
            :aria-expanded="managing"
            :aria-controls="'program-' + id"
            @click="managing = !managing"
          >
            {{ managing ? '收起' : '管理' }}
            <ChevronDown :size="14" :class="managing && 'rotate-180'" />
          </Button>
          <slot name="switch" />
        </div>
      </header>
    </template>
    <div v-if="versions" class="space-y-3 text-sm empty:hidden">
      <p v-if="notices[versions.readiness] && !installing" class="meta" role="status">
        {{ native && versions.readiness === 'unqualified' ? '请在「使用已有程序」中重新确认可信程序。已撤销的版本不能启用。' : notices[versions.readiness] }}
      </p>
      <AcceptancePanel
        v-if="versions.qualification"
        :harness-id="id"
        :qualification="versions.qualification"
        :expanded="details"
        @changed="
          actions.reload();
          emit('changed');
        "
      />
      <p v-if="uncertain" role="status" class="meta">
        {{
          maintaining
            ? '暂未收到服务器确认，正在刷新最新进度。'
            : '暂不确定操作是否生效，请查看下方的最新程序状态。'
        }}
      </p>
      <p v-if="host?.error" role="alert" class="text-[var(--status-warning)]">
        服务电脑程序已变动或不兼容，请重新检测并确认。
      </p>
      <p v-if="revoked" role="alert" class="text-[var(--status-danger)]">
        当前版本已停用，请更换其他版本。
      </p>
      <p v-if="versions.busy && !maintaining" role="status" class="meta">
        程序正在使用或更新中，请稍后刷新。
      </p>
      <p v-if="versions.check_error" role="status" class="meta">
        {{ installed ? '暂时无法检查更新。' : '暂时无法获取可用安装包信息。' }}
      </p>
      <p v-if="versions.installation.error === 'PROGRAM_UNQUALIFIED'" role="alert">
        新版本暂未通过安全沙箱测试，已自动保留原版本。
      </p>
      <div
        v-if="
          versions.installation.stage !== 'idle' &&
          (versions.installation.stage !== 'completed' ||
            versions.installation.error ||
            managing ||
            finishedHere)
        "
      >
        <ProgramProgress
          :job="versions.installation"
          :installing="installing"
          :can-check-updates="installed"
          :disabled="actions.busy"
          @cancel="
            (task) =>
              ask(
                '取消下载',
                '程序安装',
                '已下载的部分会保留，下次可以继续下。',
                () => api!.apply('install/cancel', { task_id: task }),
                true,
              )
          "
        />
      </div>
      <div v-if="details" :id="'program-' + id" class="space-y-3">
        <div
          v-if="installed || program.some((c) => c.source !== 'missing') || !install"
          class="space-y-1 text-xs text-[var(--text-secondary)]"
        >
          <p v-for="component in components" :key="component.id" class="flex flex-wrap gap-x-2">
            <span class="font-medium text-[var(--text-primary)]"
              >{{ component.label }} {{ component.version }}</span
            >
            {{ programSources[component.source] }}
            <strong
              v-if="versions.current[component.id as Part]?.revoked"
              class="text-[var(--status-danger)]"
              >该版本已停用</strong
            >
          </p>
          <p v-if="installed && names(versions.recommended)">
            推荐 {{ names(versions.recommended)
            }}<span v-if="versions.update?.download_size">
              · 需下载 {{ size(versions.update.download_size) }}</span
            >
          </p>
          <p v-if="installed && names(versions.previous)">上一版 {{ names(versions.previous) }}</p>
          <p v-if="installed && versions.last_success">
            上次检查成功 {{ new Date(versions.last_success * 1000).toLocaleString() }}
          </p>
        </div>
        <p
          v-if="
            !installed &&
            !maintaining &&
            versions.install_reason &&
            versions.install_reason !== 'busy'
          "
          role="status"
          class="meta"
        >
          {{ installMessages[versions.install_reason] }}
        </p>
        <p v-else-if="!installed && versions.runtime_required" role="status" class="meta">
          {{ installMessages.runtime_required }}
        </p>
        <p v-for="code in issues" :key="code" class="meta">
          {{ versionMessages[code] || '暂时不可用，请稍后重试。' }}
        </p>
        <div
          v-if="!installed && (install || canUseExisting)"
          class="controls"
          role="group"
          aria-label="选择程序"
        >
          <Button v-if="install" :disabled="disabled" @click="maintain('install', install)">
            <Download :size="15" />{{ programActions.install }}
          </Button>
          <Button
            v-if="canUseExisting"
            variant="outline"
            :disabled="disabled"
            :aria-controls="'existing-' + id"
            :aria-expanded="existing"
            @click="existing = !existing"
          >
            <FolderOpen :size="15" />{{ existingProgramLabel }}
          </Button>
        </div>
        <p v-if="!installed && install" class="meta">
          {{ names(install.versions) }} ·
          <span class="whitespace-nowrap">{{
            install.download_size ? '需下载 ' + size(install.download_size) : '无需下载'
          }}</span>
          <span v-if="versions.fallback_count"> · {{ versions.fallback_count }} 个备用版本</span>
        </p>
        <div v-if="installed || versions.uninstall" class="controls">
          <Button
            v-if="installed"
            size="sm"
            variant="outline"
            :disabled="actions.busy || maintaining"
            @click="
              ask('检查更新', '可用版本', '只查看有没有新版本，不会自动安装。', () =>
                api!.check('manual'),
              )
            "
          >
            <RefreshCw :size="14" />检查更新
          </Button>
          <Button
            v-if="installed && versions.update"
            size="sm"
            :disabled="disabled"
            @click="maintain('versions/update', versions.update)"
          >
            {{ programActions['versions/update'] }}
          </Button>
          <Button
            v-if="installed && versions.rollback"
            size="sm"
            variant="outline"
            :disabled="disabled"
            @click="maintain('versions/rollback', versions.rollback)"
          >
            {{ programActions['versions/rollback'] }}
          </Button>
          <Button
            v-if="versions.uninstall"
            size="sm"
            variant="destructiveOutline"
            :disabled="disabled"
            @click="maintain('uninstall', versions.uninstall)"
          >
            {{ programActions.uninstall }}
          </Button>
        </div>
        <template v-if="host">
          <HostProgramPicker
            v-if="canUseExisting && (installed || existing)"
            :id="'existing-' + id"
            v-model="paths"
            :host="host"
            :fields="fields"
            :dual="api.dual"
            :disabled="disabled"
            :searched="searched"
            @discover="discover"
            @choose="choose"
            @pin="pin"
            @detach-both="detachBoth"
          />
          <details
            v-if="install || versions.uninstall || installed"
            class="space-y-2 text-xs text-[var(--text-secondary)]"
          >
            <summary class="cursor-pointer py-1">
              下载线路 · {{ sources[host.download_source] }}
            </summary>
            <p v-if="!versions.mirror" class="meta">暂无可用的国内镜像，将使用官方源。</p>
            <div class="controls">
              <Button
                v-for="key in sourceList"
                :key="key"
                size="xs"
                variant="outline"
                :disabled="disabled || host.download_source === key"
                @click="source(key)"
              >
                {{ sources[key] }}
              </Button>
            </div>
          </details>
        </template>
      </div>
    </div>
  </AccountActions>
</template>

<style scoped>
@container (width < 520px) {
  .program-summary {
    order: 1;
    flex-basis: 100%;
  }
}
</style>

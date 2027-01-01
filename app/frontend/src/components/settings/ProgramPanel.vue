<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { ChevronDown, Download, FolderOpen, Package, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import HostProgramPicker from './HostProgramPicker.vue';
import ProgramProgress from '@/components/modals/ProgramProgress.vue';
import { useAuthStore } from '@/stores/auth';
import { programClient, supported, running, useProgressPoll } from '@/composables/usePrograms';
import type { HostProgram, ProgramStatus } from '@/composables/usePrograms';
import type { HarnessPreview } from '@/types/api';
import type { DownloadSource, Part, VersionAction } from '@/types/versions';
import {
  parts,
  programActions,
  programSources,
  size,
  existingProgramLabel,
  versionMessages,
} from '@/lib/versions';
import { harnessLabel } from '@/lib/harnessLabel';
import { authFailure } from '@/lib/authForms';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { useProgramSnapshot } from './connectionSnapshots';

const { harnessId: id, preview } = defineProps<{
  harnessId: string;
  preview?: HarnessPreview['program'];
}>();
const emit = defineEmits<{ changed: [] }>();
const auth = useAuthStore();
const allowed = computed(
  () =>
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.permissions.includes('harness.manage') &&
    supported(id),
);
const api = allowed.value ? programClient(id) : undefined;
const programState = useProgramSnapshot(id, () => allowed.value);
const versions = computed(() => programState.snapshot.value?.versions);
const host = computed(() => programState.snapshot.value?.host);
function savedPaths(machine?: HostProgram) {
  return { path: machine?.path || '', adapter_path: machine?.adapter_path || '' };
}
const paths = ref(savedPaths(host.value));
const installMessages = {
  no_approved_package: '当前系统暂无现成的安装包。',
  runtime_required: '暂时无法准备所需的电脑环境，请检查网络和磁盘空间。',
  busy: '程序正在使用中，请等当前对话结束后再试。',
  unavailable: '当前系统暂不支持自动安装这个程序。',
};
function componentName(key: string) {
  return versions.value?.components?.find((c) => c.id === key)?.label ?? parts[key as Part] ?? key;
}
function names(items: Record<string, string>) {
  return Object.entries(items)
    .filter(([key]) => managing.value || !api?.dual || key === 'cli')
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
const uncertain = ref(false);
const finishedHere = ref(false);
const searched = ref(false);
const installing = computed(() => running(versions.value?.installation.stage));
const maintaining = computed(() => installing.value || versions.value?.readiness === 'busy');
const actions = useAccountActions(load, !!versions.value, {
  backgroundReads: true,
  onOpen: (current) => load(current, true),
  invalidate: programState.invalidate,
});
async function load(isCurrent: () => boolean, revisit = false) {
  if (!api || !allowed.value) return;
  const client = api;
  let wasRunning = maintaining.value;
  let previous = host.value;
  await programState.read(() => isCurrent() && !actions.pending, async () => {
    const [versions, host] = await Promise.all([client.versions(), client.host()]);
    return { versions, host };
  }, {
    opening: revisit,
    active: wasRunning || versions.value?.automatic === 'checking',
    received({ host: machine }) {
      actions.ready = true;
      if (
        previous?.path !== machine.path ||
        previous?.adapter_path !== machine.adapter_path ||
        (uncertain.value && !maintaining.value)
      ) paths.value = savedPaths(machine);
      previous = machine;
      if (wasRunning && !maintaining.value) {
        finishedHere.value = true;
        emit('changed');
      }
      wasRunning = maintaining.value;
      if (maintaining.value) opening = false;
      poll(() => (actions.ready || actions.busy) && maintaining.value, actions.reload);
    },
    refresh(value) {
      if (!opening || value.versions.busy || !allowed.value) return;
      opening = false;
      // Failure of the automatic check leaves the signed local snapshot accessible.
      return client.check('open').then((versions) => ({ ...value, versions })).catch(() => value);
    },
  });
  opening = false;
}
// A failed automatic check can leave no selected program. Reuse the normal
// chooser and its verification rather than sending an activation that cannot work.
function showProgramChoice() {
  if (!api || versions.value?.readiness !== 'not_selected') return false;
  managing.value = true;
  existing.value = true;
  void nextTick(() => {
    const target = document.getElementById('existing-' + id) ?? document.getElementById('program-' + id);
    target?.scrollIntoView?.({ block: 'nearest' });
  });
  return true;
}
defineExpose({
  reload: () => actions.reload(),
  sync: () => actions.sync(),
  get checking() { return checking.value; },
  get needsProgram() { return versions.value?.readiness === 'not_selected'; },
  showProgramChoice,
});
const disabled = computed(() => actions.busy || maintaining.value || !!versions.value?.busy);
const install = computed(() => (versions.value?.install_reason ? null : versions.value?.install));
const managing = ref(false);
const existing = ref(false);
watch(
  () =>
    managing.value &&
    actions.ready &&
    !actions.busy &&
    !maintaining.value &&
    versions.value?.automatic !== 'checking' &&
    versions.value?.readiness === 'not_selected',
  (ready) => {
    if (!ready || searched.value || !api) return;
    searched.value = true;
    existing.value = true;
    void actions.reload(async (current) => {
      programState.invalidate();
      const machine = await api.discover();
      if (current() && versions.value) programState.replace({ versions: versions.value, host: machine });
    });
  },
);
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
  if (!versions.value && preview)
    return [
      preview.version,
      preview.source === 'host' && preview.desktop && '桌面端内置',
      programSources[preview.source],
    ].filter(Boolean).join(' · ');
  if (versions.value?.automatic && !installed.value) return program.value[0]?.version ?? '';
  if (!installed.value)
    return program.value.some((c) => c.source !== 'missing') ? '缺少部分组件' : '未安装';
  const main = program.value[0];
  const source = programSources[main.source];
  return [main.version, main.source === 'host' && host.value?.desktop && '桌面端内置', source]
    .filter(Boolean)
    .join(' · ');
});
const revoked = computed(() =>
  Object.values(versions.value?.current ?? {}).some((v) => v?.revoked),
);
const details = computed(() => !installed.value || managing.value);
const checking = computed(() => versions.value?.automatic === 'checking');
const failed = computed(() => versions.value?.automatic && !checking.value);
const repair = computed(() => {
  const state = versions.value;
  if (!state?.repair || state.readiness === 'unavailable')
    return undefined;
  if (details.value || state.readiness !== 'ready' || revoked.value || host.value?.error)
    return state.repair;
  return undefined;
});
const canUseExisting = computed(() => !!host.value && fields.value.length > 0);
watch(installed, (complete) => {
  managing.value = complete && uncertain.value;
  existing.value = false;
});
const notices: Record<ProgramStatus['readiness'], string> = {
  busy: '正在安装或更新，页面会自动刷新进度，不用重复点击。',
  not_selected: '请选择或安装程序，可用后会自动启用。',
  unqualified: '当前版本尚未确认兼容，请更新程序或换用推荐版本。',
  unavailable: '这台电脑暂时无法运行此程序，请检查程序安装和电脑环境。',
  ready: '',
};
const latest = computed(() => !!versions.value?.latest_install && !maintaining.value && !checking.value);
const desktopOnly = computed(() =>
  id === 'antigravity' && host.value?.desktop_only && !host.value.candidates.length &&
  versions.value?.readiness === 'not_selected' && !checking.value,
);
const problem = computed(() => {
  const state = versions.value;
  if (checking.value || desktopOnly.value) return '';
  if (failed.value) return state?.automatic === 'incompatible'
    ? '无法启动已选程序或确认版本，请检查程序路径和运行所需组件。'
    : '没能连上已选程序，请检查程序文件是否完整。';
  if (!state || state.readiness !== 'unqualified') return state && notices[state.readiness];
  switch (state.qualification?.reason) {
    case 'revoked':
      return '当前版本已停用，请更换其他版本。';
    case 'retest_required':
      return __RUN_MODE__ === 'development'
        ? '兼容性要求已变化，请在「Harness 版本验收」中重新验收当前组合。'
        : notices.unqualified;
    case 'resume_required':
      return '此版本已恢复可用，确认后即可重新使用。';
    case 'reconciling':
      return '暂时无法确认此版本的可用状态，请稍后刷新。';
    default:
      return host.value?.path ? '已有程序需要重新检测，确认兼容后即可启用。' : notices.unqualified;
  }
});
const recheck = computed(() => {
  const state = versions.value;
  const machine = host.value;
  if (!api || !state || !machine || revoked.value) return;
  if (state.readiness !== 'unqualified' && !(state.readiness === 'not_selected' && machine.error))
    return;
  if (
    ['revoked', 'retest_required', 'resume_required', 'reconciling'].includes(
      state.qualification?.reason ?? '',
    )
  )
    return;
  // Use only the saved paths shown in the confirmation, never unsaved form edits.
  const paths = fields.value.filter(({ field }) => machine[field]);
  if (!paths.length) return;
  return {
    target: paths.map(({ field }) => machine[field]).join('、'),
    body: Object.assign({}, ...paths.map(({ field }) => api.pinBody(field, machine[field]))),
  };
});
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
function installLatest() {
  if (!latest.value || !api) return;
  const client = api;
  const label = id === 'antigravity' ? 'Antigravity CLI' : harnessLabel(id);
  ask(
    '一键安装最新版',
    label,
    '将在运行 Curio 的电脑上下载官方最新版，可能尚未经过 Curio 验收。检查通过后自动使用，保留原有连接和自行安装的程序。',
    () => client.apply('install', { channel: 'latest' }),
  );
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
      '会删除由 Curio 安装的程序和留作备用的旧版本，工作台和体验区将暂停使用此 Harness。你的连接、历史对话和自行安装的程序都会保留。';
  } else if (action === 'install') {
    const fallback = versions.value?.fallback_count ? '如主版本不可用，会自动改用备选版本。' : '';
    effect =
      '将在运行 Curio 的电脑上安装程序。' +
      download +
      (state.reversible ? '安装后可以退回上一版。' : fallback);
  } else {
    const rollback = state.reversible ? '之后可以退回上一版。' : '切换后无法退回上一版。';
    effect = '此次操作会同时影响工作台和体验区。' + download + rollback;
  }
  ask(programActions[action], target, effect, () => api!.apply(action, body), action !== 'install');
}
function useRecommended(state: VersionAction) {
  if (failed.value && api) {
    // The recovery button names the installation. Reconcile an unclear receipt
    // with a read only, never replay the update.
    void actions.reload(async (current) => {
      programState.invalidate();
      opening = false;
      let next: ProgramStatus;
      try {
        next = await api.apply('versions/update', { action_id: state.action_id });
        uncertain.value = false;
      } catch (err) {
        if (!authFailure(err).uncertain) throw err;
        uncertain.value = true;
        next = await api.versions();
      }
      if (!current() || !host.value) return;
      programState.replace({ versions: next, host: host.value });
      emit('changed');
      poll(() => maintaining.value, actions.reload);
    });
    return;
  }
  const download = state.download_size ? `需下载 ${size(state.download_size)}。` : '';
  ask(
    '换用推荐版',
    names(state.versions),
    download +
      '检测通过后切换到 Curio 管理的版本。保留自行安装的程序和个人连接。失败时保留原配置。',
    () => api!.apply('versions/update', { action_id: state.action_id }),
    true,
  );
}
function source(value: DownloadSource) {
  ask('切换下载线路', sources[value], '只改变之后下载此程序时优先使用的线路。', () =>
    api!.source(value),
  );
}
function discover() {
  ask(
    '扫描电脑上的程序',
    '运行 Curio 的电脑',
    host.value?.runtime_available != null || api?.dual
      ? '扫描电脑上已安装的程序，并顺便准备好所需的 Node 环境（不会自动切换或登录）。'
      : '扫描电脑上已安装的程序（不会自动切换或登录）。',
    async () => {
      await api!.discover();
      searched.value = true;
    },
  );
}
const confirmExisting =
  '请确认程序来源可信。Curio 将在本机运行程序副本以检查兼容性，保留原有程序和连接。';
function checkAgain() {
  const saved = recheck.value;
  if (saved && api)
    ask('重新检测并使用', saved.target, confirmExisting, () => api.select(saved.body), true);
}
function choose(item: HostProgram['candidates'][number]) {
  ask(existingProgramLabel, item.path, confirmExisting, () => api!.choose(item.candidate_id), true);
}
function detachBoth() {
  ask(
    '全部取消使用',
    'Codex 程序和 Codex 连接组件',
    '取消使用后，工作台和体验区将暂停使用 Codex，不会删除电脑上的原文件。',
    () => api!.select({ codex_path: '', acp_adapter_path: '' }),
    true,
  );
}
function pin(field: 'path' | 'adapter_path', clear = false) {
  const path = clear ? '' : paths.value[field].trim();
  const body = api!.pinBody(field, path);
  ask(
    clear ? '取消使用' : existingProgramLabel,
    clear ? host.value![field] : path,
    clear ? '取消使用后，工作台和体验区将暂停使用它，不会删除电脑上的原文件。' : confirmExisting,
    () => api!.select(body),
    true,
  );
}
</script>
<template>
  <AccountActions v-if="allowed && api" :actions="actions" compact progressive>
    <template #header>
      <header class="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 class="flex items-center gap-2 whitespace-nowrap font-medium">
          <Package :size="17" class="shrink-0 text-[var(--text-secondary)]" />安装与版本
        </h3>
        <p
          v-if="(versions && actions.ready) || (!versions && preview && !actions.message)"
          class="program-summary text-xs text-[var(--text-secondary)]"
        >
          {{ summary }}
          <span v-if="installed && versions?.update" class="text-[var(--accent-primary)]">
            · 有可用更新
          </span>
        </p>
        <div class="ml-auto flex items-center gap-2">
          <Button
            v-if="actions.ready && (installed || api.dual || failed)"
            size="sm"
            variant="ghost"
            :aria-expanded="managing"
            :aria-controls="'program-' + id"
            @click="managing = !managing"
          >
            {{ managing ? '收起' : api.dual || failed ? '高级管理' : '管理' }}
            <ChevronDown :size="14" :class="managing && 'rotate-180'" />
          </Button>
        </div>
      </header>
    </template>
    <div v-if="versions && actions.ready" class="space-y-3 text-sm empty:hidden">
      <p v-if="desktopOnly" role="status" class="meta">
        已检测到 Antigravity 桌面端。Curio 暂不支持桌面端，请安装 CLI 版。
      </p>
      <p v-if="problem && !installing && !revoked && (!host?.error || failed)" class="meta" role="status">
        {{ problem }}
      </p>
      <Button v-if="recheck && !checking && !failed" variant="accent" size="sm" :disabled="disabled" @click="checkAgain">
        <RefreshCw :size="14" />重新检测并使用
      </Button>
      <template
        v-else-if="
          !checking && !failed && !repair && !details && (versions.readiness === 'unqualified' || revoked || host?.error)
        "
      >
        <Button
          v-if="versions.update"
          variant="accent"
          size="sm"
          :disabled="disabled"
          @click="maintain('versions/update', versions.update)"
          >更新版本</Button
        >
        <Button
          v-else-if="versions.rollback"
          variant="accent"
          size="sm"
          :disabled="disabled"
          @click="maintain('versions/rollback', versions.rollback)"
          >{{ programActions['versions/rollback'] }}</Button
        >
        <Button
          v-else
          variant="accent"
          size="sm"
          :disabled="disabled"
          @click="
            ask('检查更新', '可用版本', '查找适合当前系统的推荐版本。', () => api!.check('manual'))
          "
          >检查更新</Button
        >
      </template>
      <Button v-if="latest && (installed || failed)" variant="accent" :disabled="disabled" @click="installLatest">
        <Download :size="15" />一键安装最新版
      </Button>
      <Button v-if="repair && !checking" variant="accent" size="sm" :disabled="disabled" @click="useRecommended(repair)">
        <Download :size="14" />{{ failed ? '下载安装推荐版本' : '换用推荐版' }}
      </Button>
      <p v-if="uncertain" role="status" class="meta">
        {{
          maintaining
            ? '暂未收到服务器确认，正在刷新最新进度。'
            : '暂不确定操作是否生效，请查看下方的最新程序状态。'
        }}
      </p>
      <p v-if="host?.error && !versions.automatic" role="alert" class="text-[var(--status-warning)]">
        电脑上的程序已变动或不兼容，请重新扫描并确认。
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
        新版本与当前环境不兼容，已保留原版本。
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
      <div v-if="details && (!versions.automatic || managing)" :id="'program-' + id" class="space-y-3">
        <div
          v-if="installed || program.some((c) => c.source !== 'missing') || !install"
          class="space-y-1 text-xs text-[var(--text-secondary)]"
        >
          <p v-for="component in components.filter(c => managing || (c.id !== 'node' && c.id !== 'adapter'))" :key="component.id" class="flex flex-wrap gap-x-2">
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
            !latest &&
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
          v-if="!installed && (install || canUseExisting || latest)"
          class="controls"
          role="group"
          aria-label="选择程序"
        >
          <Button v-if="latest && !failed" variant="accent" :disabled="disabled" @click="installLatest">
            <Download :size="15" />一键安装最新版
          </Button>
          <Button v-if="install" :variant="latest ? 'outline' : 'accent'" :disabled="disabled" @click="maintain('install', install)">
            <Download :size="15" />{{ latest ? '安装推荐版' : programActions.install }}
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
        <p v-if="!installed && install && names(install.versions)" class="meta">
          {{ latest ? '推荐版 ' : '' }}{{ names(install.versions) }} ·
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
            v-if="installed && versions?.update"
            variant="accent"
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
            :cli-only="id === 'antigravity'"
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

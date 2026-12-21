<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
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

const { harnessId: id } = defineProps<{ harnessId: string }>();
const emit = defineEmits<{ changed: []; ready: [value: boolean] }>();
const auth = useAuthStore();
const allowed = computed(
  () =>
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.permissions.includes('harness.manage') &&
    supported(id),
);
const local = computed(
  () =>
    allowed.value &&
    auth.view?.state === 'authenticated' &&
    auth.view.entry === 'local' &&
    auth.view.permissions.includes('host.manage'),
);
const api = allowed.value ? programClient(id) : undefined;
const versions = ref<ProgramStatus>();
const host = ref<HostProgram>();
const paths = ref({ path: '', adapter_path: '' });
const installMessages = {
  no_approved_package: '此平台暂无已审核安装包。',
  runtime_required: '远程安装前，请在服务电脑上点击「检测本机程序」，准备经审核的 Node 运行时。',
  busy: '程序正在使用，请等待任务结束。',
  unavailable: '此程序暂时无法安装，请检查版本或平台资格。',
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
  return keys.filter(({ key }) => !versions.value?.current[key as Part]?.managed);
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
const installing = computed(() => running(versions.value?.installation.stage));
const maintaining = computed(() => installing.value || versions.value?.readiness === 'busy');
const actions = useAccountActions(async () => {
  if (!api || !allowed.value) return;
  const ticket = ++epoch;
  const wasRunning = maintaining.value;
  const [current, machine] = await Promise.all([
    api.versions(),
    local.value ? api.host() : undefined,
  ]);
  versions.value = current;
  if (
    host.value?.path !== machine?.path ||
    host.value?.adapter_path !== machine?.adapter_path ||
    (uncertain.value && !maintaining.value)
  )
    paths.value = { path: machine?.path || '', adapter_path: machine?.adapter_path || '' };
  host.value = machine;
  if (wasRunning && !maintaining.value) emit('changed');
  if (maintaining.value) opening = false;
  if (
    opening &&
    !current.busy &&
    auth.view?.state === 'authenticated' &&
    Date.parse(auth.view.session.reauth_until) > Date.now()
  ) {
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
const disabled = computed(() => actions.busy || maintaining.value || !!versions.value?.busy);
const install = computed(() => (versions.value?.install_reason ? null : versions.value?.install));
const notices: Record<ProgramStatus['readiness'], string> = {
  busy: '正在维护，页面会自动读取进度。请勿重复提交。',
  not_selected: '请先选择或安装完整程序，再启用。若程序已变化，请在服务电脑上重新确认。',
  sandbox_off: '请先到「设置 → 安全」启用沙箱，再启用程序。',
  unqualified: '此平台上的程序版本或依赖尚未通过隔离验收，仅可离线检测和管理。',
  unavailable: '当前平台缺少可用的隔离环境，请在服务电脑上检查安全组件。',
  ready: '程序已通过本平台的隔离验收，可以全局启用。',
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
const sourceList = Object.keys(sources) as DownloadSource[];
const detach = '解除关联';
const detachBoth = '同时解除两项关联';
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
      '将从服务电脑删除 CurioTree 安装的程序及可回退版本，所有用户都将无法继续使用。保留个人连接、数据和自行安装的程序。';
  } else if (action === 'install') {
    const fallback = versions.value?.fallback_count
      ? '首次安装仅在版本下架或不兼容时尝试已审核的备选版本。'
      : '暂无备用版本。';
    effect =
      'CurioTree 将在服务电脑上安装程序，供所有用户使用。' +
      download +
      (state.reversible ? '可回退到上一版。' : fallback);
  } else {
    const rollback = state.reversible ? '可回退到上一版。' : '本次操作后无法回退。';
    effect = '此次操作影响所有用户。' + download + rollback;
  }
  ask(programActions[action], target, effect, () => api!.apply(action, body), action !== 'install');
}
function source(value: DownloadSource) {
  ask('更改下载线路', sources[value], '仅更改此程序后续下载的优先线路。', () => api!.source(value));
}
const confirmExisting =
  '请确认程序来源可信。CurioTree 将复制程序及必要依赖供所有用户使用，不会复制登录状态。请通过原渠道更新后重新检测。';
function pin(field: 'path' | 'adapter_path', clear = false) {
  const path = clear ? '' : paths.value[field].trim();
  const body = api!.pinBody(field, path);
  ask(
    clear ? detach : existingProgramLabel,
    clear ? host.value![field] : path,
    clear ? '所有用户都将停止使用此组件，服务电脑上的原文件会保留。' : confirmExisting,
    () => api!.select(body),
    true,
  );
}
</script>
<template>
  <AccountActions v-if="allowed && api" :actions="actions">
    <template #intro>
      <h3 class="font-semibold text-sm text-[var(--text-primary)]">全局程序</h3>
      所有用户共享可执行文件。维护前需等待问答和登录结束。
    </template>
    <template v-if="versions">
      <div class="rounded-lg border p-3 space-y-2">
        <p role="status">{{ notices[versions.readiness] }}</p>
        <p v-if="uncertain" role="status" class="meta">
          {{
            maintaining
              ? '提交结果待确认，正在重新读取状态。'
              : '提交结果未确认，请核对最新程序信息。'
          }}
        </p>
        <p v-if="versions.install_reason" role="status" class="meta">
          {{ installMessages[versions.install_reason] }}
        </p>
        <p v-else-if="versions.runtime_required" role="status" class="meta">
          {{ installMessages.runtime_required }}
        </p>
        <p v-if="versions.installation.error === 'PROGRAM_UNQUALIFIED'" role="alert">
          新组合尚未通过隔离验收，已保留原版本。
        </p>
        <p
          v-if="!versions.components?.length && !Object.keys(versions.current).length"
          class="meta"
        >
          {{ local ? '尚未选择程序' : '暂无由 CurioTree 管理的程序' }}
        </p>
        <template v-if="versions.components?.length">
          <p v-for="component in versions.components" :key="component.id" class="break-words">
            {{ component.label }} {{ component.version }} ·
            {{ programSources[component.source] }}
            <strong
              v-if="versions.current[component.id as Part]?.revoked"
              class="text-[var(--status-danger)]"
              >该版本已停用</strong
            >
          </p>
        </template>
        <p v-for="(item, key) in versions.components?.length ? {} : versions.current" :key="key">
          {{ componentName(key) }} {{ item?.version }} ·
          {{ item?.managed ? programSources.managed : programSources.host }}
          <strong v-if="item?.revoked" class="text-[var(--status-danger)]">该版本已停用</strong>
        </p>
        <p v-if="names(versions.recommended)" class="meta">
          推荐 {{ names(versions.recommended) }} · 需下载 {{ size(versions.download_size) }}
          <span v-if="install">
            ·
            {{
              versions.fallback_count
                ? '备用版本 ' + versions.fallback_count + ' 个'
                : '暂无备用版本'
            }}
          </span>
        </p>
        <p v-if="names(versions.previous)" class="meta">上一版 {{ names(versions.previous) }}</p>
        <p v-if="versions.last_success" class="meta">
          上次检查成功 {{ new Date(versions.last_success * 1000).toLocaleString() }}
        </p>
        <p v-if="versions.busy && !maintaining" class="meta" role="status">
          程序正在使用或维护，请稍后刷新。
        </p>
        <p
          v-for="code in new Set(
            [
              versions.unavailable,
              versions.check_error,
              versions.update_error,
              versions.rollback_error,
            ].filter(
              (v): v is string => !!v && (v !== 'VERSION_NO_PREVIOUS' || !!versions?.uninstall),
            ),
          )"
          :key="code"
          class="meta"
        >
          {{ versionMessages[code] || '暂时不可用，请稍后重试。' }}
        </p>
        <p v-if="install" class="meta">
          推荐使用「{{ programActions.install }}」。CurioTree
          会在服务电脑上安装程序，之后可以在这里更新、回退或卸载。
        </p>
        <div class="controls">
          <Button
            size="sm"
            variant="outline"
            :disabled="actions.busy || maintaining"
            @click="
              ask('检查更新', '版本清单', '仅检查已审核的版本，不会自动安装。', () =>
                api!.check('manual'),
              )
            "
            >检查更新</Button
          >
          <Button
            v-if="install"
            size="sm"
            :disabled="disabled"
            @click="maintain('install', install)"
            >{{ programActions.install }}</Button
          >
          <Button
            v-if="versions.update"
            size="sm"
            :disabled="disabled"
            @click="maintain('versions/update', versions.update)"
            >{{ programActions['versions/update'] }}</Button
          >
          <Button
            v-if="versions.rollback"
            size="sm"
            variant="outline"
            :disabled="disabled"
            @click="maintain('versions/rollback', versions.rollback)"
            >{{ programActions['versions/rollback'] }}</Button
          >
          <Button
            v-if="versions.uninstall"
            size="sm"
            variant="destructiveOutline"
            :disabled="disabled"
            @click="maintain('uninstall', versions.uninstall)"
            >{{ programActions.uninstall }}</Button
          >
        </div>
        <ProgramProgress
          :job="versions.installation"
          :installing="installing"
          :disabled="actions.busy"
          @cancel="
            (task) =>
              ask(
                '取消下载',
                '全局程序',
                '保留可复用的下载部分。',
                () => api!.apply('install/cancel', { task_id: task }),
                true,
              )
          "
        />
      </div>
      <template v-if="local && host">
        <div>
          <p class="meta">下载线路 · {{ sources[host.download_source] }}</p>
          <p v-if="!versions.mirror" class="meta">暂无可用的国内镜像，将使用官方源。</p>
          <div class="controls mt-1">
            <Button
              v-for="key in sourceList"
              :key="key"
              size="xs"
              variant="outline"
              :disabled="disabled || host.download_source === key"
              @click="source(key)"
              >{{ sources[key] }}</Button
            >
          </div>
        </div>
        <details v-if="fields.length" class="rounded-lg border p-3 space-y-3">
          <summary class="cursor-pointer font-medium">
            {{ existingProgramLabel }} · {{ host.platform }}
          </summary>
          <p class="meta">
            选择服务电脑上已安装的程序。请通过原渠道自行更新，更新后重新检测并确认。
          </p>
          <p v-if="host.runtime_available != null || api.dual" class="meta">
            {{
              host.runtime_available
                ? '已准备好远程安装所需的 Node 运行时。'
                : '检测时会尝试准备远程安装所需的 Node 运行时，仅接受经审核的版本。'
            }}
          </p>
          <p class="meta">只选择可信程序的绝对路径。原文件变化时请重新确认。</p>
          <p v-if="host.error" role="alert">程序已变化或不兼容，请核对来源。</p>
          <p v-for="path in host.suggestions" :key="path" class="meta break-all">
            迁移前的路径，仅供核对 · {{ path }}
          </p>
          <Button
            size="sm"
            variant="outline"
            :disabled="disabled"
            @click="
              ask(
                '检测本机程序',
                '仅本机管理员可见',
                host.runtime_available != null || api.dual
                  ? '检查候选路径，并为远程安装保存已审核的 Node 程序副本。不自动选择或登录。'
                  : '检查候选路径，不自动选择或登录。',
                () => api!.discover(),
              )
            "
            >检测本机程序</Button
          >
          <div
            v-for="item in host.candidates.filter((item) =>
              fields.some((f) => f.key === item.component),
            )"
            :key="item.candidate_id"
            class="record"
          >
            <span class="break-all"
              >{{ componentName(item.component) }} {{ item.version }} · {{ item.path }}</span
            >
            <Button
              size="sm"
              variant="outline"
              :disabled="disabled"
              @click="
                ask(
                  existingProgramLabel,
                  item.path,
                  confirmExisting,
                  () => api!.choose(item.candidate_id),
                  true,
                )
              "
              >选择</Button
            >
          </div>
          <form
            v-for="{ field, key } in fields"
            :key="field"
            class="space-y-2"
            @submit.prevent="pin(field)"
          >
            <label :for="'host-' + id + field">{{ componentName(key) }} 路径</label>
            <Input
              :id="'host-' + id + field"
              v-model="paths[field]"
              autocomplete="off"
              autocapitalize="none"
              :spellcheck="false"
              :disabled="disabled"
            />
            <div class="controls">
              <Button type="submit" size="sm" :disabled="disabled || !paths[field].trim()">{{
                existingProgramLabel
              }}</Button>
              <Button
                v-if="host[field]"
                size="sm"
                variant="destructiveOutline"
                :disabled="disabled"
                @click="pin(field, true)"
                >{{ detach }}</Button
              >
            </div>
          </form>
          <Button
            v-if="api.dual && host.path && host.adapter_path"
            size="sm"
            variant="destructiveOutline"
            :disabled="disabled"
            @click="
              ask(
                detachBoth,
                'Codex CLI 和 ACP 连接组件',
                '解除两项关联，所有用户都将停止使用。保留主机上的原文件。',
                () => api!.select({ codex_path: '', acp_adapter_path: '' }),
                true,
              )
            "
            >{{ detachBoth }}</Button
          >
        </details>
      </template>
    </template>
  </AccountActions>
</template>

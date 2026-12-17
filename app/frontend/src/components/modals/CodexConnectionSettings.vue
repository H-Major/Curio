<script setup lang="ts">
import { computed, ref } from 'vue';
import { ArrowRight, CheckCircle2, ChevronRight, CircleAlert, RefreshCw } from 'lucide-vue-next';
import CodexLogin from '@/components/CodexLogin.vue';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import { useCodexConnection } from '@/composables/useCodexConnection';
import { formatDateTime } from '@/lib/utils';
import CodexInstall from './CodexInstall.vue';
import ProgramVersions from './ProgramVersions.vue';
import DownloadLine from './DownloadLine.vue';

const emit = defineEmits<{ models: [] }>();
const {
  settings,
  state,
  local,
  programInput,
  adapterInput,
  disabled,
  versionBusy,
  detecting,
  installing,
  run,
  error,
  unavailable,
} = useCodexConnection();
const ready = computed(() => state.value?.program.status === 'ready');
const blocked = ref(false);
const advanced = ref<HTMLElement>();
const adapterOnly = computed(
  () =>
    ready.value && state.value?.program.source !== 'app' && state.value?.adapter.source === 'app',
);
const canConnect = computed(
  () => !blocked.value && ready.value && state.value?.adapter.status === 'ready',
);
const caps = computed(() => settings.capabilities);
const authenticated = computed(() => caps.value?.auth_status === 'authenticated');
const askable = computed(() => settings.askableHarnessIds.includes('codex'));
const origin = {
  path: '本机 CLI',
  desktop: '桌面端内置程序',
  app: 'CurioTree 专用',
  legacy: '项目已有程序',
  manual: '手动指定',
  experiment: 'ACP 验证目录',
};
const status = {
  ready: '可用',
  missing: '未找到',
  incompatible: '不兼容',
  restricted: '无访问权限',
  changed: '文件已变化',
  timeout: '检测超时',
};
const example = computed(() => {
  if (state.value?.platform === 'windows') return '例如 C:\\Tools\\Codex\\codex.exe';
  if (state.value?.platform === 'macos') return '例如 /Applications/Codex.app';
  return '例如 /usr/local/bin/codex';
});
const guidance = computed(() => {
  const current = state.value;
  if (!current) return '';
  if (blocked.value) return '当前版本已停用，请检查下方的版本信息。';
  if (current.program.error === 'PROGRAM_SETTINGS')
    return '请检查 Codex 设置与独立登录目录是否可访问、是否与本机登录目录冲突。修复后重启服务。';
  if (current.mode === 'manual' && !ready.value)
    return '已保留失效的手动路径。请重新指定程序、确认替代项或恢复自动检测。';
  if (current.program.status === 'timeout')
    return '部分程序检测超时，可能还有未识别的副本。请重新检测或指定路径。';
  if (current.program.status === 'restricted')
    return '部分位置无访问权限，可能还有未识别的副本。请检查权限或指定其他路径。';
  if (current.program.status === 'incompatible')
    return '未找到兼容版本。请升级已有程序、指定其他路径或按需安装。';
  if (!ready.value)
    return current.platform === 'wsl2'
      ? '未在当前 WSL 中找到可用的 Codex。请指定 WSL 内的 Linux 程序路径，或下载安装 Linux 版。'
      : '已检查本机 CLI 和桌面端。若安装在其他位置，可在下方指定路径。';
  if (!canConnect.value) return '已找到 Codex。准备好 ACP 连接组件即可继续，无需重装 CLI。';
  return '';
});
</script>

<template>
  <section
    class="min-w-0 space-y-4 text-xs leading-relaxed text-[var(--text-primary)]"
    data-testid="codex-connection"
  >
    <header class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-base font-semibold">
        <span class="font-normal text-[var(--text-muted)]">Codex / </span>连接
      </h3>
      <div class="flex flex-wrap items-center gap-2">
        <Button
          v-if="local && settings.activeHarnessId === 'codex'"
          variant="outline"
          size="xs"
          :disabled="disabled || installing"
          @click="run({ action: 'check' })"
        >
          <RefreshCw
            :size="13"
            :class="settings.isCheckingConnection ? 'motion-safe:animate-spin' : ''"
          />
          {{ settings.isCheckingConnection ? '检测中…' : '重新检测' }}
        </Button>
        <Button
          v-if="local && settings.activeHarnessId === 'codex' && settings.allModels.length"
          variant="outline"
          size="xs"
          @click="emit('models')"
        >
          查看模型 <ArrowRight :size="13" />
        </Button>
      </div>
    </header>
    <p v-if="!local" class="text-[var(--text-secondary)]">
      {{ askable ? 'Codex 可提问。' : 'Codex 暂不可用。' }}请在运行 CurioTree 的电脑上配置。
    </p>
    <p v-else-if="settings.activeHarnessId !== 'codex'">
      当前正在使用模拟服务，请以 Codex 模式启动后配置。
    </p>
    <template v-else>
      <p v-if="error || unavailable" role="alert" class="text-[var(--status-danger)]">
        {{ error || '暂时无法获取进度，正在重连。' }}
      </p>
      <p v-if="!state && !error" role="status">正在读取本机程序状态…</p>
      <template v-if="state">
        <div
          class="space-y-3 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-canvas)] p-3.5"
        >
          <div class="flex flex-wrap items-center gap-2">
            <CheckCircle2
              v-if="ready && !blocked"
              :size="16"
              class="text-[var(--status-success)]"
            />
            <CircleAlert v-else :size="16" class="text-[var(--status-warning)]" />
            <span class="text-sm font-medium">
              {{
                ready
                  ? 'Codex ' + state.program.version
                  : 'Codex 程序' + status[state.program.status]
              }}
            </span>
            <Badge v-if="state.program.source" variant="accent">{{
              origin[state.program.source]
            }}</Badge>
            <Badge v-if="state.platform === 'wsl2'">WSL · Linux</Badge>
          </div>
          <p
            v-if="state.program.path"
            class="break-all font-mono text-[11px] text-[var(--text-secondary)]"
          >
            {{ state.program.path }}
          </p>
          <p v-if="guidance" class="text-[var(--text-secondary)]">{{ guidance }}</p>
          <div
            v-for="candidate in state.candidates"
            :key="candidate.candidate_id"
            class="flex flex-wrap items-center gap-2 rounded-[var(--radius-md)] bg-[var(--bg-surface)] p-2.5"
          >
            <div class="min-w-0 flex-1 basis-44">
              <span class="font-medium"
                >{{ origin[candidate.source] }} · {{ candidate.version }}</span
              >
              <p class="mt-1 break-all font-mono text-[11px] text-[var(--text-secondary)]">
                {{ candidate.path }}
              </p>
            </div>
            <Button
              size="xs"
              :disabled="disabled || installing"
              @click="run({ action: 'select', data: { candidate_id: candidate.candidate_id } })"
              >改用此程序</Button
            >
          </div>
          <div class="flex flex-wrap items-center gap-2 text-[var(--text-secondary)]">
            ACP 连接组件
            <Badge :variant="state.adapter.status === 'ready' ? 'success' : 'warning'">
              {{ state.adapter.version || status[state.adapter.status] }}
            </Badge>
          </div>
          <p v-if="detecting" role="status">正在检测程序和连接组件…</p>
          <CodexInstall
            v-else
            :state="state"
            :disabled="installing ? versionBusy : disabled"
            :installing="installing"
            @command="run"
          />
          <ProgramVersions
            harness="codex"
            :state="state"
            :installing="installing"
            :disabled="versionBusy"
            :controls="adapterOnly ? advanced : undefined"
            @blocked="blocked = $event"
            @refresh="run({ action: 'status' }, true)"
          >
            <template #line>
              <DownloadLine
                v-if="ready && state.adapter.status === 'ready'"
                name="Codex"
                :source="state.download_source"
                :disabled="disabled"
                @change="run({ action: 'download-source', data: { download_source: $event } })"
              />
            </template>
          </ProgramVersions>
        </div>

        <div v-if="canConnect" class="space-y-2.5">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex flex-wrap items-center gap-2">
              <h4 class="text-sm font-medium">账号与服务</h4>
              <Badge :variant="authenticated ? 'success' : 'warning'">{{
                authenticated
                  ? '已认证'
                  : caps?.auth_status === 'unauthenticated'
                    ? '未认证'
                    : '认证状态未知'
              }}</Badge>
              <Badge v-if="askable" variant="success">可提问</Badge>
            </div>
            <CodexLogin v-if="!detecting" in-settings />
          </div>
          <p v-if="caps?.connection_message && !askable" class="text-[var(--text-secondary)]">
            {{ caps.connection_message }}
          </p>
          <p v-else-if="authenticated && !askable" class="text-[var(--text-secondary)]">
            暂时没有可用模型，请检查模型设置和网络后重新检测。
          </p>
          <p v-if="authenticated" class="text-[var(--text-secondary)]">
            {{ caps?.auth_account || '' }}
            {{
              caps?.auth_mode === 'reuse'
                ? '正在使用本机登录，退出仅断开本应用。'
                : '使用 CurioTree 独立登录，退出仅影响本应用。'
            }}
          </p>
        </div>

        <div class="space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <label for="codex-program-path" class="text-sm font-medium">指定本机程序</label>
            <Button
              v-if="state.mode === 'manual' || state.program.pending_path"
              size="xs"
              variant="ghost"
              :disabled="disabled || installing"
              @click="run({ action: 'program', data: { codex_path: '' } })"
              >恢复自动检测</Button
            >
          </div>
          <p v-if="state.program.pending_path" class="text-[var(--status-warning)]">
            这是旧版保存的路径，请检测并确认后使用。
          </p>
          <form
            class="flex flex-wrap items-center gap-2"
            @submit.prevent="
              programInput.trim() &&
              run({ action: 'program', data: { codex_path: programInput.trim() } })
            "
          >
            <Input
              id="codex-program-path"
              v-model="programInput"
              class="min-w-0 flex-1 basis-48"
              :placeholder="example"
              :disabled="disabled || installing"
              autocomplete="off"
              spellcheck="false"
            />
            <Button
              type="submit"
              size="sm"
              variant="outline"
              :disabled="!programInput.trim() || disabled || installing"
              >检测并使用</Button
            >
          </form>
          <p class="text-[var(--text-muted)]">
            {{
              state.platform === 'wsl2'
                ? '仅支持当前 WSL 发行版内的 Linux 程序绝对路径。'
                : '填写受信任的 Codex 程序或桌面端安装目录的绝对路径。'
            }}
          </p>
        </div>

        <details
          class="group border-t border-[var(--border-default)] pt-3"
          :open="!!state.adapter.pending_path || (!!state.adapter.manual_path && !canConnect)"
        >
          <summary class="flex cursor-pointer list-none items-center gap-1.5 font-medium">
            <ChevronRight :size="14" class="group-open:rotate-90" />高级设置 · ACP 连接组件
          </summary>
          <div class="mt-3 space-y-2">
            <div ref="advanced" />
            <p
              v-if="state.adapter.path"
              class="break-all font-mono text-[11px] text-[var(--text-secondary)]"
            >
              {{ state.adapter.path }}
            </p>
            <p v-if="state.adapter.pending_path" class="text-[var(--status-warning)]">
              旧版路径须检测后才会生效。
            </p>
            <label for="codex-acp-path" class="block">ACP 适配器绝对路径</label>
            <form
              class="flex flex-wrap items-center gap-2"
              @submit.prevent="
                adapterInput.trim() &&
                run({ action: 'program', data: { acp_adapter_path: adapterInput.trim() } })
              "
            >
              <Input
                id="codex-acp-path"
                v-model="adapterInput"
                class="min-w-0 flex-1 basis-48"
                placeholder="填写 codex-acp 的完整路径"
                :disabled="disabled || installing"
                autocomplete="off"
                spellcheck="false"
              />
              <Button
                type="submit"
                variant="outline"
                size="sm"
                :disabled="disabled || installing || !adapterInput.trim()"
                >检测并使用组件</Button
              >
            </form>
            <Button
              v-if="state.adapter.manual_path || state.adapter.pending_path"
              variant="ghost"
              size="xs"
              :disabled="disabled || installing"
              @click="run({ action: 'program', data: { acp_adapter_path: '' } })"
              >恢复组件自动检测</Button
            >
          </div>
        </details>
        <p v-if="caps?.checked_at" class="text-[11px] text-[var(--text-muted)]">
          上次连接检测 {{ formatDateTime(caps.checked_at) }}
        </p>
      </template>
    </template>
  </section>
</template>

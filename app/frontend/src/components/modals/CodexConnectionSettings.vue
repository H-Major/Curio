<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  ArrowRight,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  RefreshCw,
} from 'lucide-vue-next';
import CodexLogin from '@/components/CodexLogin.vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import { useCodexConnection } from '@/composables/useCodexConnection';
import { formatDateTime } from '@/lib/utils';
import CodexInstall from './CodexInstall.vue';
import HarnessIcon from './HarnessIcon.vue';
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
const versionTag = (value: string | null | undefined) =>
  value ? (value.startsWith('v') ? value : 'v' + value) : '';
const programStatus = computed(() => {
  const current = state.value;
  if (!current) return '';
  if (blocked.value) return '当前版本已停用';
  if (ready.value) return '程序就绪';
  if (current.program.status === 'missing') return '程序未找到';
  if (current.program.status === 'incompatible') return '程序不兼容';
  return status[current.program.status];
});
const authStatus = computed(() => {
  if (authenticated.value) return '已认证';
  return caps.value?.auth_status === 'unauthenticated' ? '未认证' : '认证状态未知';
});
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
    class="min-w-0 space-y-4 text-xs text-[var(--text-primary)]"
    data-testid="codex-connection"
  >
    <header class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-base font-semibold">
        <span class="font-normal text-[var(--text-muted)]">Codex / </span>连接
      </h3>
      <Button
        v-if="local && settings.activeHarnessId === 'codex'"
        variant="outline"
        size="xs"
        :disabled="disabled || installing"
        @click="run({ action: 'check' })"
      >
        <RefreshCw
          :size="12"
          :class="{ 'motion-safe:animate-spin': settings.isCheckingConnection }"
        />
        {{ settings.isCheckingConnection ? '检测中…' : '重新检测' }}
      </Button>
    </header>

    <template v-if="!local">
      <p class="leading-relaxed text-[var(--text-secondary)]">
        连接、登录和模型展示由服务所在电脑管理。请在运行 CurioTree 的电脑上配置。
      </p>
      <section class="space-y-3 rounded-lg border border-[var(--border-default)] p-3.5">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-3">
            <span class="inline-flex rounded-lg bg-[var(--bg-subtle)] p-2.5 text-[var(--text-primary)]"><HarnessIcon harness="codex" :size="19" /></span>
            <div class="space-y-1">
              <h4 class="text-sm font-semibold">Codex</h4>
              <p class="flex items-center gap-1.5 text-[var(--text-secondary)]">
                <CircleCheck v-if="askable" :size="13" class="text-[var(--status-success)]" />
                <CircleAlert v-else :size="13" class="text-[var(--status-warning)]" />
                {{ askable ? '可提问' : '暂不可用' }}
              </p>
            </div>
          </div>
        </div>
      </section>
    </template>
    <p
      v-else-if="settings.activeHarnessId !== 'codex'"
      class="leading-relaxed text-[var(--text-secondary)]"
    >
      当前正在使用模拟服务，请以 Codex 模式启动后配置。
    </p>
    <template v-else>
      <p v-if="!state && !error" role="status" class="text-[var(--text-secondary)]">
        正在读取本机程序状态…
      </p>
      <p v-else-if="detecting" role="status" class="text-[var(--text-secondary)]">
        正在检测程序和连接组件…
      </p>
      <p
        v-if="error || unavailable"
        role="alert"
        class="leading-relaxed text-[var(--status-danger)]"
      >
        {{ error || '暂时无法获取进度，正在重连。' }}
      </p>

      <div v-if="state" class="space-y-5">
        <section class="space-y-3 rounded-lg border border-[var(--border-default)] p-3.5">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex items-center gap-3">
              <span class="inline-flex rounded-lg bg-[var(--bg-subtle)] p-2.5 text-[var(--text-primary)]"><HarnessIcon harness="codex" :size="19" /></span>
              <div class="space-y-1">
                <h4 class="text-sm font-semibold">
                  Codex
                  <span
                    v-if="ready && state.program.version"
                    class="font-normal text-[var(--text-muted)]"
                  >
                    {{ versionTag(state.program.version) }}
                  </span>
                </h4>
                <p class="flex flex-wrap items-center gap-1.5 text-[var(--text-secondary)]">
                  <CircleCheck
                    v-if="ready && !blocked"
                    :size="13"
                    class="text-[var(--status-success)]"
                  />
                  <CircleAlert v-else :size="13" class="text-[var(--status-warning)]" />
                  <span>{{ programStatus }}</span>
                  <template v-if="state.program.source">
                    <span>·</span>
                    <span>{{ origin[state.program.source] }}</span>
                  </template>
                  <template v-if="state.platform === 'wsl2'">
                    <span>·</span>
                    <span>WSL · Linux</span>
                  </template>
                </p>
              </div>
            </div>
            <div class="flex items-center gap-1.5 text-[var(--text-secondary)]">
              <CircleCheck
                v-if="state.adapter.status === 'ready'"
                :size="13"
                class="text-[var(--status-success)]"
              />
              <CircleAlert v-else :size="13" class="text-[var(--status-warning)]" />
              <span>
                ACP 连接组件
                <span class="text-[var(--text-muted)]">
                  {{
                    state.adapter.version
                      ? versionTag(state.adapter.version)
                      : status[state.adapter.status]
                  }}
                </span>
              </span>
            </div>
          </div>

          <p
            v-if="state.program.path"
            class="break-all font-mono text-[11px] text-[var(--text-muted)]"
          >
            {{ state.program.path }}
          </p>
          <p v-if="guidance" class="leading-relaxed text-[var(--status-warning)]">
            {{ guidance }}
          </p>
          <div
            v-for="candidate in state.candidates"
            :key="candidate.candidate_id"
            class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--bg-subtle)] p-2.5"
          >
            <div class="min-w-0 flex-1 basis-44 space-y-0.5">
              <p class="font-medium text-[var(--text-primary)]">
                {{ origin[candidate.source] }}
                <span class="font-normal text-[var(--text-muted)]">
                  {{ versionTag(candidate.version) }}
                </span>
              </p>
              <p class="break-all font-mono text-[11px] text-[var(--text-secondary)]">
                {{ candidate.path }}
              </p>
            </div>
            <Button
              size="xs"
              :disabled="disabled || installing"
              @click="run({ action: 'select', data: { candidate_id: candidate.candidate_id } })"
            >
              改用此程序
            </Button>
          </div>

          <CodexInstall
            v-if="!detecting"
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
          <p class="leading-relaxed text-[var(--text-secondary)]">
            检测仅验证程序与连接组件，不会发送问题。
            <template v-if="caps?.checked_at">
              上次连接检测 {{ formatDateTime(caps.checked_at) }}。
            </template>
          </p>
        </section>

        <form
          class="space-y-2"
          @submit.prevent="
            programInput.trim() &&
            run({ action: 'program', data: { codex_path: programInput.trim() } })
          "
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <label for="codex-program-path" class="block text-sm font-medium">程序路径</label>
            <Button
              v-if="state.mode === 'manual' || state.program.pending_path"
              type="button"
              size="xs"
              variant="ghost"
              :disabled="disabled || installing"
              @click="run({ action: 'program', data: { codex_path: '' } })"
            >
              恢复自动检测
            </Button>
          </div>
          <p v-if="state.program.pending_path" class="leading-relaxed text-[var(--status-warning)]">
            这是旧版保存的路径，请检测并确认后使用。
          </p>
          <div class="flex flex-wrap items-center gap-2">
            <Input
              id="codex-program-path"
              v-model="programInput"
              class="h-8 min-w-36 flex-1 text-xs"
              aria-label="Codex 程序路径"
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
            >
              检测并使用
            </Button>
          </div>
          <p class="leading-relaxed text-[var(--text-muted)]">
            {{
              state.platform === 'wsl2'
                ? '仅支持当前 WSL 发行版内的 Linux 程序绝对路径。'
                : '填写受信任的 Codex 程序或桌面端安装目录的绝对路径。'
            }}
          </p>
        </form>

        <section
          v-if="canConnect"
          class="space-y-2.5 border-t border-[var(--border-default)] pt-4"
        >
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="space-y-1.5">
              <h4 class="text-sm font-medium">账号与服务</h4>
              <p class="flex flex-wrap items-center gap-1.5 text-[var(--text-secondary)]">
                <CircleCheck v-if="authenticated" :size="13" class="text-[var(--status-success)]" />
                <CircleAlert v-else :size="13" class="text-[var(--status-warning)]" />
                <span>{{ authStatus }}</span>
                <template v-if="askable">
                  <span>·</span>
                  <span>可提问</span>
                </template>
                <template v-if="authenticated && caps?.auth_account">
                  <span>·</span>
                  <span>{{ caps.auth_account }}</span>
                </template>
              </p>
            </div>
            <CodexLogin v-if="!detecting" in-settings />
          </div>
          <p
            v-if="caps?.connection_message && !askable"
            class="leading-relaxed text-[var(--status-warning)]"
          >
            {{ caps.connection_message }}
          </p>
          <p
            v-else-if="authenticated && !askable"
            class="leading-relaxed text-[var(--text-secondary)]"
          >
            暂时没有可用模型，请检查模型设置和网络后重新检测。
          </p>
          <p v-if="authenticated" class="leading-relaxed text-[var(--text-muted)]">
            {{
              caps?.auth_mode === 'reuse'
                ? '正在使用本机登录，退出仅断开本应用。'
                : '使用 CurioTree 独立登录，退出仅影响本应用。'
            }}
          </p>
        </section>

        <section
          v-if="settings.allModels.length"
          class="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-default)] pt-4"
        >
          <div class="space-y-1.5">
            <h4 class="text-sm font-medium">模型</h4>
            <p class="text-[var(--text-secondary)]">
              已展示 {{ settings.availableModels.length }} / {{ settings.allModels.length }} 个模型
            </p>
          </div>
          <Button size="sm" variant="outline" @click="emit('models')">
            查看模型 <ArrowRight :size="13" />
          </Button>
        </section>

        <details
          class="group border-t border-[var(--border-default)] pt-4"
          :open="!!state.adapter.pending_path || (!!state.adapter.manual_path && !canConnect)"
        >
          <summary
            class="flex cursor-pointer list-none items-center gap-1.5 text-sm font-medium text-[var(--text-primary)]"
          >
            <ChevronRight
              :size="14"
              class="text-[var(--text-muted)] transition-transform group-open:rotate-90"
            />
            高级设置 · ACP 连接组件
          </summary>
          <div class="mt-3 space-y-2">
            <div ref="advanced" />
            <p
              v-if="state.adapter.path"
              class="break-all font-mono text-[11px] text-[var(--text-muted)]"
            >
              {{ state.adapter.path }}
            </p>
            <p
              v-if="state.adapter.pending_path"
              class="leading-relaxed text-[var(--status-warning)]"
            >
              旧版路径须检测后才会生效。
            </p>
            <form
              class="space-y-2"
              @submit.prevent="
                adapterInput.trim() &&
                run({ action: 'program', data: { acp_adapter_path: adapterInput.trim() } })
              "
            >
              <div class="flex flex-wrap items-center justify-between gap-2">
                <label for="codex-acp-path" class="block font-medium text-[var(--text-secondary)]">
                  ACP 适配器绝对路径
                </label>
                <Button
                  v-if="state.adapter.manual_path || state.adapter.pending_path"
                  type="button"
                  variant="ghost"
                  size="xs"
                  :disabled="disabled || installing"
                  @click="run({ action: 'program', data: { acp_adapter_path: '' } })"
                >
                  恢复组件自动检测
                </Button>
              </div>
              <div class="flex flex-wrap items-center gap-2">
                <Input
                  id="codex-acp-path"
                  v-model="adapterInput"
                  class="h-8 min-w-36 flex-1 text-xs"
                  aria-label="ACP 适配器路径"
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
                >
                  检测并使用组件
                </Button>
              </div>
            </form>
          </div>
        </details>
      </div>
    </template>
  </section>
</template>

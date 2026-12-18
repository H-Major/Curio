<script setup lang="ts">
import { computed } from 'vue';
import { ArrowRight, CircleCheck, CircleAlert, Download, Monitor } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import HarnessIcon from '../HarnessIcon.vue';
import ProgramVersions from '../ProgramVersions.vue';
import ProgramProgress from '../ProgramProgress.vue';
import DownloadLine from '../DownloadLine.vue';
import Input from '@/components/ui/Input.vue';
import Switch from '@/components/ui/Switch.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import type { OpenCodeCommand, OpenCodeState } from '@/types/opencode';

const props = defineProps<{
  state: OpenCodeState;
  busy: boolean;
  versionBusy?: boolean;
  ready: boolean;
}>();
const path = defineModel<string>('path', { required: true });
const emit = defineEmits<{ run: [cmd: OpenCodeCommand]; providers: [] }>();
const origins = {
  path: '本机 CLI',
  desktop: '桌面端内置程序',
  app: 'CurioTree 专用',
  manual: '手动指定',
};
const desktop = computed(() => (props.state.local ? props.state.desktop_candidate : null));
const activeCount = computed(() => props.state.connections.filter((c) => c.enabled).length);
const missing = computed(
  () => props.state.error === 'OPENCODE_MISSING' || props.state.error === 'OPENCODE_VERSION',
);
const status = computed(() => {
  const s = props.state;
  if (!s.local) return s.enabled && !s.error ? '已启用' : '暂不可用';
  if (desktop.value) return '等待选择程序';
  if (s.error) return '程序不可用';
  if (!s.version) return '等待检测';
  if (!s.enabled && s.connections.length) return '已停用';
  return '程序就绪';
});
</script>

<template>
  <div class="space-y-5">
    <section class="space-y-3 rounded-lg border border-[var(--border-default)] p-3.5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <span
            class="inline-flex rounded-lg bg-[var(--bg-subtle)] p-2.5 text-[var(--text-primary)]"
          >
            <HarnessIcon harness="opencode" :size="19" />
          </span>
          <div class="space-y-1">
            <h4 class="text-sm font-semibold">
              OpenCode
              <span v-if="state.version" class="font-normal text-[var(--text-muted)]"
                >v{{ state.version }}</span
              >
            </h4>
            <p class="flex flex-wrap items-center gap-1.5 text-[var(--text-secondary)]">
              <CircleCheck v-if="ready" :size="13" class="text-[var(--status-success)]" />
              <CircleAlert
                v-else-if="state.error && !desktop"
                :size="13"
                class="text-[var(--status-warning)]"
              />
              {{ status }}
              <span v-if="state.local && state.program_source"
                >· {{ origins[state.program_source] }}</span
              >
            </p>
          </div>
        </div>
        <label
          v-if="state.local && (state.version || state.enabled)"
          class="flex items-center gap-2"
        >
          启用 OpenCode
          <Switch
            aria-label="启用 OpenCode"
            :model-value="state.enabled"
            :disabled="busy"
            @update:model-value="emit('run', { action: 'program', data: { enabled: $event } })"
          />
        </label>
      </div>
      <p
        v-if="state.local && state.program_path"
        class="break-all font-mono text-[11px] text-[var(--text-muted)]"
      >
        {{ state.program_path }}
      </p>
      <p
        v-if="state.error && !desktop"
        role="alert"
        class="leading-relaxed text-[var(--status-warning)]"
      >
        {{
          state.platform === 'wsl2' && state.error === 'OPENCODE_MISSING'
            ? '当前 WSL 中未找到 OpenCode CLI 或桌面端。请指定 Linux 程序路径或安装 CLI。'
            : DEFAULT_ERROR_MESSAGES[state.error]
        }}
      </p>
      <template v-if="state.local">
        <div
          v-if="desktop && !state.installing"
          class="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-[var(--bg-subtle)] p-2.5"
        >
          <div class="min-w-0 flex-1 basis-44 space-y-1 leading-relaxed">
            <p class="font-medium">发现 OpenCode 桌面端 · v{{ desktop.version }}</p>
            <p class="break-all font-mono text-[11px] text-[var(--text-muted)]">
              {{ desktop.path }}
            </p>
            <p class="text-[var(--text-secondary)]">
              <template v-if="state.error === 'PROGRAM_CHANGED'"
                >内置程序已变化，请重新确认。</template
              >
              无需另装 CLI。{{
                state.connections.length ? '保留已配置的提供商。' : '可在提供商页添加或导入账号。'
              }}
            </p>
          </div>
          <Button
            size="sm"
            :disabled="busy"
            @click="
              emit('run', { action: 'program', data: { candidate_id: desktop.candidate_id } })
            "
          >
            <Monitor :size="14" />使用桌面端
          </Button>
        </div>
        <ProgramProgress
          v-if="state.installation"
          :job="state.installation"
          :installing="state.installing"
          :disabled="!!versionBusy"
          @cancel="emit('run', { action: 'install/cancel', data: { task_id: $event } })"
        />
        <div
          v-if="missing && !state.installing"
          class="flex flex-wrap items-center justify-between gap-2"
        >
          <Button
            size="sm"
            :variant="desktop ? 'outline' : 'default'"
            :disabled="busy || !state.install_version"
            @click="emit('run', { action: 'install' })"
          >
            <Download :size="14" />
            {{
              state.installation?.stage === 'failed'
                ? '重试安装'
                : state.downloaded && state.downloaded < state.download_size
                  ? '继续安装'
                  : '一键安装'
            }}
            OpenCode CLI
            {{ state.install_version }}
          </Button>
          <DownloadLine
            name="OpenCode"
            :source="state.download_source ?? 'auto'"
            :disabled="busy"
            @change="emit('run', { action: 'download-source', data: { download_source: $event } })"
          />
        </div>
        <ProgramVersions
          harness="opencode"
          :state="state"
          :installing="state.installing"
          :disabled="!!versionBusy"
          @refresh="emit('run', { action: 'status' })"
        >
          <template #line>
            <DownloadLine
              v-if="!missing"
              name="OpenCode"
              :source="state.download_source ?? 'auto'"
              :disabled="busy"
              @change="
                emit('run', { action: 'download-source', data: { download_source: $event } })
              "
            />
          </template>
        </ProgramVersions>
      </template>
      <p v-if="!state.connections.length" class="leading-relaxed text-[var(--text-secondary)]">
        首次添加提供商时会自动启用。
      </p>
    </section>
    <form
      v-if="state.local"
      class="space-y-2"
      @submit.prevent="emit('run', { action: 'program', data: { path: path.trim() } })"
    >
      <label for="oc-program-path" class="block text-sm font-medium">程序路径</label>
      <div class="flex flex-wrap items-center gap-2">
        <Input
          id="oc-program-path"
          v-model="path"
          class="h-8 min-w-36 flex-1 text-xs"
          aria-label="OpenCode 程序路径"
          placeholder="留空自动检测"
          :disabled="busy"
          maxlength="1024"
        />
        <Button type="submit" size="sm" variant="outline" :disabled="busy">检测并使用</Button>
        <Button
          v-if="state.path"
          size="sm"
          variant="outline"
          :disabled="busy"
          @click="emit('run', { action: 'program', data: { path: '' } })"
          >恢复自动检测</Button
        >
      </div>
      <p class="leading-relaxed text-[var(--text-muted)]">
        可填写 OpenCode 2.x 可执行文件或桌面端安装目录的绝对路径。{{
          state.platform === 'macos' ? '例如 /Applications/OpenCode.app。' : ''
        }}
      </p>
    </form>
    <section
      class="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-default)] pt-4"
    >
      <div class="space-y-1.5">
        <h4 class="text-sm font-medium">提供商</h4>
        <p class="text-[var(--text-secondary)]">
          {{
            state.connections.length
              ? '已启用 ' + activeCount + ' / ' + state.connections.length + ' 个提供商'
              : '可使用免费模型、OpenCode 账户或自带 API Key。'
          }}
        </p>
      </div>
      <Button
        size="sm"
        :variant="state.connections.length ? 'outline' : 'default'"
        @click="emit('providers')"
      >
        {{ state.connections.length || !state.local ? '查看提供商' : '添加提供商' }}
        <ArrowRight :size="13" />
      </Button>
    </section>
    <p class="leading-relaxed text-[var(--text-muted)]">
      OpenCode 2.5.1 起，支持工具的模型可在同一轮读取授权附件并通过 Exa 搜索。
      在「模型与搜索」中关闭搜索后仍可读取附件。图片和扫描件通过本地 OCR 识别文字。命令执行始终关闭。
    </p>
  </div>
</template>

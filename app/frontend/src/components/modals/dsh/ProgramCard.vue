<script setup lang="ts">
import { computed, ref } from 'vue';
import { Download } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import {
  programActions,
  programSources,
  existingProgramLabel,
  versionMessages,
} from '@/lib/versions';
import type { ApiErrorCode } from '@/types/api';
import type { DshCommand, DshState } from '@/types/dsh';
import HarnessIcon from '../HarnessIcon.vue';
import DownloadLine from '../DownloadLine.vue';
import ProgramProgress from '../ProgramProgress.vue';
import ProgramVersions from '../ProgramVersions.vue';

const props = defineProps<{ state: DshState; busy: boolean; installing: boolean }>();
const emit = defineEmits<{ run: [cmd: DshCommand] }>();
const path = defineModel<string>('path', { required: true });
const manual = ref(!!path.value);
const disabled = computed(() => props.busy || props.installing);
const program = computed(() => props.state.program);
const versions = computed(() => props.state.versions);
const partialDownload = computed(() => {
  const { downloaded, total } = versions.value.installation;
  return downloaded > 0 && total !== null && downloaded < total;
});
const missing = computed(
  () =>
    !program.value &&
    !props.state.candidates.some((c) => c.source !== 'desktop') &&
    !versions.value.current.dsh?.revoked,
);
const origins = { cli: '本机已安装', desktop: '桌面端', managed: programSources.managed };
const issue = computed(() => {
  const code = props.state.error;
  if (!code || code === 'DSH_MISSING') return '';
  if (code === 'PROGRAM_CHANGED') return '已选择的程序发生变化或路径失效，请重新选择。';
  return (
    DEFAULT_ERROR_MESSAGES[code as ApiErrorCode] ||
    versionMessages[code] ||
    '程序检测未通过，请检查路径和版本。'
  );
});
</script>

<template>
  <section class="space-y-3 rounded-lg border border-[var(--border-default)] p-3.5">
    <div class="flex flex-wrap items-center gap-3">
      <span class="inline-flex rounded-lg bg-[var(--bg-subtle)] p-2.5 text-[var(--text-primary)]">
        <HarnessIcon harness="dsh" />
      </span>
      <div class="min-w-0 flex-1">
        <h4 class="text-sm font-semibold text-[var(--text-primary)]">Deepseek Harness</h4>
        <p>
          {{
            program
              ? origins[program.source] + ' · ' + program.version
              : versions.current.dsh?.revoked
                ? '已停用 · ' + versions.current.dsh.version
                : missing && !state.candidates.length
                  ? '未找到可用的 DeepSeek Harness 程序'
                  : '已检测到程序，请选择'
          }}
        </p>
      </div>
      <span v-if="program && !issue" class="text-[var(--accent-primary)]">程序就绪</span>
    </div>
    <p v-if="program" class="break-all text-[var(--text-muted)]">{{ program.path }}</p>
    <p v-if="state.platform === 'wsl2'">
      当前运行在 WSL2 环境下，只会使用这个 Linux 环境里的程序和账号。
    </p>
    <p v-if="issue" role="alert" class="text-[var(--status-warning)]">{{ issue }}</p>
    <p v-if="missing">
      可以手动填写程序或桌面端目录路径，或者在 DeepSeek 桌面端的「管理 dsh 命令」里开启后再点重新检测。
    </p>
    <p v-if="missing && versions.unavailable === 'VERSION_UNSUPPORTED'">
      当前系统暂不支持一键安装。请按
      <a
        class="text-[var(--accent-primary)] underline underline-offset-2"
        href="https://github.com/deepseek-ai/deepseek-harness/blob/master/README.zh.md#run"
        target="_blank"
        rel="noopener noreferrer"
        >官方指引</a
      >
      安装后再点「重新检测」。
    </p>
    <div
      v-for="candidate in state.candidates"
      :key="candidate.candidate_id"
      class="flex flex-wrap items-center justify-between gap-2 rounded-md bg-[var(--bg-subtle)] p-2.5"
    >
      <div class="min-w-0 flex-1 basis-44">
        <p class="font-medium text-[var(--text-primary)]">
          {{ origins[candidate.source] }} · {{ candidate.version }}
        </p>
        <p class="break-all text-[var(--text-muted)]">{{ candidate.path }}</p>
      </div>
      <Button
        size="sm"
        :disabled="disabled"
        @click="emit('run', { action: 'program', data: { candidate_id: candidate.candidate_id } })"
      >
        {{
          candidate.source === 'managed'
            ? '使用已安装版本'
            : candidate.source === 'desktop'
              ? '使用桌面端'
              : state.error === 'PROGRAM_CHANGED'
                ? '确认使用新版本'
                : existingProgramLabel
        }}
      </Button>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <Button
        v-if="missing && !installing && versions.unavailable !== 'VERSION_UNSUPPORTED'"
        size="sm"
        :disabled="disabled || !versions.recommended.dsh || !!versions.unavailable"
        @click="emit('run', { action: 'install' })"
      >
        <Download :size="14" />{{
          partialDownload ? '继续安装 DeepSeek Harness' : programActions.install + ' DeepSeek Harness'
        }}
      </Button>
      <Button size="sm" variant="outline" :disabled="disabled" @click="manual = !manual"
        >指定程序</Button
      >
      <Button
        v-if="program || state.error === 'PROGRAM_CHANGED'"
        size="xs"
        variant="ghost"
        :disabled="disabled"
        @click="emit('run', { action: 'program', data: { path: '' } })"
        >恢复自动检测</Button
      >
    </div>
    <form
      v-if="manual"
      class="flex flex-wrap items-center gap-2"
      @submit.prevent="
        path.trim() && emit('run', { action: 'program', data: { path: path.trim() } })
      "
    >
      <Input
        v-model="path"
        aria-label="DeepSeek Harness 程序路径"
        autocomplete="off"
        class="min-w-0 flex-1 basis-52"
        :disabled="disabled"
        placeholder="填写 dsh 程序的完整路径"
      />
      <Button type="submit" size="sm" :disabled="disabled || !path.trim()">检测并使用</Button>
    </form>
    <ProgramProgress
      :job="versions.installation"
      :disabled="busy"
      :installing="installing"
      @cancel="emit('run', { action: 'install/cancel', data: { task_id: $event } })"
    />
    <DownloadLine
      v-if="versions.mirror && (missing || program?.source === 'managed')"
      name="DeepSeek Harness"
      :source="versions.download_source"
      :disabled="disabled"
      @change="emit('run', { action: 'download-source', data: { download_source: $event } })"
    />
    <p
      v-if="versions.unavailable === 'VERSION_UNSUPPORTED' && program"
      class="text-[var(--text-muted)]"
    >
      请通过原安装渠道更新{{ program.source === 'desktop' ? '桌面端' : '本机程序' }}。
    </p>
    <ProgramVersions
      v-if="versions.unavailable !== 'VERSION_UNSUPPORTED' || !!versions.current.dsh?.managed"
      harness="dsh"
      :state="state"
      :disabled="busy"
      :installing="installing"
      @refresh="emit('run', { action: 'status' })"
    />
  </section>
</template>

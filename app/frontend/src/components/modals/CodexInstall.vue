<script setup lang="ts">
import { computed } from 'vue';
import { Download, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { size, versionMessages as messages } from '@/lib/versions';
import type { CodexCommand, CodexState, DownloadSource } from '@/types/codex';
import DownloadLine from './DownloadLine.vue';
import ProgramProgress from './ProgramProgress.vue';

const props = defineProps<{ state: CodexState; disabled: boolean; installing: boolean }>();
const emit = defineEmits<{ command: [value: CodexCommand] }>();
const job = computed(() => props.state.installation);
const needsCli = computed(
  () => props.state.program.status !== 'ready' && !props.state.candidates.length,
);
const needsAdapter = computed(() => props.state.adapter.status !== 'ready');
const target = computed(() => (needsCli.value ? 'cli' : 'adapter'));
const visible = computed(
  () => needsCli.value || needsAdapter.value || props.installing || job.value.stage !== 'idle',
);
const retry = computed(
  () => job.value.target === target.value && ['failed', 'cancelled'].includes(job.value.stage),
);
const bytes = computed(() => {
  if (!needsCli.value) return props.state.adapter_size;
  if (props.state.cli_size == null) return null;
  return props.state.cli_size + (needsAdapter.value ? props.state.adapter_size : 0);
});
function setLine(value: DownloadSource) {
  emit('command', {
    action: 'download-source',
    data: { download_source: value },
  });
}
</script>

<template>
  <div v-if="visible" class="space-y-2 border-t border-[var(--border-default)] pt-3">
    <ProgramProgress
      :job="job"
      :installing="installing"
      :disabled="disabled"
      @cancel="emit('command', { action: 'install/cancel', data: { task_id: $event } })"
    />
    <template v-if="!installing && (needsCli || needsAdapter)">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <Button
          size="sm"
          :disabled="disabled || (needsCli ? !state.installable : !state.adapter_size)"
          @click="emit('command', { action: 'install', data: { target } })"
        >
          <RefreshCw v-if="retry" :size="14" /><Download v-else :size="14" />
          {{
            retry
              ? job.stage === 'cancelled'
                ? '继续下载'
                : '重试安装'
              : needsCli
                ? '下载安装 Codex CLI'
                : '准备连接组件'
          }}
        </Button>
        <DownloadLine
          name="Codex"
          :source="state.download_source"
          :disabled="disabled"
          @change="setLine"
        />
      </div>
      <p
        v-if="needsCli ? !state.cli_size : !state.adapter_size"
        class="text-[var(--text-secondary)]"
      >
        {{ messages.INSTALL_UNSUPPORTED }}
      </p>
      <p v-else class="text-[var(--text-secondary)]">
        {{
          needsCli
            ? 'Codex CLI ' + state.cli_version + (needsAdapter ? ' 和连接组件' : '')
            : '仅下载 ACP 连接组件'
        }}
        <template v-if="bytes"> · 安装包 {{ size(bytes) }}</template> · 仅供 CurioTree
        使用，不修改系统 PATH
      </p>
    </template>
  </div>
</template>

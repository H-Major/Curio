<script setup lang="ts">
import { computed } from 'vue';
import Button from '@/components/ui/Button.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import type { AcceptanceQueueState, QueueEntry } from '@/composables/useAcceptanceQueue';
import type { Report } from '@/composables/useAcceptance';
import { comboTitle, deploymentAction, text } from './acceptanceLabels';

const props = defineProps<{
  entry: QueueEntry;
  queue: AcceptanceQueueState;
  batch: boolean;
  report?: Report | null;
  currentExecution?: string | null;
  publishing: boolean;
  submitting: boolean;
  projectAvailable?: boolean;
  busy: boolean;
}>();
defineEmits<{
  review: [action: string, report: Report];
  reload: [id: string];
  open: [harnessId: string];
}>();
const selected = defineModel<string[]>('selected', { required: true });
const item = computed(() => props.entry.item);
const candidate = computed(() => item.value.candidates?.[0]);
const changing = computed(() => props.queue.changing.has(item.value.id));
const instanceAction = computed(() => props.report?.actions.find(deploymentAction));
const repositoryStatus = {
  included: '仓库清单已收录',
  syncing: '正在同步版本清单到 Git',
  published: '已推送版本清单到 Git 主分支',
  blocked: '此组合不符合发布条件，未同步到 Git',
  failed: 'Git 同步未完成。请检查网络和仓库写权限，重启 Curio 后会自动重试。',
};
</script>

<template>
  <section
    :aria-label="harnessLabel(item.harness_id) + ' 验收任务'"
    class="space-y-2"
    :class="batch && 'border-t border-[var(--border-default)] py-3'"
  >
    <div class="flex flex-wrap items-center gap-2">
      <strong class="font-medium">{{ harnessLabel(item.harness_id) }}</strong>
      <span role="status">
        {{ text(item.reason || item.stage) }}
        <template v-if="item.progress.downloaded">
          · 已下载 {{ (item.progress.downloaded / 1048576).toFixed(1) }} MiB
        </template>
        <template v-if="item.progress.completed">
          · {{ item.progress.completed }} / {{ item.progress.total }}
        </template>
      </span>
      <Button
        v-if="queue.cancellable(item)"
        size="sm"
        variant="destructiveOutline"
        :disabled="changing"
        @click="queue.cancel(entry)"
        >取消验收</Button
      >
      <Button v-if="batch" size="xs" variant="ghost" @click="$emit('open', item.harness_id)"
        >版本设置</Button
      >
    </div>
    <template v-if="item.stage === 'needs_choice'">
      <template v-if="candidate?.download">
        <template v-if="candidate.components.some((c) => c.label)">
          <p v-for="component in candidate.components" :key="component.name" class="meta">
            {{ component.download ? '需下载' : '复用本机' }} · {{ component.label }}
            {{ component.version }}
          </p>
          <p class="meta">
            是否仅下载缺少的组件并联合验收？不会覆盖或切换本机程序，也可手动更新后重新检测。
          </p>
        </template>
        <p v-else class="meta">
          要下载 {{ harnessLabel(item.harness_id) }} {{ candidate.cli_version }}
          吗？下载仅用于临时验收，不会覆盖或切换本机程序。也可以手动更新后重新检测。
        </p>
        <div class="flex flex-wrap gap-2">
          <Button size="sm" :disabled="changing" @click="queue.choose(entry, 'download')"
            >下载并验收</Button
          >
          <Button
            size="sm"
            variant="ghost"
            :disabled="changing"
            @click="queue.choose(entry, 'recheck')"
            >我已手动更新，重新检测</Button
          >
        </div>
      </template>
      <Button v-else-if="candidate" size="sm" :disabled="changing" @click="queue.choose(entry)"
        >验收预发布版 {{ candidate.cli_version }}</Button
      >
      <p v-else class="meta">候选已过期，请取消后重新检测。</p>
    </template>
    <template v-if="report">
      <label class="flex items-center gap-2">
        <input
          v-if="batch"
          v-model="selected"
          type="checkbox"
          :value="report.id"
          :disabled="!!report.reason"
          :aria-label="'选择 ' + harnessLabel(item.harness_id) + ' 报告'"
        />
        {{ comboTitle(report.combo, report.labels) }} · {{ report.combo.machine }} /
        {{ report.combo.arch }}
      </label>
      <p v-if="report.repository_status" role="status" class="meta">
        {{ repositoryStatus[report.repository_status] }}
      </p>
      <details class="meta">
        <summary class="cursor-pointer">
          查看报告 · {{ report.reason ? text(report.reason) : '永久有效' }}
        </summary>
        <p>
          {{
            report.downloaded?.length
              ? '联合验收 · 下载了 ' +
                report.downloaded.map((id) => report?.labels?.[id] ?? id).join('、')
              : report.origin_match === false
                ? '本机程序副本'
                : '官方下载包'
          }}
          · 使用模拟上游，未验证真实账号。
        </p>
        <p v-for="part in report.combo.components" :key="part.name" class="break-all">
          {{ report.labels?.[part.name] ?? part.name }} {{ part.version }} · {{ part.sha256 }}
        </p>
        <p v-for="check in report.checks" :key="check.id">
          {{ check.id }} · 通过 · {{ check.duration_ms }} ms
        </p>
        <Button
          v-if="report.actions.includes('grant') && report.execution_id !== currentExecution"
          size="xs"
          variant="ghost"
          :disabled="busy || publishing"
          @click="$emit('review', 'disable', report)"
          >停用此组合</Button
        >
      </details>
      <div v-if="!report.reason" class="flex flex-wrap items-center gap-2">
        <Button
          v-if="instanceAction"
          size="sm"
          :disabled="busy || publishing"
          @click="$emit('review', instanceAction, report)"
          >{{ text(instanceAction) }}</Button
        >
        <span v-else class="meta">已在本实例生效</span>
        <Button
          v-if="report.actions.includes('submit')"
          size="sm"
          variant="ghost"
          :disabled="busy || submitting || !projectAvailable"
          @click="$emit('review', 'submit', report)"
          >提交项目审核</Button
        >
      </div>
    </template>
    <p v-else-if="item.report_id" class="meta">
      <template v-if="report === null">
        报告读取失败
        <Button size="xs" variant="ghost" @click="$emit('reload', item.report_id)">重新读取</Button>
      </template>
      <template v-else>正在读取报告…</template>
    </p>
    <div v-if="batch && queue.canStart(item.harness_id)" class="flex flex-wrap gap-2">
      <Button size="sm" variant="outline" @click="queue.start(item.harness_id)"
        >检测并验收新版</Button
      >
      <Button size="sm" variant="ghost" @click="queue.start(item.harness_id, true)"
        >重新验收当前版本</Button
      >
    </div>
  </section>
</template>

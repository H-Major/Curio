<script setup lang="ts">
import { computed, ref } from 'vue';
import Button from '@/components/ui/Button.vue';
import { componentClient, running, useProgressPoll } from '@/composables/usePrograms';
import type { SecurityStatus } from '@/composables/usePrograms';
import { size, versionMessages } from '@/lib/versions';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';

const props = defineProps<{ revision: number }>();
const emit = defineEmits<{ changed: [] }>();
const api = componentClient();
const data = ref<SecurityStatus>();
const job = computed(() => data.value?.installation);
const active = computed(() => running(job.value?.stage));
const poll = useProgressPoll();
const actions = useAccountActions(async () => {
  data.value = await api.read();
  poll(() => (actions.ready || actions.busy) && active.value, actions.reload);
});
const statuses = {
  checking: '待检测',
  ready: '组件可用',
  missing: '未安装',
  incompatible: '不兼容',
  restricted: '受系统限制',
  error: '检测失败',
};
const messages: Record<string, string> = {
  INSTALL_AUTH_UNAVAILABLE:
    '无法弹出系统管理员授权窗口，请在运行 Curio 的电脑上手动安装组件后再点检测。',
  INSTALL_DENIED: '已取消系统授权，安装未完成。',
  INSTALL_CHECK_FAILED: '安装后检测未通过，请在运行电脑上检查组件状态。',
  INSTALL_UNSUPPORTED: '当前系统不支持自动安装。',
  SESSION_INVALID: '登录已失效，请重新登录。',
  REAUTH_REQUIRED: '密码验证已过期，请重新验证。',
};
const stages = {
  idle: '',
  downloading: '正在下载',
  verifying: '正在校验',
  authorizing: '请在电脑弹出的系统窗口中授权',
  installing: '正在安装',
  checking: '正在检测',
  completed: '安装完成',
  failed: '安装失败',
  cancelled: '已取消下载',
};
const operation = {
  check: '检测沙箱组件',
  install: '安装沙箱组件',
  'install/cancel': '取消组件下载',
};
function apply(action: keyof typeof operation) {
  if (!data.value) return;
  void actions.ask({
    title: operation[action],
    target: data.value.component.name,
    description:
      action === 'install'
        ? '会在运行电脑上安装系统安全组件，需要你在电脑的系统弹窗里确认（网页不会要你的电脑密码）。'
        : action === 'check'
          ? '只检查当前电脑是否已装好沙箱组件，不会改动上面的沙箱开关。'
          : '只取消当前下载，不会删掉已装好的组件。',
    danger: action !== 'check',
    submit: () => api.apply(action),
  });
}
function line() {
  if (!data.value) return;
  const revision = data.value.revision;
  const next = data.value.download_source === 'official' ? 'domestic_first' : 'official';
  void actions.ask({
    title: '切换下载线路',
    target: next === 'official' ? '官方源' : '国内镜像优先',
    description: '只影响之后下载沙箱组件的线路，不会修改你的电脑系统设置。',
    danger: false,
    async submit() {
      try {
        await api.source(revision, next);
      } finally {
        emit('changed');
      }
    },
  });
}
</script>
<template>
  <AccountActions :key="props.revision" :actions="actions">
    <template #intro>
      <h3 class="text-sm font-semibold text-[var(--text-primary)]">服务电脑沙箱组件与下载线路</h3>
      这里用来查看和安装服务电脑的沙箱组件，确认沙箱能否正常工作。
    </template>
    <div v-if="data && job" class="space-y-2 rounded-lg border p-3">
      <p>{{ data.component.name }} · {{ data.platform }} · {{ statuses[data.status] }}</p>
      <p v-if="data.platform === 'linux' || data.platform === 'wsl2'" class="meta">
        下载线路：{{
          data.download_source === 'official' ? '官方源' : '国内镜像优先'
        }}（没有对应镜像时会自动使用系统默认源）
      </p>
      <p v-if="job.stage !== 'idle'" role="status">
        {{ stages[job.stage] }}
        <span v-if="job.total"> · {{ size(job.downloaded) }} / {{ size(job.total) }}</span>
      </p>
      <p v-if="job.error" role="alert">
        {{
          messages[job.error] ||
          versionMessages[job.error] ||
          '组件安装未完成，请在运行电脑上检查。'
        }}
      </p>
      <div class="controls">
        <Button
          size="sm"
          variant="outline"
          :disabled="actions.busy || active"
          @click="apply('check')"
          >检测沙箱组件</Button
        >
        <Button
          v-if="data.platform === 'linux' || data.platform === 'wsl2'"
          size="sm"
          variant="outline"
          :disabled="actions.busy || active"
          @click="line"
          >切换下载线路</Button
        >
        <Button
          v-if="data.component.installable && !active"
          size="sm"
          :disabled="actions.busy"
          @click="apply('install')"
          >安装沙箱组件</Button
        >
        <Button
          v-if="job.cancellable"
          size="sm"
          variant="outline"
          :disabled="actions.busy"
          @click="apply('install/cancel')"
          >取消组件下载</Button
        >
      </div>
    </div>
  </AccountActions>
</template>

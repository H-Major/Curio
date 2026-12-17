<script setup lang="ts">
import { onMounted, ref, watch } from 'vue';
import { Check, LoaderCircle, Plus, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Dialog from '@/components/ui/Dialog.vue';
import { listLocalOpenCodeProviders } from '@/stores/settings';
import type { LocalOpenCodeProvider, OpenCodeCommand } from '@/types/opencode';
import ProviderIcon from './ProviderIcon.vue';

const props = defineProps<{
  ready: boolean;
  busy: boolean;
  error: string;
  submit: (command: OpenCodeCommand) => Promise<boolean>;
}>();
const emit = defineEmits<{ close: []; clearError: [] }>();
const providers = ref<LocalOpenCodeProvider[]>([]);
const loading = ref(false);
const loadError = ref('');
const adding = ref('');
const alert = ref<HTMLElement>();
watch(
  () => props.error,
  (error) => {
    if (error) alert.value?.scrollIntoView?.({ block: 'nearest' });
  },
  { flush: 'post' },
);
const methods = {
  key: 'API Key',
  oauth: '网页授权',
  anonymous: '免登录',
  unsupported: '需手动配置',
};

async function refresh() {
  if (loading.value || adding.value) return;
  emit('clearError');
  loadError.value = '';
  loading.value = true;
  providers.value = [];
  try {
    const rows = await listLocalOpenCodeProviders();
    const order = { available: 0, configured: 1, unsupported: 2 };
    providers.value = rows.sort((a, b) => order[a.status] - order[b.status]);
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '无法读取本机 OpenCode 配置，请重试。';
  } finally {
    loading.value = false;
  }
}
onMounted(refresh);

async function add(provider: LocalOpenCodeProvider) {
  if (!props.ready || props.busy || adding.value || provider.status !== 'available') return;
  adding.value = provider.id;
  try {
    if (await props.submit({ action: 'import', id: provider.id })) emit('close');
  } finally {
    adding.value = '';
  }
}
</script>

<template>
  <Dialog
    :open="true"
    title="从本机导入"
    max-width-class="max-w-lg"
    :prevent-close="!!adding"
    @update:open="!$event && emit('close')"
  >
    <div class="space-y-3 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-medium">本机 OpenCode 提供商</h4>
        <Button variant="ghost" size="xs" :disabled="loading || !!adding" @click="refresh">
          <RefreshCw :size="13" :class="{ 'animate-spin': loading }" /> 刷新列表
        </Button>
      </div>
      <p class="leading-relaxed text-[var(--text-secondary)]">
        仅将选中项的连接信息、凭据和模型思考档位复制到
        CurioTree，使用原账户额度。不会同步后续修改，也不会导入对话和插件。
      </p>
      <p v-if="!ready" class="text-[var(--status-warning)]">
        请先在「连接」页检测并启用 OpenCode。
      </p>
      <p v-if="loadError || error" ref="alert" role="alert" class="text-[var(--status-danger)]">
        {{ loadError || error }}
      </p>
      <p v-if="loading" role="status" class="py-6 text-center text-[var(--text-secondary)]">
        正在读取本机配置…
      </p>
      <div
        v-else-if="providers.length"
        class="divide-y divide-[var(--border-default)] rounded-lg border border-[var(--border-default)]"
      >
        <div v-for="item in providers" :key="item.id" class="flex items-center gap-2.5 p-3">
          <ProviderIcon
            :provider="item.kind === 'provider' ? item.provider : item.kind"
            :name="item.name"
          />
          <div class="min-w-0 flex-1 space-y-0.5">
            <p class="text-sm font-medium [overflow-wrap:anywhere]">
              {{ item.name }}
              <span v-if="item.account" class="inline-block text-xs text-[var(--text-secondary)]">
                账户 {{ item.account }}{{ item.active ? '（当前）' : '' }}
              </span>
            </p>
            <p class="text-[var(--text-secondary)] [overflow-wrap:anywhere]">
              {{ methods[item.method]
              }}<span v-if="item.destination">
                · {{ item.destination }} · {{ item.models }} 个模型</span
              >
            </p>
          </div>
          <span
            v-if="item.status === 'configured'"
            class="flex items-center gap-1 text-[var(--text-secondary)]"
            ><Check :size="13" />已添加</span
          >
          <span v-else-if="item.status === 'unsupported'" class="text-[var(--text-muted)]"
            >暂不支持</span
          >
          <Button
            v-else
            size="xs"
            variant="outline"
            :disabled="!ready || busy || !!adding"
            :aria-label="'导入 ' + item.name + (item.account ? ' 账户 ' + item.account : '')"
            @click="add(item)"
          >
            <template v-if="adding === item.id"
              ><LoaderCircle :size="13" class="animate-spin" />检测中</template
            >
            <template v-else><Plus :size="13" />添加</template>
          </Button>
        </div>
      </div>
      <p
        v-else-if="!loadError"
        class="rounded-lg border border-dashed border-[var(--border-default)] p-5 text-center leading-relaxed text-[var(--text-secondary)]"
      >
        没有找到已保存的提供商。请确认 OpenCode 与 CurioTree
        服务运行在同一系统和用户下，或返回手动添加。
      </p>
      <p
        v-if="providers.some((p) => p.method === 'oauth')"
        class="leading-relaxed text-[var(--text-secondary)]"
      >
        网页授权到期或令牌更新后，可能需要重新登录。
      </p>
    </div>
  </Dialog>
</template>

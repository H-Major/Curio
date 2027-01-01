<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { onMounted, ref, shallowRef, watch } from 'vue';
import { RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { authMessage } from '@/lib/authForms';
import { loginChoice } from './choices';
import { formFor } from '@/lib/personal';
import { useAuthStore } from '@/stores/auth';
import type { PersonalPage } from '@/types/api';
import type { LocalConnection, LocalConnections } from '@/types/auth';
import type { AccountActions } from '../accountActions';

const props = defineProps<{
  keysOnly?: boolean;
  page: PersonalPage;
  actions: AccountActions;
  disabled: boolean;
}>();
const admin = useAuthStore().client.admin;
const harness = props.page.harness_id;
const listing = shallowRef<LocalConnections>();
const loading = ref(false);
const checking = ref(false);
const problem = ref('');
const emit = defineEmits<{ close: [] }>();
const approvals = ref(new Map<string, string | null>());
function close() {
  approvals.value.clear();
  emit('close');
  listing.value = undefined;
  problem.value = '';
}
watch(() => props.page.revision, close);

async function preview() {
  await props.actions.reload(async () => {
    approvals.value.clear();
    listing.value = undefined;
    problem.value = '';
    loading.value = true;
    try {
      const result = await admin.localConnections(harness);
      if (result.revision !== props.page.revision) {
        problem.value = '你的连接列表刚有变化，请刷新后再选。';
        return;
      }
      listing.value = { ...result, items: result.items.filter(item =>
        (item.method === 'api_key') === !!props.keysOnly &&
        (!item.replace_id || props.page.connections.some(c => c.id === item.replace_id && (c.method === 'api_key') === !!props.keysOnly))
      ) };
    } catch (error) {
      problem.value = authMessage(error, '读取本机连接失败，请重试或手动添加。');
    } finally {
      loading.value = false;
    }
  });
}

async function choose(item: LocalConnection) {
  const current = listing.value;
  if (!current || props.disabled) return;
  const address = item.base_url;
  // An existing shared URL can now resolve to a different, private service.
  if (address && !approvals.value.has(item.candidate_id)) {
    let token: string | null | undefined;
    await props.actions.reload(async () => {
      checking.value = true;
      problem.value = '';
      try {
        const result = await admin.localTarget(harness, current.revision, item.candidate_id);
        token = result.intranet_token;
      } catch (error) {
        problem.value = authMessage(error, '检查服务地址失败，请点「重新读取」。');
      } finally {
        checking.value = false;
      }
    });
    if (token === undefined || listing.value !== current) return;
    const proof = token;
    if (proof) {
      void props.actions.ask({
        title: '允许使用内网服务地址',
        target: address,
        description:
          '复制后，你可以在自己的所有设备上使用这个内网服务。体验区只可使用你明确开放的模型。',
        reloadAfterSubmit: false,
        submit: async () => {
          approvals.value.set(item.candidate_id, proof);
        },
      });
      return;
    }
  }
  const old = props.page.connections.find((c) => c.id === item.replace_id);
  const proof = approvals.value.get(item.candidate_id) ?? undefined;
  const accessOnly = item.method === 'oauth' && formFor(harness).flow !== 'confirm';
  void props.actions.ask({
    title: old ? '替换连接' : '复制连接',
    target: [item.name, address].filter(Boolean).join(' · '),
    danger: !!old,
    description:
      (old ? '会替换「' + old.alias + '」并停止它正在生成的回答。' : '') +
      '连接会加密保存，登录你的 Curio 账号即可跨设备使用。' +
      '复制时会顺便检查连接是否正常。' +
      (accessOnly ? '登录过期后，请先在原程序重新登录再复制，或者直接在 Curio 里独立登录。' : ''),
    submit: async () => {
      await admin.useLocalConnection(harness, current.revision, item.candidate_id, proof);
      close();
    },
  });
}
onMounted(preview);
</script>

<template>
  <section
    class="order-last min-w-0 basis-full rounded-lg bg-[var(--bg-subtle)] px-4 py-3"
    aria-label="复制本机已有账号"
    :aria-busy="loading"
  >
    <div class="flex items-center justify-between gap-2">
      <h5 class="text-sm font-medium">复制本机已有账号</h5>
      <Button size="sm" variant="ghost" :disabled="disabled" @click="preview">
        <RefreshCw :size="14" />重新读取
      </Button>
    </div>
    <ContentSkeleton v-if="loading" class="my-3" />
    <p v-if="checking" role="status" class="meta">正在检查服务地址…</p>
    <p v-if="problem" role="alert" class="meta">{{ problem }}</p>
    <p v-if="!loading && !problem && !listing?.items.length" class="meta">
      没有找到可用的本机连接。{{
        loginChoice(harness)?.localHint ?? '请确认这台电脑上已经登录并配置好，或返回手动添加。'
      }}
    </p>
    <div v-if="listing?.items.length" class="max-h-72 overflow-y-auto">
      <div v-for="item in listing.items" :key="item.candidate_id" class="record">
        <div class="break-all">
          <span class="font-medium">{{ item.name }}</span>
          <span class="meta"> · {{ item.method === 'oauth' ? '账号登录' : 'API Key' }}</span>
          <p v-if="item.base_url" class="meta">{{ item.base_url }} · {{ item.models }} 个模型</p>
        </div>
        <Button size="sm" variant="outline" :disabled="disabled" @click="choose(item)">
          {{ item.replace_id ? '替换连接' : '复制连接' }}
        </Button>
      </div>
    </div>
    <Button size="sm" variant="ghost" :disabled="disabled" @click="close">取消</Button>
  </section>
</template>

<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { ref, shallowRef, watch } from 'vue';
import { Monitor, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { authMessage } from '@/lib/authForms';
import { formFor } from '@/lib/personal';
import { useAuthStore } from '@/stores/auth';
import type { PersonalPage } from '@/types/api';
import type { Endpoint, LocalConnection, LocalConnections } from '@/types/auth';
import type { AccountActions } from '../accountActions';

const props = defineProps<{
  page: PersonalPage;
  endpoints: Endpoint[];
  actions: AccountActions;
  disabled: boolean;
}>();
const admin = useAuthStore().client.admin;
const harness = props.page.harness_id;
const listing = shallowRef<LocalConnections>();
const loading = ref(false);
const checking = ref(false);
const problem = ref('');
const opened = ref(false);
const approvals = ref(new Map<string, string | null>());
const approved = (item: LocalConnection) =>
  !item.base_url ||
  !!approvals.value.get(item.candidate_id) ||
  props.endpoints.some((e) => e.harness_id === harness && e.base_url === item.base_url);

function close() {
  approvals.value.clear();
  opened.value = false;
  listing.value = undefined;
  problem.value = '';
}
watch(() => props.page.revision, close);

async function preview() {
  await props.actions.reload(async () => {
    close();
    opened.value = true;
    loading.value = true;
    try {
      const result = await admin.localConnections(harness);
      if (result.revision !== props.page.revision) {
        problem.value = '你的连接列表刚有变化，请刷新后再选。';
        return;
      }
      listing.value = result;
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
        description: '仅限你在这台电脑上使用，不会开放给其他用户，也不支持跨设备使用。请确认信任这个内网服务。',
        reloadAfterSubmit: false,
        submit: async () => {
          approvals.value.set(item.candidate_id, proof);
        },
      });
      return;
    }
  }
  if (address && !approved(item)) {
    void props.actions.ask({
      title: '允许该服务地址',
      target: address,
      description: '允许后，所有用户都能选用这个地址（API Key 各自填写）。确认后可继续导入你的连接。',
      submit: async () => {
        const { revision } = await admin.endpoints();
        await admin.approveEndpoint(revision, { harness_id: harness, base_url: address });
        approvals.value.set(item.candidate_id, null);
      },
    });
    return;
  }
  const old = props.page.connections.find((c) => c.id === item.replace_id);
  const proof = approvals.value.get(item.candidate_id) ?? undefined;
  const accessOnly = item.method === 'oauth' && formFor(harness).flow !== 'confirm';
  void props.actions.ask({
    title: old ? '替换连接' : '导入连接',
    target: [item.name, address].filter(Boolean).join(' · '),
    danger: !!old,
    description:
      (old ? '会替换「' + old.alias + '」并停止它正在生成的回答。' : '') +
      (proof ? '内网连接仅限你在这台电脑使用。' : '会加密保存给你自己用，默认仅限本机使用。') +
      '导入时会顺便检查连接是否正常。' +
      (accessOnly ? '登录过期后，请先在原程序重新登录再导入，或者直接在 CurioTree 里独立登录。' : ''),
    submit: async () => {
      await admin.useLocalConnection(harness, current.revision, item.candidate_id, proof);
      close();
    },
  });
}
</script>

<template>
  <Button
    size="sm"
    variant="outline"
    :aria-expanded="opened"
    :disabled="disabled"
    @click="opened ? close() : preview()"
  >
    <Monitor :size="14" />{{ opened ? '收起本机连接' : '使用本机连接' }}
  </Button>
  <section
    v-if="opened"
    class="order-last min-w-0 basis-full rounded-lg bg-[var(--bg-subtle)] px-4 py-3"
    aria-label="本机连接"
    :aria-busy="loading"
  >
    <div class="flex items-center justify-between gap-2">
      <h5 class="text-sm font-medium">这台电脑上的连接</h5>
      <Button size="sm" variant="ghost" :disabled="disabled" @click="preview">
        <RefreshCw :size="14" />重新读取
      </Button>
    </div>
    <ContentSkeleton v-if="loading" class="my-3" />
    <p v-if="checking" role="status" class="meta">正在检查服务地址…</p>
    <p v-if="problem" role="alert" class="meta">{{ problem }}</p>
    <p v-if="!loading && !problem && !listing?.items.length" class="meta">
      没有找到可用的本机连接。{{
        formFor(harness).flow === 'callback'
          ? '目前只支持读取启动环境变量里的 Gemini API Key，你也可以点「添加连接」手动填写。'
          : '请确认这台电脑上已经登录并配置好，或点「添加连接」手动添加。'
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
          {{ !approved(item) ? '允许服务地址' : item.replace_id ? '替换连接' : '导入连接' }}
        </Button>
      </div>
    </div>
  </section>
</template>

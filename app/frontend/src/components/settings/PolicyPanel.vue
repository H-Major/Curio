<script setup lang="ts">
import { computed, ref } from 'vue';
import { useSettingsStore } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';
import { useAuthStore } from '@/stores/auth';
import type { Endpoint, Endpoints, EndpointRequest } from '@/types/auth';
const props = defineProps<{ localAdmin: boolean }>();
const admin = useAuthStore().client.admin;
const endpoints = ref<Endpoints>();
const settings = useSettingsStore();
const targets = computed(() =>
  [...settings.registered.values()].filter((h) => h.features.custom_endpoint),
);
const harness = ref<EndpointRequest['harness_id']>('');
const url = ref('');
const invalid = ref('');
const actions = useAccountActions(async () => {
  if (props.localAdmin) endpoints.value = await admin.endpoints();
});
function approve() {
  const current = endpoints.value;
  if (!current || !props.localAdmin) return;
  const base_url = url.value.trim();
  if (
    !/^https:\/\/[A-Za-z0-9.-]+(?::[1-9][0-9]{0,4})?(?:\/[a-zA-Z0-9._~-]+)*\/?$/.test(base_url) ||
    base_url.split('/').some((p) => p === '.' || p === '..')
  ) {
    invalid.value =
      '请填写完整的公网 HTTPS 地址（如 https://api.example.org/v1），不要包含账号、密钥或 ?/# 后的参数。';
    document.getElementById('endpoint-url')?.focus();
    return;
  }
  const harness_id = harness.value;
  if (!targets.value.some((h) => h.harness_id === harness_id)) {
    invalid.value = '请选择适用的 Harness。';
    return;
  }
  void actions.ask({
    title: '允许该服务地址',
    target: label(harness_id) + ' · ' + base_url,
    description:
      '允许后，你可以在个人连接里选择这个地址。对方服务器会收到你填写的 API Key 和对话内容，请确认服务可信。',
    async submit() {
      await admin.approveEndpoint(current.revision, { harness_id, base_url });
      url.value = '';
    },
  });
}
function label(id: Endpoint['harness_id']) {
  return settings.registered.get(id)?.display_name || id;
}
function revoke(item: Endpoint) {
  const current = endpoints.value;
  if (!current || !props.localAdmin) return;
  void actions.ask({
    title: '取消允许',
    target: label(item.harness_id) + ' · ' + item.base_url,
    description: '取消后，使用这个地址的回答将停止生成。',
    submit: () => admin.revokeEndpoint(current.revision, item.id),
  });
}
</script>
<template>
  <AccountActions :actions="actions">
    <template #intro>
      自定义服务地址只能在运行 Curio 的电脑上管理。请只添加信任的服务，服务方会收到连接使用的 API
      Key 和对话内容。
    </template>
    <template v-if="localAdmin && endpoints">
      <div>
        <h3 class="font-semibold">允许的自定义服务地址</h3>
        <p class="meta">添加后，可在个人连接中选用该地址并填写 API Key。</p>
      </div>
      <form v-if="targets.length" class="space-y-2" @submit.prevent="approve">
        <label for="endpoint-url">服务地址</label>
        <div class="flex flex-wrap gap-2">
          <select
            v-model="harness"
            aria-label="所属 Harness"
            :disabled="actions.busy"
            class="curio-select h-9 max-w-full pl-2.5 text-sm"
          >
            <option disabled value="">选择 Harness</option>
            <option v-for="h in targets" :key="h.harness_id" :value="h.harness_id">
              {{ h.display_name }}
            </option>
          </select>
          <Input
            id="endpoint-url"
            v-model="url"
            class="min-w-0 flex-1 basis-44"
            autocomplete="off"
            autocapitalize="none"
            :spellcheck="false"
            :disabled="actions.busy"
            :aria-invalid="!!invalid"
            aria-describedby="endpoint-error"
            placeholder="https://api.example.org/v1"
            @input="invalid = ''"
          />
          <Button type="submit" :disabled="actions.busy || !url.trim()">允许该地址</Button>
        </div>
        <p id="endpoint-error" role="alert" class="text-xs text-[var(--status-danger)]">
          {{ invalid }}
        </p>
      </form>
      <p v-if="!endpoints.items.length" class="meta">还没有添加自定义服务地址</p>
      <ul>
        <li v-for="item in endpoints.items" :key="item.id" class="record">
          <div>
            {{ item.base_url }}
            <p class="meta">{{ label(item.harness_id) }}</p>
          </div>
          <Button
            size="sm"
            variant="destructiveOutline"
            :disabled="actions.busy"
            @click="revoke(item)"
            >取消允许</Button
          >
        </li>
      </ul>
    </template>
  </AccountActions>
</template>

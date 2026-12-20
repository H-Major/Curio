<script setup lang="ts">
import { computed, ref } from 'vue';
import { useSettingsStore } from '@/stores/settings';
import { useAuthStore } from '@/stores/auth';
import { authFailure, authMessage } from '@/lib/authForms';
import type { PersonalClient } from '@/stores/auth';
import type { PersonalPage } from '@/types/api';
import type { OpenCodeCommand } from '@/types/opencode';
import type { DshVerify } from '@/types/dsh';
import type { AccountActions } from '../accountActions';
import OpenCodeCatalog from '@/components/modals/opencode/ModelCatalog.vue';
import ToolCatalog from '@/components/modals/antigravity/ModelCatalog.vue';
import { canExecute } from './choices';

const props = defineProps<{
  client: PersonalClient;
  actions: AccountActions;
  page: PersonalPage;
}>();
const settings = useSettingsStore();
const auth = useAuthStore();
const emit = defineEmits<{ connect: [] }>();
const harness = props.client.harness;
const caps = computed(() => settings.harness(harness));
const writing = ref(false);
const message = ref('');
const busy = computed(
  () => writing.value || auth.masked || props.actions.busy || !!props.actions.pending,
);
const allowed = computed(() =>
  props.page.connections.filter((c) => c.enabled && canExecute(c, auth.view?.entry)),
);
const models = computed(
  () => caps.value?.models.filter((m) => allowed.value.some((c) => c.id === m.connection_id)) ?? [],
);
function connection(id: string) {
  const model = models.value.find((m) => m.id === id && m.available);
  const item = allowed.value.find((c) => c.id === model?.connection_id);
  if (!item || busy.value) throw new Error('连接已变更，请刷新。');
  return item;
}
async function verifyModel({ model, read, search }: DshVerify) {
  const c = connection(model);
  try {
    return await props.client.verify(c, model, read, search);
  } catch (e) {
    if (authFailure(e).reload) await props.actions.reload();
    throw e;
  }
}
async function submit(command: OpenCodeCommand) {
  if (command.action !== 'efforts') return false;
  try {
    const item = connection(command.model);
    if (item.id !== command.id) return false;
    writing.value = true;
    message.value = '';
    await props.client.efforts(item, command.model, command.efforts);
    await props.actions.reload();
    return true;
  } catch (err) {
    if (authFailure(err).reload) await props.actions.reload();
    message.value = authMessage(err, '保存结果不明，请核对后再操作。');
    return false;
  } finally {
    writing.value = false;
  }
}
</script>

<template>
  <p v-if="message" role="alert">{{ message }}</p>
  <OpenCodeCatalog
    v-if="harness === 'opencode'"
    :connections="allowed"
    :providers="page.providers"
    :disabled="busy"
    :submit="submit"
    @providers="emit('connect')"
  />
  <ToolCatalog
    v-else
    :is-dsh="harness === 'dsh'"
    :models="models"
    :paused="false"
    :reader="page.reader_ready === true"
    :busy="busy"
    :verify-model="verifyModel"
    @refresh="actions.reload()"
    @connect="emit('connect')"
  />
</template>

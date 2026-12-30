<script setup lang="ts">
import { computed, ref } from 'vue';
import { useSettingsStore } from '@/stores/settings';
import { useAuthStore } from '@/stores/auth';
import { authFailure, authMessage } from '@/lib/authForms';
import type { PersonalClient } from '@/stores/auth';
import type { PersonalPage } from '@/types/api';
import type { DshVerify } from '@/types/dsh';
import type { AccountActions } from '../accountActions';
import ModelCatalog from './ModelCatalog.vue';
import { canExecute } from './choices';

const props = defineProps<{
  client: PersonalClient;
  actions: AccountActions;
  page?: PersonalPage;
}>();
const settings = useSettingsStore();
const auth = useAuthStore();
const emit = defineEmits<{ connect: [] }>();
const harness = props.client.harness;
const writing = ref(false);
const message = ref('');
const busy = computed(
  () => !props.page || writing.value || auth.masked || props.actions.busy || !!props.actions.pending,
);
const allowed = computed(() =>
  props.page?.connections.filter((c) => c.enabled && canExecute(c)) ?? [],
);
const models = computed(() =>
  settings
    .modelsFor(harness, 'manage')
    .filter(
      (m) =>
        !props.page ||
        m.native ||
        (!m.connection_id && !props.client.features?.methods.length) ||
        allowed.value.some((c) => c.id === m.connection_id),
    ),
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
async function editEfforts(model: string, efforts: string[] | null) {
  try {
    const item = connection(model);
    writing.value = true;
    message.value = '';
    await props.client.efforts(item, model, efforts);
    await props.actions.reload();
    return true;
  } catch (err) {
    if (authFailure(err).reload) await props.actions.reload();
    message.value = authMessage(err, '暂不确定是否保存成功，请刷新后确认。');
    return false;
  } finally {
    writing.value = false;
  }
}
</script>

<template>
  <p v-if="message" role="alert">{{ message }}</p>
  <ModelCatalog
    :harness-id="harness"
    :verify-text="client.form.flow === 'confirm'"
    :edit-efforts="client.features?.edit_efforts ? editEfforts : undefined"
    :models="models"
    :paused="false"
    :reader="page?.reader_ready === true"
    :busy="busy"
    :verify-model="client.features?.verify_tools ? verifyModel : undefined"
    @refresh="actions.reload()"
    @connect="emit('connect')"
  />
</template>

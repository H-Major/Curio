<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { Check, Download, Trash2 } from 'lucide-vue-next';
import { useAuthStore, type SpeechAction, type SpeechModel } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import SettingRow from './SettingRow.vue';

defineProps<{ admin: boolean }>();
const auth = useAuthStore();
const settings = useSettingsStore();
const prefs = computed(() => settings.localPrefs);
const model = ref<SpeechModel>();
const busy = ref(false);
const removing = ref(false);
const issue = ref('');
const progress = computed(() =>
  model.value ? Math.floor((100 * model.value.received) / model.value.total) : 0,
);
let timer: number | undefined;
let generation = 0;

async function update(action?: SpeechAction) {
  if (auth.masked || busy.value) return;
  window.clearTimeout(timer);
  const id = ++generation;
  if (action) busy.value = true;
  try {
    const result = await auth.client.speechModel(action);
    if (generation !== id) return;
    model.value = result;
    issue.value = '';
    removing.value = false;
  } catch {
    if (generation !== id) return;
    if (action) {
      removing.value = false;
      issue.value = '暂时无法更改模型，请在听写结束后再试。';
    }
  } finally {
    if (generation === id) {
      busy.value = false;
      if (model.value?.state === 'downloading' || !model.value)
        timer = window.setTimeout(() => update(), model.value ? 1000 : 5000);
    }
  }
}
watch(
  () => auth.masked,
  (masked) => {
    if (!masked) void update();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  generation++;
  window.clearTimeout(timer);
});
</script>

<template>
  <SettingRow
    label="语音输入"
    wide
    description="使用这台设备的麦克风。录音经 HTTPS 发送到运行 Curio 的电脑，在内存中识别，不保存录音。"
  >
    <div
      class="space-y-3 rounded-[var(--radius-md)] border border-[var(--border-default)] p-3 text-xs"
    >
      <div class="flex items-center justify-between gap-2">
        <span class="font-medium">显示麦克风按钮</span>
        <Switch
          :model-value="prefs.voiceInput"
          aria-label="启用语音输入"
          @update:model-value="settings.setVoicePreference('voiceInput', $event)"
        />
      </div>
      <template v-if="prefs.voiceInput">
        <div class="flex items-center justify-between gap-2">
          <span>录音时分段识别并显示文字</span>
          <Switch
            :model-value="prefs.voicePreview"
            aria-label="录音时显示文字"
            @update:model-value="settings.setVoicePreference('voicePreview', $event)"
          />
        </div>
        <p class="leading-relaxed text-[var(--text-secondary)]">
          点麦克风开始，再点结束。也可按住麦克风或未聚焦的空输入框说话，松开完成，上滑取消。每次最多
          2 分钟，发送前请核对专业术语。
        </p>
      </template>
      <div
        v-if="admin || prefs.voiceInput"
        class="space-y-2 border-t border-[var(--border-default)] pt-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="font-medium">SenseVoiceSmall · CPU</span>
          <span
            v-if="model?.state === 'ready'"
            class="flex items-center gap-1 text-[var(--accent-primary)]"
            ><Check :size="14" />已安装</span
          >
        </div>
        <p class="leading-relaxed text-[var(--text-secondary)]">
          普通话、粤语、英语、日语、韩语。模型约 242 MB，建议服务电脑有 4 GB 以上内存，预留 500 MB
          磁盘空间，无需独显。
        </p>
        <template v-if="model?.state === 'downloading'">
          <progress
            class="w-full accent-[var(--accent-primary)]"
            :value="progress"
            max="100"
            aria-label="语音模型下载进度"
          />
          <p role="status">
            {{ progress === 100 ? '正在校验' : '正在下载' }} · {{ progress }}%（{{
              Math.floor(model.received / 1000000)
            }}
            MB）
          </p>
        </template>
        <p
          v-else-if="model && model.state !== 'ready'"
          role="status"
          class="text-[var(--text-secondary)]"
        >
          {{
            !admin
              ? '请联系管理员安装语音模型。'
              : model.state === 'failed'
                ? '下载或校验失败，请检查网络和可用空间后重新下载。'
                : model.received
                  ? '已暂停，可继续下载。'
                  : '所有正式账号共用这份模型。'
          }}
        </p>
        <div v-if="admin" class="flex flex-wrap gap-2">
          <Button
            v-if="model?.state === 'downloading'"
            size="xs"
            variant="outline"
            :disabled="busy"
            @click="update('cancel')"
            >取消下载</Button
          >
          <Button
            v-else-if="model?.state !== 'ready'"
            size="xs"
            :disabled="busy"
            @click="update('download')"
          >
            <Download :size="14" />
            {{ model?.received && model.state !== 'failed' ? '继续下载' : '下载模型' }}
          </Button>
          <Button
            v-if="model?.received && model.state !== 'downloading'"
            variant="ghost"
            size="xs"
            :disabled="busy"
            @click="removing = true"
            ><Trash2 :size="14" />删除模型</Button
          >
        </div>
        <p v-if="issue" role="alert" class="text-[var(--status-danger)]">{{ issue }}</p>
      </div>
    </div>
  </SettingRow>
  <ConfirmDialog
    v-model:open="removing"
    title="删除语音模型？"
    description="这会删除服务电脑上的模型和下载进度。重新下载前，所有账号都无法使用语音输入。"
    confirm-label="删除"
    :loading="busy"
    focus-cancel
    @confirm="update('delete')"
  />
</template>

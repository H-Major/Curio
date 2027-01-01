<script setup lang="ts">
import { voiceDeviceKey } from '@/remote/scope';
import { computed, inject, ref, watch } from 'vue';
import { Check, Download, Trash2 } from 'lucide-vue-next';
import { useAuthStore, type SpeechAction } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import SettingRow from './SettingRow.vue';

const props = defineProps<{ admin: boolean }>();
const local = inject(voiceDeviceKey, undefined);
const auth = useAuthStore(local);
const settings = useSettingsStore(local);
const admin = computed(() => local
  ? auth.view?.state === 'authenticated' && auth.view.user.role === 'admin'
  : props.admin);
const model = computed(() => settings.speechModel);
const modelReady = computed(() => model.value?.state === 'ready');
const saveIssue = ref('');
const busy = ref(false);
const removing = ref(false);
const issue = ref('');
const progress = computed(() =>
  model.value ? Math.floor((100 * model.value.received) / model.value.total) : 0,
);
async function saveVoiceInput(enabled: boolean) {
  saveIssue.value = '';
  try {
    await settings.savePreferences({ voice_input: enabled });
  } catch (error) {
    saveIssue.value = error instanceof Error ? error.message : '语音输入设置保存失败，请重试。';
  }
}

async function update(action: SpeechAction) {
  if (auth.masked || busy.value) return;
  busy.value = true;
  try {
    await settings.updateSpeechModel(action);
    issue.value = '';
  } catch {
    issue.value = '暂时无法更改模型，请在听写结束后再试。';
  } finally {
    removing.value = false;
    busy.value = false;
  }
}
watch(
  () => auth.masked,
  (masked) => {
    if (!masked && settings.localSpeech) void settings.updateSpeechModel();
  },
  { immediate: true },
);
</script>

<template>
  <SettingRow
    v-if="settings.localSpeech"
    label="语音输入"
    wide
    description="录音和识别都在本机完成，连接其他电脑时也不会转发音频。"
  >
    <div
      class="space-y-3 rounded-[var(--radius-md)] border border-[var(--border-default)] p-3 text-xs"
    >
      <template v-if="modelReady">
        <div class="flex items-center justify-between gap-2">
          <span class="font-medium">启用语音输入</span>
          <Switch
            :model-value="settings.voiceEnabled"
            :disabled="!settings.accountSettings || settings.isSavingSettings || auth.masked"
            aria-label="启用语音输入"
            @update:model-value="saveVoiceInput"
          />
        </div>
        <p v-if="saveIssue" role="alert" class="text-[var(--status-danger)]">{{ saveIssue }}</p>
      </template>
      <div
        v-if="admin || settings.voiceEnabled || !modelReady"
        class="space-y-2"
        :class="{ 'border-t border-[var(--border-default)] pt-3': modelReady }"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="font-medium">SenseVoiceSmall · CPU</span>
          <span
            v-if="modelReady"
            class="flex items-center gap-1 text-[var(--text-primary)]"
            ><Check :size="14" />已安装</span
          >
        </div>
        <p class="leading-relaxed text-[var(--text-secondary)]">
          支持普通话、粤语、英语、日语、韩语。模型约 242 MB，建议电脑有 4 GB 以上内存、预留 500 MB 空间，不需要独立显卡。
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
          v-else-if="model && !modelReady"
          role="status"
          class="text-[var(--text-secondary)]"
        >
          {{
            !admin
              ? '语音模型尚未安装，请联系本机管理员下载。'
              : model.state === 'failed'
                ? '下载或校验失败，请检查网络和可用空间后重新下载。'
                : model.received
                  ? '已暂停，可继续下载。'
                  : '下载后即可在本机使用语音输入。'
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
            v-else-if="!modelReady"
            variant="accent"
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
    description="会删除这台电脑上的语音模型和下载进度；重新下载前将无法使用语音输入。"
    confirm-label="删除"
    :loading="busy"
    focus-cancel
    @confirm="update('delete')"
  />
</template>

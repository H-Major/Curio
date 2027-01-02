<script setup lang="ts">
import { computed, ref } from 'vue';
import { Check, Mic } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';

const auth = useAuthStore();
const settings = useSettingsStore();
const starting = ref(false);
const issue = ref('');
const ready = computed(() => settings.speechState === 'ready');
const downloading = computed(() => settings.speechState === 'downloading');

async function install() {
  if (auth.masked || starting.value || downloading.value) return;
  starting.value = true;
  issue.value = '';
  try {
    // New accounts enable voice on readiness. Only an explicit opt-out needs a write.
    if (settings.accountSettings?.voice_input === false) {
      await settings.savePreferences({ voice_input: true });
    }
    if (!ready.value) await settings.updateSpeechModel('download');
  } catch {
    // A lost acknowledgement may still mean the host started downloading.
    await settings.updateSpeechModel();
    issue.value = '未能完成安装，请重试。';
  } finally {
    starting.value = false;
  }
}
</script>

<template>
  <div class="flex min-h-11 flex-col justify-center gap-1.5 sm:flex-1">
    <template v-if="starting || downloading">
      <p role="status" class="text-center text-xs">
        正在后台安装中<span v-if="settings.speechProgress !== undefined">
          · {{ settings.speechProgress }}%</span
        >
      </p>
      <progress
        class="install-progress"
        aria-label="语音模型下载进度"
        :value="settings.speechProgress"
        max="100"
      />
    </template>
    <p
      v-else-if="settings.voiceEnabled"
      role="status"
      class="flex items-center justify-center gap-1.5 text-sm"
    >
      <Check :size="16" aria-hidden="true" />语音输入已启用
    </p>
    <template v-else>
      <Button
        variant="outline"
        class="h-11 w-full rounded-xl"
        :disabled="auth.masked || settings.isSavingSettings"
        :title="ready ? undefined : '下载约 242 MB，安装完成后自动启用本机语音输入'"
        @click="install"
      >
        <Mic :size="16" aria-hidden="true" />
        {{ ready ? '启用语音输入' : '安装语音输入模块' }}
      </Button>
      <p
        v-if="settings.speechState === 'failed' || issue"
        role="alert"
        class="text-xs text-[var(--status-danger)]"
      >
        {{ settings.speechState === 'failed' ? '安装失败，请检查网络和可用空间后重试。' : issue }}
      </p>
    </template>
  </div>
</template>

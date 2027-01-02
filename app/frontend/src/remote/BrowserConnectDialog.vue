<script setup lang="ts">
import { onMounted, ref, useId } from 'vue';
import { Check, Copy, X } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { copyToClipboard } from '@/lib/utils';
import { defaultRelayConnectUrl } from '@/lib/projectLinks';
import connectQr from '@/assets/relay-connect-qr.svg';

defineEmits<{ close: [] }>();
const titleId = useId();
const descriptionId = useId();
const dialog = ref<HTMLDialogElement>();
const link = ref<HTMLElement>();
const copyStatus = ref<'copied' | 'failed'>();

onMounted(() => dialog.value?.showModal());

async function copy() {
  const copied = await copyToClipboard(defaultRelayConnectUrl, dialog.value).catch(() => false);
  copyStatus.value = copied ? 'copied' : 'failed';
  if (!copied && link.value) {
    link.value.focus();
    window.getSelection()?.selectAllChildren(link.value);
  }
}
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      :aria-labelledby="titleId"
      :aria-describedby="descriptionId"
      class="m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-sm rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-modal)] backdrop:bg-[var(--overlay-backdrop)]"
      @close="$emit('close')"
      @click.self="dialog?.close()"
      @keydown.stop
    >
      <div>
        <header
          class="flex items-center justify-between gap-3 border-b border-[var(--border-default)] px-5 py-3"
        >
          <h2 :id="titleId" class="text-base font-semibold">通过手机/浏览器连接</h2>
          <Button variant="ghost" size="icon" aria-label="关闭弹窗" @click="dialog?.close()">
            <X :size="17" aria-hidden="true" />
          </Button>
        </header>
        <div class="flex flex-col items-center gap-4 px-5 py-5">
          <img
            :src="connectQr"
            alt="Curio 远程连接网址二维码"
            width="185"
            height="185"
            class="rounded-xl bg-white"
          />
          <p :id="descriptionId" class="text-center text-sm text-[var(--text-secondary)]">
            用手机扫码，或复制网址到其他浏览器打开。
          </p>
          <div
            class="flex w-full items-stretch overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)]"
          >
            <span
              ref="link"
              tabindex="-1"
              class="min-w-0 flex-1 self-center px-3 py-2 text-sm break-all select-text"
              >{{ defaultRelayConnectUrl }}</span
            >
            <Button
              variant="ghost"
              class="h-auto min-h-10 min-w-[5rem] shrink-0 rounded-none border-l border-[var(--border-default)] px-2 text-xs"
              aria-label="复制网址"
              @click="copy"
            >
              <Check v-if="copyStatus === 'copied'" :size="14" aria-hidden="true" />
              <Copy v-else :size="14" aria-hidden="true" />
              {{ copyStatus === 'copied' ? '已复制' : '复制' }}
            </Button>
          </div>
          <span
            role="status"
            :class="{ 'sr-only': copyStatus !== 'failed' }"
            class="self-start text-xs text-[var(--text-secondary)]"
          >
            {{
              copyStatus === 'copied'
                ? '网址已复制'
                : copyStatus === 'failed'
                  ? '复制失败，可手动复制已选中的网址。'
                  : ''
            }}
          </span>
        </div>
      </div>
    </dialog>
  </Teleport>
</template>

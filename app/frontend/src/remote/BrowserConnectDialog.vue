<script setup lang="ts">
import { computed, onMounted, ref, useId, watch } from 'vue';
import { Check, Copy, X } from 'lucide-vue-next';
import { QrcodeSvg } from 'qrcode.vue';
import Button from '@/components/ui/Button.vue';
import { copyToClipboard } from '@/lib/utils';
import { defaultRelayConnectUrl } from '@/lib/projectLinks';
import { useControls } from './controller';

defineEmits<{ close: [] }>();
const titleId = useId();
const descriptionId = useId();
const dialog = ref<HTMLDialogElement>();
const link = ref<HTMLElement>();
const copyStatus = ref<'copied' | 'failed'>();
const node = useControls()?.node;
const state = node?.state;
const connectUrl = computed(() =>
  state?.value?.origin ? state.value.origin + '/connect' : defaultRelayConnectUrl,
);
const loginId = computed(() => {
  const current = state?.value;
  if (current?.enabled && current.allow_inbound && current.policy?.relay)
    return current.account?.login_id;
});
const code = ref('');
const seconds = ref(0);
const failed = ref(false);

onMounted(() => dialog.value?.showModal());

watch(
  [loginId, connectUrl],
  ([login, url], _, cleanup) => {
    code.value = '';
    failed.value = false;
    copyStatus.value = undefined;
    const request = node?.request;
    if (!login || !request) return;

    let disposed = false;
    let timer: number;
    let deadline = 0;
    function tick() {
      clearTimeout(timer);
      const remaining = deadline - Date.now();
      if (remaining <= 0) {
        code.value = '';
        void issue();
        return;
      }
      seconds.value = Math.ceil(remaining / 1000);
      timer = window.setTimeout(tick, remaining - (seconds.value - 1) * 1000);
    }
    const issue = async () => {
      try {
        const result = await request<{ code: string; expires_at: string }>(
          '/browser-code',
          'POST',
          { login_id: login, origin: new URL(url).origin },
        );
        if (disposed) return;
        deadline = Math.min(Date.parse(result.expires_at), Date.now() + 60_000);
        if (!/^[A-Za-z0-9_-]{43}$/.test(result.code) || !(deadline > Date.now()))
          throw new Error('登录码无效');
        code.value = result.code;
        failed.value = false;
        tick();
      } catch {
        if (disposed) return;
        failed.value = true;
        timer = window.setTimeout(issue, 60_000);
      }
    };
    function resume() {
      if (!document.hidden && code.value) tick();
    }
    document.addEventListener('visibilitychange', resume);
    cleanup(() => {
      disposed = true;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', resume);
    });
    void issue();
  },
  { immediate: true },
);

async function copy() {
  const url = connectUrl.value;
  const copied = await copyToClipboard(url, dialog.value).catch(() => false);
  if (url !== connectUrl.value) return;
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
          <div
            v-if="code || !loginId || failed"
            role="img"
            :aria-label="code ? '一次性免密登录二维码' : 'Curio 远程连接网址二维码'"
            class="relative grid size-[216px] place-items-center overflow-hidden rounded-xl bg-white"
          >
            <QrcodeSvg
              :value="code ? connectUrl + '#handoff=' + code : connectUrl"
              :size="216"
              :margin="4"
              level="H"
              aria-hidden="true"
            />
            <img src="/favicon.svg" alt="" class="absolute size-10 rounded-[10px] bg-white p-[3px]" />
          </div>
          <div
            v-else
            class="grid size-[216px] place-items-center rounded-xl bg-[var(--bg-subtle)] text-sm"
            role="status"
          >
            正在生成登录码…
          </div>
          <div :id="descriptionId" class="text-center text-sm text-[var(--text-secondary)]">
            <template v-if="loginId && !failed">
              <p class="text-[var(--text-primary)]">扫码即可登录并连接本机，请勿分享二维码。</p>
              <p class="mt-1 text-xs tabular-nums">
                一次有效 · {{ code ? seconds + ' 秒后自动刷新' : '有效期 60 秒' }}
              </p>
            </template>
            <p v-else-if="failed" role="status">暂时无法生成免密登录码，请扫码用账号密码登录。</p>
            <p v-else>用手机扫码，或复制网址到其他浏览器打开。</p>
          </div>
          <div
            class="flex w-full items-stretch overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)]"
          >
            <span
              ref="link"
              tabindex="-1"
              class="min-w-0 flex-1 self-center px-3 py-2 text-sm break-all select-text"
              >{{ connectUrl }}</span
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

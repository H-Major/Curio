<script setup lang="ts">
import { computed } from 'vue';
import { useAuthStore } from '@/stores/auth';
import Button from '@/components/ui/Button.vue';
import { formatDateTime } from '@/lib/utils';
import type { PersonalClient } from '@/stores/auth';
import { useSubscription } from './useSubscription';
import { loginChoice } from './choices';
import DeviceNotice from './DeviceNotice.vue';

const auth = useAuthStore();
const props = defineProps<{ client: PersonalClient }>();
const emit = defineEmits<{ changed: [] }>();
const { current, busy, message, code, act, accept, browser } = useSubscription(props.client, () => {
  emit('changed');
});
const callback = computed(() => props.client.form.flow === 'callback');
const web = computed(() => browser.value && !current.value?.device_code);
defineExpose({ accept, current });
</script>
<template>
  <div v-if="current" class="space-y-3 rounded-lg bg-[var(--bg-subtle)] p-3">
    <h4 class="font-semibold">登录你的账号</h4>
    <template v-if="browser && current.device_code">
      <p>网页登录暂时不可用，已自动改用设备码登录。</p>
      <DeviceNotice :harness="client.harness" />
    </template>
    <p v-if="current.url && !auth.masked">
      <template v-if="web">如果没自动弹出，请</template>
      <a
        :data-curio-login="web ? '' : null"
        :href="current.url"
        target="_blank"
        rel="noopener noreferrer"
        referrerpolicy="no-referrer"
        class="text-[var(--accent-primary)] underline"
        >{{ web ? '手动打开登录页 ↗' : '前往官方页面登录 ↗' }}</a
      >
      ，登录完成后回到这里。
    </p>
    <p v-if="web && current.url" class="meta">
      如果浏览器打开登录页后无法跳回本机，可以点「取消授权」，重新添加连接时选择「改用设备码登录」。
    </p>
    <p v-if="current.device_code">
      请在打开的官方页面输入设备码
      <code class="select-all break-all font-semibold">{{
        current.device_code
      }}</code>（切勿发给他人）。
    </p>
    <p class="meta">
      仅在当前设备上有效，截止到
      {{ formatDateTime(current.expires_at) }}。切换到其他设置页会取消本次登录。
    </p>
    <form v-if="callback && current.url" class="space-y-2" @submit.prevent="act('complete')">
      <p class="meta">
        {{ loginChoice(client.harness)?.callbackHint }}授权后，粘贴页面显示的授权码或地址栏里的完整回调链接。请勿分享给他人。
      </p>
      <label class="block"
        >授权码或完整回调链接
        <input
          ref="code"
          type="password"
          required
          maxlength="8192"
          autocomplete="off"
          spellcheck="false"
          class="block w-full rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2"
        />
      </label>
      <Button size="sm" type="submit" :disabled="busy">提交授权</Button>
    </form>
    <div
      v-else-if="
        client.form.flow === 'confirm' && current.state === 'ready' && current.masked_identity
      "
      class="space-y-2"
    >
      <p>请确认 {{ current.masked_identity }} 是你的账号。</p>
      <Button size="sm" :disabled="busy" @click="act('complete')">确认使用此账号</Button>
    </div>
    <p v-else role="status">
      {{
        web && !current.url
          ? '正在准备网页登录…'
          : client.form.flow === 'device' && !current.url
            ? '正在获取设备码和授权链接…'
            : '正在等待授权…'
      }}
    </p>
    <div class="controls">
      <Button size="sm" variant="outline" :disabled="busy" @click="act('poll')"
        >刷新授权状态</Button
      >
      <Button size="sm" variant="ghost" :disabled="busy" @click="act('cancel')">取消授权</Button>
    </div>
  </div>
  <p v-if="message" role="status" class="meta">{{ message }}</p>
</template>

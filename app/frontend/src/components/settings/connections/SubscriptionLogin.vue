<script setup lang="ts">
import { computed } from 'vue';
import Button from '@/components/ui/Button.vue';
import { formatDateTime } from '@/lib/utils';
import { useAuthStore, type PersonalClient } from '@/stores/auth';
import { useSubscription } from './useSubscription';

const auth = useAuthStore();
const props = defineProps<{ client: PersonalClient }>();
const emit = defineEmits<{ changed: [] }>();
const { current, busy, message, code, act, accept } = useSubscription(props.client, () => {
  emit('changed');
});
const google = computed(() => props.client.form.flow === 'callback');
defineExpose({ accept, current });
</script>
<template>
  <div v-if="current && !auth.masked" class="space-y-3 rounded-lg bg-[var(--bg-subtle)] p-3">
    <h4 class="font-semibold">授权本人订阅</h4>
    <p v-if="current.url">
      <a
        :href="current.url"
        target="_blank"
        rel="noopener noreferrer"
        referrerpolicy="no-referrer"
        class="text-[var(--accent-primary)] underline"
        >在官方页面授权 ↗</a
      >
      后回到本页。
    </p>
    <p v-if="current.device_code">
      请仅在官方页面输入设备码
      <code class="select-all break-all font-semibold">{{
        current.device_code
      }}</code>。不要发给其他人。
    </p>
    <p class="meta">
      仅限发起登录的设备，有效至
      {{ formatDateTime(current.expires_at) }}。切换设置分类会结束本次操作。
    </p>
    <form v-if="google && current.url" class="space-y-2" @submit.prevent="act('complete')">
      <p class="meta">
        仅支持已开通且只有一个订阅方案的账号，暂不支持新增或切换方案。请复制授权成功页完整地址，包含一次性授权码和本次请求标识。不要将链接分享给他人。
      </p>
      <label class="block"
        >完整回调链接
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
      <Button size="sm" type="submit" :disabled="busy">提交回调链接</Button>
    </form>
    <div
      v-else-if="
        client.form.flow === 'confirm' && current.state === 'ready' && current.masked_identity
      "
      class="space-y-2"
    >
      <p>将使用 {{ current.masked_identity }} 的额度。请核对本人账号。</p>
      <Button size="sm" :disabled="busy" @click="act('complete')">确认使用此账号</Button>
    </div>
    <p v-else role="status">
      {{
        client.form.flow === 'device' && !current.url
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
